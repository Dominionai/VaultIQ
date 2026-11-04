import pytest
from sqlalchemy import select

from app.core.roles import UserRole
from app.db.models import AuditLog
from app.users.schemas import UserAdminUpdate
from app.users.service import (
    SelfModificationError,
    UserNotFoundError,
    list_users,
    update_user,
)


def test_update_user_changes_role_and_writes_audit_entry(db_session, make_user):
    admin, _ = make_user("executive")
    target, _ = make_user("employee")

    updated = update_user(
        db_session,
        actor=admin,
        target_user_id=target.id,
        changes=UserAdminUpdate(role=UserRole.FINANCE),
    )

    assert updated.role == "finance"

    entry = db_session.execute(
        select(AuditLog).where(AuditLog.action == "user.update")
    ).scalar_one()

    assert entry.user_id == admin.id
    assert entry.resource_id == str(target.id)
    assert entry.details == {"role": {"from": "employee", "to": "finance"}}


def test_update_user_can_deactivate(db_session, make_user):
    admin, _ = make_user("executive")
    target, _ = make_user("hr")

    updated = update_user(
        db_session,
        actor=admin,
        target_user_id=target.id,
        changes=UserAdminUpdate(is_active=False),
    )

    assert updated.is_active is False


def test_no_audit_entry_when_nothing_changes(db_session, make_user):
    admin, _ = make_user("executive")
    target, _ = make_user("hr")

    update_user(
        db_session,
        actor=admin,
        target_user_id=target.id,
        changes=UserAdminUpdate(role=UserRole.HR),
    )

    entries = (
        db_session.execute(select(AuditLog).where(AuditLog.action == "user.update")).scalars().all()
    )

    assert entries == []


def test_admin_cannot_change_their_own_account(db_session, make_user):
    admin, _ = make_user("executive")

    with pytest.raises(SelfModificationError):
        update_user(
            db_session,
            actor=admin,
            target_user_id=admin.id,
            changes=UserAdminUpdate(role=UserRole.EMPLOYEE),
        )


def test_unknown_user_raises_not_found(db_session, make_user):
    admin, _ = make_user("executive")

    with pytest.raises(UserNotFoundError):
        update_user(
            db_session,
            actor=admin,
            target_user_id=999999,
            changes=UserAdminUpdate(role=UserRole.HR),
        )


def test_update_requires_at_least_one_field():
    with pytest.raises(ValueError):
        UserAdminUpdate()


def test_list_users_paginates_in_id_order(db_session, make_user):
    for _ in range(3):
        make_user("employee")

    page = list_users(db_session, skip=0, limit=2)

    assert len(page) == 2
    assert page[0].id < page[1].id
