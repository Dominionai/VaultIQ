from pydantic import BaseModel, model_validator

from app.core.roles import UserRole


class UserAdminUpdate(BaseModel):
    """Fields an executive may change on another user."""

    role: UserRole | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "UserAdminUpdate":
        if self.role is None and self.is_active is None:
            raise ValueError("Provide at least one of: role, is_active.")

        return self
