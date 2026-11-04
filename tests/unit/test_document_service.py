import pytest
from sqlalchemy.orm import Session

from app.db.models import Document, User
from app.documents.service import create_document


def create_test_user(
    db_session: Session,
    *,
    email: str = "finance@example.com",
    is_active: bool = True,
) -> User:
    """Create a user for document service tests."""
    user = User(
        email=email,
        password_hash="test-password-hash",
        role="finance",
        is_active=is_active,
    )
    db_session.add(user)
    db_session.flush()
    return user


def create_test_document(
    db_session: Session,
    *,
    uploaded_by_id: int,
    **overrides,
) -> Document:
    """Create a document using the service under test."""
    data = {
        "title": "Quarterly Financial Report",
        "description": "Internal financial report",
        "category": "finance",
        "storage_key": "documents/quarterly-report.pdf",
        "original_filename": "quarterly-report.pdf",
        "mime_type": "application/pdf",
        "file_size_bytes": 1024,
        "uploaded_by_id": uploaded_by_id,
    }
    data.update(overrides)
    return create_document(db_session, **data)


def test_create_document_successfully(
    db_session: Session,
) -> None:
    user = create_test_user(db_session)

    document = create_test_document(
        db_session,
        uploaded_by_id=user.id,
    )

    assert document.id is not None
    assert document.title == "Quarterly Financial Report"
    assert document.category == "finance"
    assert document.uploaded_by_id == user.id
    assert document.is_active is True


def test_create_document_rejects_invalid_category(
    db_session: Session,
) -> None:
    user = create_test_user(db_session)

    with pytest.raises(
        ValueError,
        match="Invalid document category",
    ):
        create_test_document(
            db_session,
            uploaded_by_id=user.id,
            category="executive-secrets",
        )


def test_create_document_rejects_nonexistent_uploader(
    db_session: Session,
) -> None:
    with pytest.raises(
        ValueError,
        match="Uploader does not exist or is inactive",
    ):
        create_test_document(
            db_session,
            uploaded_by_id=999999,
        )


def test_create_document_rejects_inactive_uploader(
    db_session: Session,
) -> None:
    user = create_test_user(
        db_session,
        is_active=False,
    )

    with pytest.raises(
        ValueError,
        match="Uploader does not exist or is inactive",
    ):
        create_test_document(
            db_session,
            uploaded_by_id=user.id,
        )


def test_create_document_rejects_duplicate_storage_key(
    db_session: Session,
) -> None:
    user = create_test_user(db_session)

    create_test_document(
        db_session,
        uploaded_by_id=user.id,
    )

    with pytest.raises(
        ValueError,
        match="storage key already exists",
    ):
        create_test_document(
            db_session,
            uploaded_by_id=user.id,
        )


def test_create_document_rejects_negative_file_size(
    db_session: Session,
) -> None:
    user = create_test_user(db_session)

    with pytest.raises(
        ValueError,
        match="File size cannot be negative",
    ):
        create_test_document(
            db_session,
            uploaded_by_id=user.id,
            file_size_bytes=-1,
        )
