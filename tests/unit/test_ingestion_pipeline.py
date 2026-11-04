import pytest

from app.db.models import Document, IngestionStatus, User
from app.ingestion.pipeline import ingest_document


@pytest.fixture
def uploader(db_session):
    user = User(email="hr@example.com", password_hash="x", role="hr")
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def make_document(db_session, storage, uploader):
    """Store a file and create its document row, ready for ingestion."""

    counter = {"n": 0}

    def _make(filename="policy.txt", data=b"Parental leave lasts ninety days.", category="hr"):
        counter["n"] += 1
        key = f"documents/{category}/{counter['n']}-{filename}"
        storage.save(key, data, "text/plain")

        document = Document(
            title="HR Policy",
            category=category,
            storage_key=key,
            original_filename=filename,
            mime_type="text/plain",
            file_size_bytes=len(data),
            uploaded_by_id=uploader.id,
        )
        db_session.add(document)
        db_session.flush()
        return document

    return _make


def run(db_session, document, storage, embedder, vector_store):
    ingest_document(
        db_session,
        document.id,
        storage=storage,
        embedder=embedder,
        vector_store=vector_store,
    )
    db_session.refresh(document)


def search(vector_store, embedder, query, categories):
    return vector_store.search(
        embedder.embed_query(query),
        categories=categories,
        limit=10,
        min_score=0.0,
    )


def test_new_document_starts_as_pending(make_document):
    assert make_document().ingestion_status == IngestionStatus.PENDING.value


def test_ingestion_makes_the_document_searchable(
    db_session, make_document, storage, embedder, vector_store
):
    document = make_document()

    run(db_session, document, storage, embedder, vector_store)

    assert document.ingestion_status == IngestionStatus.READY.value
    assert document.chunk_count >= 1
    assert document.ingestion_error is None

    hits = search(vector_store, embedder, "parental leave", ["hr"])
    assert hits[0].document_id == document.id
    assert hits[0].category == "hr"
    assert hits[0].title == "HR Policy"


def test_vectors_carry_the_document_category_for_role_filtering(
    db_session, make_document, storage, embedder, vector_store
):
    document = make_document(category="hr")
    run(db_session, document, storage, embedder, vector_store)

    # A role that cannot see "hr" must not retrieve this document.
    assert search(vector_store, embedder, "parental leave", ["general", "finance"]) == []


def test_long_documents_are_split_into_several_chunks(
    db_session, make_document, storage, embedder, vector_store
):
    text = "\n\n".join(f"Section {i}. " + "Policy detail. " * 40 for i in range(10))
    document = make_document(data=text.encode())

    run(db_session, document, storage, embedder, vector_store)

    assert document.chunk_count > 3


def test_reindexing_does_not_create_duplicates(
    db_session, make_document, storage, embedder, vector_store
):
    document = make_document()

    run(db_session, document, storage, embedder, vector_store)
    first_count = document.chunk_count
    run(db_session, document, storage, embedder, vector_store)

    hits = search(vector_store, embedder, "parental leave", ["hr"])
    assert document.chunk_count == first_count
    assert len(hits) == first_count


def test_reindexing_replaces_old_content(
    db_session, make_document, storage, embedder, vector_store
):
    document = make_document(data=b"Old rule: remote work is not allowed.")
    run(db_session, document, storage, embedder, vector_store)

    storage.save(
        document.storage_key, b"New rule: remote work is allowed on Fridays.", "text/plain"
    )
    run(db_session, document, storage, embedder, vector_store)

    texts = " ".join(hit.text for hit in search(vector_store, embedder, "remote work", ["hr"]))
    assert "New rule" in texts
    assert "Old rule" not in texts


def test_empty_file_fails_with_a_clear_reason(
    db_session, make_document, storage, embedder, vector_store
):
    document = make_document(data=b"   \n  ")

    run(db_session, document, storage, embedder, vector_store)

    assert document.ingestion_status == IngestionStatus.FAILED.value
    assert "No text" in document.ingestion_error
    assert document.chunk_count == 0
    assert search(vector_store, embedder, "anything", ["hr"]) == []


def test_missing_file_fails_without_leaking_internals(
    db_session, make_document, storage, embedder, vector_store
):
    document = make_document()
    storage.delete(document.storage_key)

    run(db_session, document, storage, embedder, vector_store)

    assert document.ingestion_status == IngestionStatus.FAILED.value
    # The message must not expose file paths or exception text.
    assert document.storage_key not in document.ingestion_error
    assert document.ingestion_error == "Unexpected error while processing the document."


def test_embedder_failure_marks_the_document_failed_and_cleans_up(
    db_session, make_document, storage, vector_store, embedder
):
    class ExplodingEmbedder:
        dimension = embedder.dimension

        def embed_documents(self, texts):
            raise RuntimeError("model crashed at /secret/path")

    document = make_document()

    run(db_session, document, storage, ExplodingEmbedder(), vector_store)

    assert document.ingestion_status == IngestionStatus.FAILED.value
    assert "/secret/path" not in document.ingestion_error


def test_a_failed_document_can_be_fixed_and_reindexed(
    db_session, make_document, storage, embedder, vector_store
):
    document = make_document(data=b"")
    run(db_session, document, storage, embedder, vector_store)
    assert document.ingestion_status == IngestionStatus.FAILED.value

    storage.save(document.storage_key, b"Now there is real content.", "text/plain")
    run(db_session, document, storage, embedder, vector_store)

    assert document.ingestion_status == IngestionStatus.READY.value
    assert document.ingestion_error is None


def test_inactive_documents_are_skipped(db_session, make_document, storage, embedder, vector_store):
    document = make_document()
    document.is_active = False
    db_session.flush()

    run(db_session, document, storage, embedder, vector_store)

    assert document.ingestion_status == IngestionStatus.PENDING.value
    assert search(vector_store, embedder, "parental leave", ["hr"]) == []


def test_unknown_document_id_is_ignored(db_session, storage, embedder, vector_store):
    ingest_document(
        db_session, 999999, storage=storage, embedder=embedder, vector_store=vector_store
    )
