import pytest
from fastapi import HTTPException

from app.core.dependencies import require_roles
from app.core.roles import UserRole
from app.db.models import User


def make_user(role: str) -> User:
    return User(
        id=1,
        email="test@finsolve.com",
        password_hash="test-hash",
        role=role,
        is_active=True,
    )


def test_finance_role_is_allowed():
    checker = require_roles(UserRole.FINANCE)
    user = make_user(UserRole.FINANCE.value)

    assert checker(current_user=user) is user


def test_marketing_role_is_denied_finance_access():
    checker = require_roles(UserRole.FINANCE)
    user = make_user(UserRole.MARKETING.value)

    with pytest.raises(HTTPException) as exc_info:
        checker(current_user=user)

    assert exc_info.value.status_code == 403


def test_employee_is_denied_executive_access():
    checker = require_roles(UserRole.EXECUTIVE)
    user = make_user(UserRole.EMPLOYEE.value)

    with pytest.raises(HTTPException) as exc_info:
        checker(current_user=user)

    assert exc_info.value.status_code == 403


def test_multiple_roles_are_allowed():
    checker = require_roles(
        UserRole.FINANCE,
        UserRole.EXECUTIVE,
    )

    finance_user = make_user(UserRole.FINANCE.value)
    executive_user = make_user(UserRole.EXECUTIVE.value)

    assert checker(current_user=finance_user) is finance_user
    assert checker(current_user=executive_user) is executive_user
