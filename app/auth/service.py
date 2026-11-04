from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.schemas import UserRegister
from app.core.security import hash_password, verify_password
from app.db.models import User


def register_user(db: Session, user_data: UserRegister) -> User:
    existing_user = db.execute(
        select(User).where(User.email == user_data.email)
    ).scalar_one_or_none()

    if existing_user is not None:
        raise ValueError("A user with this email already exists.")

    user = User(
        email=user_data.email,
        password_hash=hash_password(user_data.password),
        role="employee",
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return user


def authenticate_user(
    db: Session,
    email: str,
    password: str,
) -> User | None:
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()

    if user is None:
        return None

    if not user.is_active:
        return None

    if not verify_password(password, user.password_hash):
        return None

    return user
