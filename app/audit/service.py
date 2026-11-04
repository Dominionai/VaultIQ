from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditLog


def record_event(
    db: Session,
    *,
    user_id: int | None,
    action: str,
    resource_type: str | None = None,
    resource_id: int | str | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = True,
) -> AuditLog:
    """Append an entry to the audit log.

    Pass commit=False when the entry should be saved in the same transaction
    as another change, so both succeed or both fail together.
    """

    entry = AuditLog(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=None if resource_id is None else str(resource_id),
        details=details,
    )
    db.add(entry)

    if commit:
        db.commit()
        db.refresh(entry)
    else:
        db.flush()

    return entry
