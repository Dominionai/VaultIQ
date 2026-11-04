from sqlalchemy import select

from app.audit.service import record_event
from app.db.models import AuditLog


def test_record_event_saves_an_entry(db_session, make_user):
    user, _ = make_user("finance")

    entry = record_event(
        db_session,
        user_id=user.id,
        action="document.upload",
        resource_type="document",
        resource_id=7,
        details={"category": "finance"},
    )

    saved = db_session.execute(select(AuditLog).where(AuditLog.id == entry.id)).scalar_one()

    assert saved.user_id == user.id
    assert saved.action == "document.upload"
    assert saved.resource_id == "7"
    assert saved.details == {"category": "finance"}
    assert saved.created_at is not None


def test_entry_survives_without_a_user(db_session):
    entry = record_event(db_session, user_id=None, action="system.startup")

    assert entry.user_id is None
