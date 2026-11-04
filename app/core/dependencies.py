from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.redis import get_redis
from app.core.roles import UserRole
from app.core.security import decode_access_token
from app.core.token_denylist import is_token_revoked
from app.db.models import User
from app.db.session import get_db


bearer_scheme = HTTPBearer()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    redis_client: Redis = Depends(get_redis),
) -> User:
    """Validate the bearer token and return its active user."""

    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
    except (PyJWTError, ValueError, TypeError, KeyError):
        raise credentials_error from None

    # A logged-out token is rejected even though its signature is still valid.
    # If we cannot check the denylist we refuse (fail closed) rather than
    # risk accepting a revoked token.
    try:
        revoked = is_token_revoked(redis_client, payload)
    except RedisError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service temporarily unavailable.",
        ) from None

    if revoked:
        raise credentials_error

    user = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()

    if user is None or not user.is_active:
        raise credentials_error

    return user


def require_roles(
    *allowed_roles: UserRole,
) -> Callable:
    """Allow access only to users with an explicitly permitted role."""

    def role_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if current_user.role not in {role.value for role in allowed_roles}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this resource.",
            )

        return current_user

    return role_checker
