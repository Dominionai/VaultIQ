from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.db.models import User
from app.users.schemas import UserAdminUpdate


class UserNotFoundError(Exception):
    """Raised when the target user does not exist."""


class SelfModificationError(Exception):
    """Raised when an admin tries to lock themselves out."""


def list_users(db: Session, *, skip: int, limit: int) -> list[User]:
    """Return users ordered by id with pagination."""

    return list(
        db.execute(select(User).order_by(User.id).offset(skip).limit(limit)).scalars().all()
    )


def update_user(
    db: Session,
    *,
    actor: User,
    target_user_id: int,
    changes: UserAdminUpdate,
) -> User:
    """Change a user's role or active flag and record who did it."""

    target = db.get(User, target_user_id)

    if target is None:
        raise UserNotFoundError("User not found.")

    # An executive who demotes or deactivates themselves could leave the
    # system with nobody able to manage roles.
    if target.id == actor.id:
        raise SelfModificationError("You cannot change your own role or status.")

    details: dict[str, dict[str, object]] = {}

    if changes.role is not None and changes.role.value != target.role:
        details["role"] = {"from": target.role, "to": changes.role.value}
        target.role = changes.role.value

    if changes.is_active is not None and changes.is_active != target.is_active:
        details["is_active"] = {
            "from": target.is_active,
            "to": changes.is_active,
        }
        target.is_active = changes.is_active

    if details:
        record_event(
            db,
            user_id=actor.id,
            action="user.update",
            resource_type="user",
            resource_id=target.id,
            details=details,
            commit=False,
        )

    db.commit()
    db.refresh(target)

    return target
