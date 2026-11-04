import hashlib
from pathlib import PurePath
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import DocumentCategory, allowed_categories
from app.db.models import Document, User
from app.documents.service import (
    DocumentAlreadyExistsError,
    DocumentValidationError,
    create_document,
)
from app.ingestion.parsers import validate_upload
from app.storage.base import FileStorage


class DuplicateContentError(DocumentAlreadyExistsError):
    """Raised when the same file content was already uploaded."""


def clean_filename(filename: str | None) -> str:
    """Keep only the file name, never a path.

    Browsers can send names like "..\\..\\evil.pdf". We drop every folder
    part so a name can never point outside the storage area.
    """

    name = PurePath((filename or "").replace("\\", "/")).name.strip()

    if not name or name in {".", ".."}:
        raise DocumentValidationError("A file name is required.")

    if len(name) > 255:
        raise DocumentValidationError("The file name is too long.")

    return name


def create_uploaded_document(
    db: Session,
    *,
    storage: FileStorage,
    uploader: User,
    category: DocumentCategory,
    title: str | None,
    description: str | None,
    filename: str | None,
    data: bytes,
) -> Document:
    """Validate an upload, store the file and create its database record.

    The record starts as "pending". Parsing and indexing happen afterwards
    in a background job, so the upload request returns quickly.
    """

    name = clean_filename(filename)

    if not data:
        raise DocumentValidationError("The uploaded file is empty.")

    # Raises UnsupportedFileTypeError if the type or contents are not allowed.
    extension, mime_type = validate_upload(name, data)

    content_hash = hashlib.sha256(data).hexdigest()

    # Only compare against documents this user may see. Otherwise a
    # "duplicate" error would reveal that a restricted file exists.
    visible = [item.value for item in allowed_categories(uploader.role)]
    duplicate = db.execute(
        select(Document.id)
        .where(
            Document.content_hash == content_hash,
            Document.is_active.is_(True),
            Document.category.in_(visible),
        )
        .limit(1)
    ).first()

    if duplicate is not None:
        raise DuplicateContentError("This file has already been uploaded.")

    # The server chooses the storage key. Clients never get to.
    storage_key = f"documents/{category.value}/{uuid4().hex}{extension}"
    storage.save(storage_key, data, mime_type)

    clean_title = (title or "").strip() or PurePath(name).stem

    try:
        return create_document(
            db,
            title=clean_title[:255],
            description=description,
            category=category.value,
            storage_key=storage_key,
            original_filename=name,
            mime_type=mime_type,
            file_size_bytes=len(data),
            uploaded_by_id=uploader.id,
            content_hash=content_hash,
        )
    except Exception:
        # Do not leave an orphaned file behind when the record was rejected.
        storage.delete(storage_key)
        raise
