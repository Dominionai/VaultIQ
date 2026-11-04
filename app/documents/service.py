from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import DocumentCategory, can_access_document
from app.core.roles import UserRole
from app.db.models import Document, User


class DocumentValidationError(ValueError):
    """Raised when document metadata is invalid."""


class DocumentAlreadyExistsError(ValueError):
    """Raised when a document storage key already exists."""


class DocumentPersistenceError(Exception):
    """Raised when document metadata cannot be persisted."""


def create_document(
    db: Session,
    *,
    title: str,
    description: str | None,
    category: str,
    storage_key: str,
    original_filename: str,
    mime_type: str,
    file_size_bytes: int,
    uploaded_by_id: int,
    content_hash: str | None = None,
) -> Document:
    """Create document metadata after validating input and uploader."""

    # Normalize required text fields.
    title = title.strip()
    storage_key = storage_key.strip()
    original_filename = original_filename.strip()
    mime_type = mime_type.strip()

    if not title:
        raise DocumentValidationError("Document title cannot be blank.")

    if not storage_key:
        raise DocumentValidationError("Storage key cannot be blank.")

    if not original_filename:
        raise DocumentValidationError("Original filename cannot be blank.")

    if not mime_type:
        raise DocumentValidationError("MIME type cannot be blank.")

    if description is not None:
        description = description.strip() or None

    # Validate the document category.
    try:
        validated_category = DocumentCategory(category)
    except ValueError:
        raise DocumentValidationError("Invalid document category.") from None

    # File sizes must be positive.
    if file_size_bytes <= 0:
        raise DocumentValidationError("File size cannot be negative or zero.")

    # Only existing, active users can be recorded as uploaders.
    uploader = db.execute(
        select(User).where(
            User.id == uploaded_by_id,
            User.is_active.is_(True),
        )
    ).scalar_one_or_none()

    if uploader is None:
        raise DocumentValidationError("Uploader does not exist or is inactive.")

    # Check for an existing storage key.
    existing_document = db.execute(
        select(Document.id).where(Document.storage_key == storage_key)
    ).scalar_one_or_none()

    if existing_document is not None:
        raise DocumentAlreadyExistsError("A document with this storage key already exists.")

    document = Document(
        title=title,
        description=description,
        category=validated_category.value,
        storage_key=storage_key,
        original_filename=original_filename,
        mime_type=mime_type,
        file_size_bytes=file_size_bytes,
        content_hash=content_hash,
        uploaded_by_id=uploaded_by_id,
    )

    db.add(document)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()

        # The unique constraint remains the final protection against
        # duplicate storage keys, including concurrent requests.
        raise DocumentAlreadyExistsError(
            "Document could not be created because a database constraint was violated."
        ) from None

    db.refresh(document)
    return document


class DocumentNotFoundError(Exception):
    """Raised when a document is missing, inactive or not visible to the user."""


class DocumentManagementPermissionError(Exception):
    """Raised when a user can see a document but may not change it."""


def get_manageable_document(
    db: Session,
    *,
    user: User,
    document_id: int,
) -> Document:
    """Return a document the user is allowed to delete or re-index.

    A document the user cannot read is reported as "not found", so the
    response never confirms that a restricted document exists. A document
    they can read but did not upload can only be managed by an executive.
    """

    document = db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.is_active.is_(True),
        )
    ).scalar_one_or_none()

    if document is None:
        raise DocumentNotFoundError("Document not found.")

    try:
        category = DocumentCategory(document.category)
    except ValueError:
        raise DocumentNotFoundError("Document not found.") from None

    if not can_access_document(user.role, category):
        raise DocumentNotFoundError("Document not found.")

    is_owner = document.uploaded_by_id == user.id
    is_executive = user.role == UserRole.EXECUTIVE.value

    if not (is_owner or is_executive):
        raise DocumentManagementPermissionError(
            "Only the uploader or an executive can change this document."
        )

    return document
