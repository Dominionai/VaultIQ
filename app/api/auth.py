from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, OAuth2PasswordRequestForm
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.auth.schemas import UserRegister, UserResponse
from app.auth.service import authenticate_user, register_user
from app.core.config import settings
from app.core.dependencies import bearer_scheme, get_current_user
from app.core.rate_limit import enforce_rate_limit
from app.core.redis import get_redis
from app.core.security import create_access_token, decode_access_token
from app.core.token_denylist import revoke_token
from app.db.models import User
from app.db.session import get_db


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    user_data: UserRegister,
    db: Session = Depends(get_db),
):
    try:
        return register_user(db, user_data)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post("/login")
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    redis_client: Redis = Depends(get_redis),
):
    # Slow down password guessing: limit attempts per client and email.
    client_host = request.client.host if request.client else "unknown"
    enforce_rate_limit(
        redis_client,
        scope="login",
        identifier=f"{client_host}:{form_data.username.lower()}",
        limit=settings.rate_limit_login_per_minute,
    )

    user = authenticate_user(
        db,
        form_data.username,
        form_data.password,
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(user_id=user.id)

    return {
        "access_token": access_token,
        "token_type": "bearer",
    }


@router.get("/me", response_model=UserResponse)
def read_current_user(
    current_user: User = Depends(get_current_user),
):
    return current_user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    _: User = Depends(get_current_user),
    redis_client: Redis = Depends(get_redis),
) -> Response:
    """Revoke the token used for this request."""

    payload = decode_access_token(credentials.credentials)

    try:
        revoke_token(redis_client, payload)
    except RedisError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not log out right now. Please try again.",
        ) from None

    return Response(status_code=status.HTTP_204_NO_CONTENT)
