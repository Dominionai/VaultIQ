from enum import StrEnum

from app.core.roles import UserRole


class DocumentCategory(StrEnum):
    GENERAL = "general"
    FINANCE = "finance"
    MARKETING = "marketing"
    HR = "hr"


ROLE_DOCUMENT_ACCESS: dict[UserRole, frozenset[DocumentCategory]] = {
    UserRole.EMPLOYEE: frozenset(
        {
            DocumentCategory.GENERAL,
        }
    ),
    UserRole.FINANCE: frozenset(
        {
            DocumentCategory.GENERAL,
            DocumentCategory.FINANCE,
        }
    ),
    UserRole.MARKETING: frozenset(
        {
            DocumentCategory.GENERAL,
            DocumentCategory.MARKETING,
        }
    ),
    UserRole.HR: frozenset(
        {
            DocumentCategory.GENERAL,
            DocumentCategory.HR,
        }
    ),
    # Executives oversee every department, so they can read every category.
    UserRole.EXECUTIVE: frozenset(DocumentCategory),
}

# Employees are read-only: they can ask questions but cannot add documents.
UPLOAD_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.FINANCE,
        UserRole.MARKETING,
        UserRole.HR,
        UserRole.EXECUTIVE,
    }
)


def can_access_document(
    role: str,
    category: DocumentCategory,
) -> bool:
    """Return whether a role may access a document category."""

    try:
        user_role = UserRole(role)
    except ValueError:
        return False

    return category in ROLE_DOCUMENT_ACCESS.get(user_role, frozenset())


def allowed_categories(role: str) -> list[DocumentCategory]:
    """Return every category a role may access (empty for unknown roles)."""

    return [category for category in DocumentCategory if can_access_document(role, category)]


def can_upload_documents(role: str) -> bool:
    """Return whether a role may upload documents at all."""

    try:
        return UserRole(role) in UPLOAD_ROLES
    except ValueError:
        return False
