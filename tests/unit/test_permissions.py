import pytest

from app.core.permissions import (
    DocumentCategory,
    can_access_document,
)


@pytest.mark.parametrize(
    ("role", "category", "expected"),
    [
        ("employee", DocumentCategory.GENERAL, True),
        ("employee", DocumentCategory.FINANCE, False),
        ("finance", DocumentCategory.FINANCE, True),
        ("finance", DocumentCategory.HR, False),
        ("marketing", DocumentCategory.MARKETING, True),
        ("marketing", DocumentCategory.FINANCE, False),
        ("hr", DocumentCategory.HR, True),
        ("hr", DocumentCategory.MARKETING, False),
        ("executive", DocumentCategory.GENERAL, True),
        ("executive", DocumentCategory.FINANCE, True),
        ("executive", DocumentCategory.HR, True),
        ("executive", DocumentCategory.MARKETING, True),
        ("unknown-role", DocumentCategory.GENERAL, False),
    ],
)
def test_document_access_policy(role, category, expected):
    assert can_access_document(role, category) is expected


def test_executive_can_access_every_category():
    from app.core.permissions import allowed_categories

    assert set(allowed_categories("executive")) == set(DocumentCategory)


def test_allowed_categories_matches_the_policy():
    from app.core.permissions import allowed_categories

    assert allowed_categories("employee") == [DocumentCategory.GENERAL]
    assert set(allowed_categories("finance")) == {
        DocumentCategory.GENERAL,
        DocumentCategory.FINANCE,
    }
    assert allowed_categories("unknown-role") == []


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("employee", False),
        ("finance", True),
        ("marketing", True),
        ("hr", True),
        ("executive", True),
        ("unknown-role", False),
    ],
)
def test_upload_permission(role, expected):
    from app.core.permissions import can_upload_documents

    assert can_upload_documents(role) is expected
