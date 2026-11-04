import os


# Safe defaults so the test suite can import the app on a fresh machine.
# DATABASE_URL still has to come from your .env (it must point at a test DB).
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-do-not-use-in-production")
os.environ.setdefault("ENVIRONMENT", "test")

from contextlib import contextmanager

import fakeredis
import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app.core.providers import (
    get_embedder,
    get_llm,
    get_session_scope,
    get_storage,
    get_vector_store,
)
from app.core.redis import get_redis
from app.core.security import create_access_token
from app.db.models import User
from app.db.session import SessionLocal, engine, get_db
from app.main import app
from app.storage.local import LocalFileStorage
from app.vectorstore.embeddings import HashEmbedder
from app.vectorstore.qdrant_store import QdrantVectorStore


@pytest.fixture
def db_session():
    connection = engine.connect()
    transaction = connection.begin()

    db = SessionLocal(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    try:
        yield db
    finally:
        db.close()
        transaction.rollback()
        connection.close()


@pytest.fixture(autouse=True)
def redis_client():
    """Give every test its own in-memory Redis, so tests need no Redis server
    and can never leak state into each other."""

    fake = fakeredis.FakeRedis(decode_responses=True)
    app.dependency_overrides[get_redis] = lambda: fake

    try:
        yield fake
    finally:
        fake.flushall()
        app.dependency_overrides.pop(get_redis, None)


@pytest.fixture
def storage(tmp_path):
    """File storage in a throwaway folder."""

    return LocalFileStorage(tmp_path / "storage")


@pytest.fixture
def embedder():
    """A deterministic embedder: no model download, same result every run."""

    return HashEmbedder(dimension=256)


@pytest.fixture
def vector_store():
    """An in-memory Qdrant, created fresh for every test."""

    return QdrantVectorStore(QdrantClient(":memory:"), "test_chunks")


@pytest.fixture
def client(db_session, storage, embedder, vector_store):
    """A test client wired to throwaway services.

    Requests use the rolled-back database transaction, in-memory Qdrant,
    temporary file storage and fake Redis, so nothing touches real data.
    """

    @contextmanager
    def test_session_scope():
        # Background jobs share the test transaction and must not close it.
        yield db_session

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_embedder] = lambda: embedder
    app.dependency_overrides[get_vector_store] = lambda: vector_store
    app.dependency_overrides[get_session_scope] = lambda: test_session_scope

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        for dependency in (
            get_db,
            get_storage,
            get_embedder,
            get_vector_store,
            get_session_scope,
        ):
            app.dependency_overrides.pop(dependency, None)


@pytest.fixture
def make_user(db_session):
    """Create a user directly in the database and return (user, auth headers)."""

    counter = {"n": 0}

    def _make_user(role: str = "employee", *, is_active: bool = True):
        counter["n"] += 1
        user = User(
            email=f"{role}{counter['n']}@example.com",
            password_hash="not-a-real-hash",
            role=role,
            is_active=is_active,
        )
        db_session.add(user)
        db_session.flush()

        token = create_access_token(user_id=user.id)
        return user, {"Authorization": f"Bearer {token}"}

    return _make_user


@pytest.fixture
def make_pdf():
    """Build a tiny valid PDF with one line of text per page."""

    def _make_pdf(pages: list[str]) -> bytes:
        count = len(pages)
        kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(count))
        objects = [
            "<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{kids}] /Count {count} >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]

        for index, text in enumerate(pages):
            content_id = 5 + 2 * index
            objects.append(
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Contents {content_id} 0 R "
                "/Resources << /Font << /F1 3 0 R >> >> >>"
            )
            stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
            objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")

        output = b"%PDF-1.4\n"
        offsets = []

        for number, body in enumerate(objects, start=1):
            offsets.append(len(output))
            output += f"{number} 0 obj\n{body}\nendobj\n".encode()

        xref_position = len(output)
        output += f"xref\n0 {len(objects) + 1}\n".encode()
        output += b"0000000000 65535 f \n"

        for offset in offsets:
            output += f"{offset:010d} 00000 n \n".encode()

        output += (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_position}\n%%EOF\n"
        ).encode()

        return output

    return _make_pdf


@pytest.fixture
def make_docx():
    """Build a small Word document from paragraphs and optional table rows."""

    import io

    from docx import Document as WordDocument

    def _make_docx(paragraphs: list[str], table: list[list[str]] | None = None):
        document = WordDocument()

        for text in paragraphs:
            document.add_paragraph(text)

        if table:
            grid = document.add_table(rows=len(table), cols=len(table[0]))

            for row_index, row in enumerate(table):
                for col_index, value in enumerate(row):
                    grid.cell(row_index, col_index).text = value

        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    return _make_docx


class FakeLLM:
    """A stand-in for the real model that records what it was sent.

    Tests use `calls` to check exactly which context reached the model,
    which is how we prove restricted text never leaves the database.
    """

    def __init__(self):
        self.calls: list[list[dict[str, str]]] = []
        self.reply = "Here is the answer [1]."
        self.error: Exception | None = None

    def generate(self, messages):
        self.calls.append(messages)

        if self.error is not None:
            raise self.error

        return self.reply

    @property
    def prompt_text(self) -> str:
        """Everything sent to the model across all calls, as one string."""

        return "\n".join(m["content"] for call in self.calls for m in call)


@pytest.fixture
def fake_llm():
    llm = FakeLLM()
    app.dependency_overrides[get_llm] = lambda: llm

    try:
        yield llm
    finally:
        app.dependency_overrides.pop(get_llm, None)


@pytest.fixture
def index_document(db_session, storage, embedder, vector_store):
    """Create a document row, store its file and run real ingestion.

    Returns a function: index_document(category, text) -> Document.
    """

    from app.db.models import Document
    from app.ingestion.pipeline import ingest_document

    uploader = User(email="indexer@example.com", password_hash="x", role="executive")
    db_session.add(uploader)
    db_session.flush()
    counter = {"n": 0}

    def _index(category: str, text: str, title: str | None = None) -> Document:
        counter["n"] += 1
        key = f"documents/{category}/{counter['n']}.txt"
        storage.save(key, text.encode(), "text/plain")

        document = Document(
            title=title or f"{category} doc {counter['n']}",
            category=category,
            storage_key=key,
            original_filename=f"{counter['n']}.txt",
            mime_type="text/plain",
            file_size_bytes=len(text),
            uploaded_by_id=uploader.id,
        )
        db_session.add(document)
        db_session.flush()

        ingest_document(
            db_session,
            document.id,
            storage=storage,
            embedder=embedder,
            vector_store=vector_store,
        )
        return document

    return _index
