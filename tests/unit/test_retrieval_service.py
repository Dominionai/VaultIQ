import pytest

from app.db.models import Document, User
from app.ingestion.pipeline import ingest_document
from app.retrieval.service import retrieve_chunks


@pytest.fixture
def uploader(db_session):
    user = User(email="exec@example.com", password_hash="x", role="executive")
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def index_document(db_session, storage, embedder, vector_store, uploader):
    """Create a document row, store its file and run real ingestion."""

    counter = {"n": 0}

    def _index(category, text, title=None):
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


def retrieve(db_session, embedder, vector_store, role, question):
    return retrieve_chunks(
        db_session,
        role=role,
        question=question,
        embedder=embedder,
        vector_store=vector_store,
        top_k=5,
        min_score=0.2,
    )


def test_each_role_only_retrieves_its_own_categories(
    db_session, embedder, vector_store, index_document
):
    index_document("general", "Salary review process is described here.")
    index_document("finance", "Salary budget figures for the quarter.")
    index_document("hr", "Salary band details for every grade.")
    index_document("marketing", "Salary of the campaign agency retainer.")

    expected = {
        "employee": {"general"},
        "finance": {"general", "finance"},
        "hr": {"general", "hr"},
        "marketing": {"general", "marketing"},
        "executive": {"general", "finance", "hr", "marketing"},
    }

    for role, categories in expected.items():
        hits = retrieve(db_session, embedder, vector_store, role, "salary")
        assert {hit.category for hit in hits} == categories, role


def test_unknown_role_retrieves_nothing(db_session, embedder, vector_store, index_document):
    index_document("general", "Salary review process is described here.")

    assert retrieve(db_session, embedder, vector_store, "intruder", "salary") == []


def test_results_are_limited_to_top_k(db_session, embedder, vector_store, index_document):
    for number in range(8):
        index_document("general", f"Expense policy clause number {number}.")

    hits = retrieve_chunks(
        db_session,
        role="employee",
        question="expense policy",
        embedder=embedder,
        vector_store=vector_store,
        top_k=3,
        min_score=0.0,
    )

    assert len(hits) == 3


def test_deleted_documents_are_dropped_even_if_their_vectors_remain(
    db_session, embedder, vector_store, index_document
):
    document = index_document("general", "Parental leave lasts ninety days.")

    # Simulate a failed cleanup: the row is deactivated but vectors are still there.
    document.is_active = False
    db_session.flush()

    assert retrieve(db_session, embedder, vector_store, "employee", "parental leave") == []


def test_the_database_category_wins_over_a_stale_vector_payload(
    db_session, embedder, vector_store, index_document
):
    document = index_document("general", "Parental leave lasts ninety days.")

    # The document was later restricted to HR, but its vectors still say "general".
    document.category = "hr"
    db_session.flush()

    assert retrieve(db_session, embedder, vector_store, "employee", "parental leave") == []
    assert retrieve(db_session, embedder, vector_store, "hr", "parental leave")


def test_irrelevant_questions_return_nothing(db_session, embedder, vector_store, index_document):
    index_document("general", "Parental leave lasts ninety days.")

    assert (
        retrieve(db_session, embedder, vector_store, "employee", "kubernetes cluster autoscaling")
        == []
    )
