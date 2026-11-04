import logging
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.core.cache import bump_corpus_version
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.permissions import (
    DocumentCategory,
    can_access_document,
    can_upload_documents,
)
from app.core.providers import (
    get_embedder,
    get_session_scope,
    get_storage,
    get_vector_store,
)
from app.core.redis import get_redis
from app.db.models import Document, IngestionStatus, User
from app.db.session import get_db
from app.documents.schemas import DocumentCreate, DocumentResponse
from app.documents.service import (
    DocumentAlreadyExistsError,
    DocumentManagementPermissionError,
    DocumentNotFoundError,
    DocumentValidationError,
    create_document,
    get_manageable_document,
)
from app.documents.uploads import create_uploaded_document
from app.ingestion.parsers import UnsupportedFileTypeError
from app.ingestion.pipeline import run_ingestion_job
from app.storage.base import FileStorage, StorageError, StorageObjectNotFoundError
from app.vectorstore.base import VectorStore
from app.vectorstore.embeddings import Embedder


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
)


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    deprecated=True,
)
def create_document_endpoint(
    document_data: DocumentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Document:
    """Create document metadata if the user's role can access its category.

    Deprecated: this stores metadata only, with a client-chosen storage key.
    Use POST /documents/upload, which stores the file and indexes it.
    """

    if not can_access_document(
        current_user.role,
        document_data.category,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to create documents in this category.",
        )

    try:
        return create_document(
            db,
            title=document_data.title,
            description=document_data.description,
            category=document_data.category.value,
            storage_key=document_data.storage_key,
            original_filename=document_data.original_filename,
            mime_type=document_data.mime_type,
            file_size_bytes=document_data.file_size_bytes,
            uploaded_by_id=current_user.id,
        )
    except DocumentAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/upload",
    response_model=DocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    category: DocumentCategory = Form(...),
    title: str | None = Form(default=None, max_length=255),
    description: str | None = Form(default=None, max_length=2000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: FileStorage = Depends(get_storage),
    embedder: Embedder = Depends(get_embedder),
    vector_store: VectorStore = Depends(get_vector_store),
    redis_client: Redis = Depends(get_redis),
    session_scope=Depends(get_session_scope),
) -> Document:
    """Upload a file. It is stored now and indexed in the background.

    Poll GET /documents/{id} until ingestion_status is "ready" or "failed".
    """

    # Check permissions before reading any bytes.
    if not can_upload_documents(current_user.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role is not allowed to upload documents.",
        )

    if not can_access_document(current_user.role, category):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to upload to this category.",
        )

    # Read one byte past the limit so we can tell "exactly at" from "over".
    data = file.file.read(settings.max_upload_bytes + 1)

    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=(
                "The file is too large. The limit is "
                f"{settings.max_upload_bytes // (1024 * 1024)} MB."
            ),
        )

    try:
        document = create_uploaded_document(
            db,
            storage=storage,
            uploader=current_user,
            category=category,
            title=title,
            description=description,
            filename=file.filename,
            data=data,
        )
    except UnsupportedFileTypeError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc
    except DocumentAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except DocumentValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except StorageError as exc:
        logger.exception("Storage failure during upload")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File storage is temporarily unavailable.",
        ) from exc

    record_event(
        db,
        user_id=current_user.id,
        action="document.upload",
        resource_type="document",
        resource_id=document.id,
        details={
            "category": category.value,
            "filename": document.original_filename,
            "size_bytes": document.file_size_bytes,
        },
    )

    background_tasks.add_task(
        run_ingestion_job,
        document.id,
        session_scope,
        storage,
        embedder,
        vector_store,
        redis_client,
    )

    return document


