"""The seed script creates the demo logins, so a mistake here locks you out."""

import pytest
from sqlalchemy import select

from app.core.security import verify_password
from app.db.models import User
from scripts.seed import DEFAULT_PASSWORD, resolve_password, seed_users


def test_default_password_is_used_outside_production():
    assert resolve_password({}, production=False) == DEFAULT_PASSWORD


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_password_counts_as_missing(blank):
    # Docker Compose passes an unset SEED_PASSWORD as an empty string.
    assert resolve_password({"SEED_PASSWORD": blank}, production=False) == DEFAULT_PASSWORD


def test_an_explicit_password_wins():
    assert resolve_password({"SEED_PASSWORD": "Chosen-123"}, production=False) == "Chosen-123"


@pytest.mark.parametrize("environ", [{}, {"SEED_PASSWORD": ""}, {"SEED_PASSWORD": "  "}])
def test_production_refuses_to_guess_a_password(environ):
    assert resolve_password(environ, production=True) is None


def test_production_accepts_an_explicit_password():
    assert resolve_password({"SEED_PASSWORD": "Chosen-123"}, production=True) == "Chosen-123"


def _executive(db):
    return db.execute(select(User).where(User.email == "executive@example.com")).scalar_one()


def test_one_user_is_created_per_role(db_session):
    users = seed_users(db_session, "Demo-pass-1")

    assert set(users) == {"employee", "finance", "marketing", "hr", "executive"}
    assert verify_password("Demo-pass-1", _executive(db_session).password_hash)


def test_reseeding_keeps_existing_passwords(db_session):
    seed_users(db_session, "First-pass-1")
    seed_users(db_session, "Second-pass-2")

    assert verify_password("First-pass-1", _executive(db_session).password_hash)


def test_reset_passwords_replaces_them_and_reactivates_the_account(db_session):
    seed_users(db_session, "First-pass-1")
    executive = _executive(db_session)
    executive.is_active = False
    db_session.flush()

    seed_users(db_session, "Second-pass-2", reset_passwords=True)

    executive = _executive(db_session)
    assert verify_password("Second-pass-2", executive.password_hash)
    assert executive.is_active is True


# --- Documents ---------------------------------------------------------------


@pytest.fixture
def seeded_services(monkeypatch, storage, embedder, vector_store):
    import scripts.seed as seed

    monkeypatch.setattr(seed, "get_storage", lambda: storage)
    monkeypatch.setattr(seed, "get_embedder", lambda: embedder)
    monkeypatch.setattr(seed, "get_vector_store", lambda: vector_store)


def _can_find_leave_policy(vector_store, embedder):
    hits = vector_store.search(
        embedder.embed_query("how many days of annual leave"),
        categories=["general"],
        limit=3,
        min_score=0.0,
    )
    return bool(hits)


def test_seeding_documents_makes_them_searchable(
    db_session, make_user, seeded_services, vector_store, embedder
):
    from scripts.seed import seed_documents

    uploader, _ = make_user("executive")

    assert seed_documents(db_session, uploader) == 8
    assert _can_find_leave_policy(vector_store, embedder)


def test_a_second_run_adds_nothing(db_session, make_user, seeded_services):
    from scripts.seed import seed_documents

    uploader, _ = make_user("executive")
    seed_documents(db_session, uploader)

    assert seed_documents(db_session, uploader) == 0


def test_reindex_restores_vectors_that_were_lost(
    db_session, make_user, seeded_services, vector_store, embedder
):
    """Postgres says the documents exist, but Qdrant lost them (volume deleted)."""

    from scripts.seed import seed_documents

    uploader, _ = make_user("executive")
    seed_documents(db_session, uploader)
    vector_store.drop_collection()

    # A normal run trusts Postgres and leaves the index empty: the trap.
    assert seed_documents(db_session, uploader) == 0
    assert not _can_find_leave_policy(vector_store, embedder)

    assert seed_documents(db_session, uploader, reindex=True) == 8
    assert _can_find_leave_policy(vector_store, embedder)
