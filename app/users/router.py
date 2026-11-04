from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.auth.schemas import UserResponse
from app.core.dependencies import require_roles
from app.core.roles import UserRole
from app.db.models import User
from app.db.session import get_db
from app.users.schemas import UserAdminUpdate
from app.users.service import (
    SelfModificationError,
    UserNotFoundError,
    list_users,
    update_user,
)


router = APIRouter(
    prefix="/users",
    tags=["Users"],
)


@router.get("", response_model=list[UserResponse])
def list_users_endpoint(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(UserRole.EXECUTIVE)),
) -> list[User]:
    """List users. Executives only."""

    return list_users(db, skip=skip, limit=limit)


@router.patch("/{user_id}", response_model=UserResponse)
def update_user_endpoint(
    user_id: int,
    changes: UserAdminUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.EXECUTIVE)),
) -> User:
    """Change a user's role or active status. Executives only."""

    try:
        return update_user(
            db,
            actor=current_user,
            target_user_id=user_id,
            changes=changes,
        )
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except SelfModificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