@router.get(
    "",
    response_model=list[DocumentResponse],
)
def list_documents(
    category: DocumentCategory | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[Document]:
    """List authorized active documents with pagination."""

    statement = select(Document).where(Document.is_active.is_(True))

    if category is not None:
        if not can_access_document(current_user.role, category):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this category.",
            )

        statement = statement.where(Document.category == category.value)
    else:
        allowed_categories = [
            item.value for item in DocumentCategory if can_access_document(current_user.role, item)
        ]

        statement = statement.where(Document.category.in_(allowed_categories))

    statement = statement.order_by(Document.id).offset(skip).limit(limit)

    return list(db.execute(statement).scalars().all())


@router.get(
    "/{document_id}",
    response_model=DocumentResponse,
)
def get_document_endpoint(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Document:
    """Retrieve an active document only when the user's role allows access."""

    document = db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.is_active.is_(True),
        )
    ).scalar_one_or_none()

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    try:
        category = DocumentCategory(document.category)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this document.",
        ) from None

    if not can_access_document(current_user.role, category):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this document.",
        )

    return document


# Types a browser can show safely in a tab. Everything else is sent as a download.
_INLINE_TYPES = {"application/pdf", "text/plain"}


@router.get("/{document_id}/download")
def download_document_endpoint(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: FileStorage = Depends(get_storage),
) -> Response:
    """Send the original file, only when the user's role may read its category."""

    # Reuses the same lookup and role check as GET /documents/{id}.
    document = get_document_endpoint(document_id, db, current_user)

    try:
        data = storage.read(document.storage_key)
    except StorageObjectNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The original file is no longer available.",
        ) from None
    except StorageError:
        logger.exception("Could not read document %s from storage", document.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File storage is temporarily unavailable.",
        ) from None

    mime = (document.mime_type or "").split(";")[0].strip().lower()
    if mime not in _INLINE_TYPES:
        mime = "application/octet-stream"

    disposition = "inline" if mime in _INLINE_TYPES else "attachment"
    filename = quote(document.original_filename, safe="")

    return Response(
        content=data,
        media_type=mime,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_document_endpoint(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    vector_store: VectorStore = Depends(get_vector_store),
    redis_client: Redis = Depends(get_redis),
) -> Response:
    """Remove a document from search. Uploader or executive only.

    The row is kept (soft delete) so the audit trail stays intact. The
    vectors are removed so the document can no longer be retrieved.
    """

    try:
        document = get_manageable_document(
            db,
            user=current_user,
            document_id=document_id,
        )
    except DocumentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DocumentManagementPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    document.is_active = False
    record_event(
        db,
        user_id=current_user.id,
        action="document.delete",
        resource_type="document",
        resource_id=document.id,
        details={"category": document.category},
        commit=False,
    )
    db.commit()

    # Retrieval also re-checks is_active in Postgres, so even if this call
    # fails the document stays invisible. We still try to clean up.
    try:
        vector_store.delete_document(document.id)
    except Exception:
        logger.warning(
            "Could not remove vectors for document %s",
            document.id,
            exc_info=True,
        )

    bump_corpus_version(redis_client)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{document_id}/reindex",
    response_model=DocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def reindex_document_endpoint(
    document_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: FileStorage = Depends(get_storage),
    embedder: Embedder = Depends(get_embedder),
    vector_store: VectorStore = Depends(get_vector_store),
    redis_client: Redis = Depends(get_redis),
    session_scope=Depends(get_session_scope),
) -> Document:
    """Run ingestion again, for example after a failure. Uploader or executive."""

    try:
        document = get_manageable_document(
            db,
            user=current_user,
            document_id=document_id,
        )
    except DocumentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DocumentManagementPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    if document.ingestion_status == IngestionStatus.PROCESSING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This document is already being processed.",
        )

    document.ingestion_status = IngestionStatus.PENDING.value
    document.ingestion_error = None
    record_event(
        db,
        user_id=current_user.id,
        action="document.reindex",
        resource_type="document",
        resource_id=document.id,
        commit=False,
    )
    db.commit()
    db.refresh(document)

    background_tasks.add_task(
        run_ingestion_job,
        document.id,
        session_scope,
        storage,
        embedder,
        vector_store,
        redis_client,
    )

    return document
