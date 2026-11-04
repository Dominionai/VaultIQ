import pytest

from app.core.config import settings


def upload(
    client,
    headers,
    *,
    category="finance",
    filename="report.txt",
    data=b"Quarterly revenue grew by twelve percent.",
    **fields,
):
    return client.post(
        "/documents/upload",
        headers=headers,
        data={"category": category, **fields},
        files={"file": (filename, data, "application/octet-stream")},
    )


def search(vector_store, embedder, query, categories):
    return vector_store.search(
        embedder.embed_query(query), categories=categories, limit=10, min_score=0.0
    )


def test_finance_user_can_upload_and_the_document_becomes_searchable(
    client, make_user, vector_store, embedder
):
    _, headers = make_user("finance")

    response = upload(client, headers, title="Q3 Report", description="Quarterly numbers")

    assert response.status_code == 202
    body = response.json()
    assert body["title"] == "Q3 Report"
    assert body["category"] == "finance"
    assert body["mime_type"] == "text/plain"

    # The background job has run: the document is indexed and ready.
    detail = client.get(f"/documents/{body['id']}", headers=headers).json()
    assert detail["ingestion_status"] == "ready"
    assert detail["chunk_count"] >= 1

    hits = search(vector_store, embedder, "quarterly revenue", ["finance"])
    assert hits and hits[0].document_id == body["id"]


def test_title_defaults_to_the_file_name(client, make_user):
    _, headers = make_user("finance")

    response = upload(client, headers, filename="budget-2026.txt")

    assert response.json()["title"] == "budget-2026"


def test_employees_cannot_upload(client, make_user):
    _, headers = make_user("employee")

    assert upload(client, headers, category="general").status_code == 403


def test_users_cannot_upload_to_categories_they_cannot_access(client, make_user):
    _, headers = make_user("finance")

    assert upload(client, headers, category="hr").status_code == 403


def test_executive_can_upload_to_any_category(client, make_user):
    _, headers = make_user("executive")

    for index, category in enumerate(["general", "finance", "marketing", "hr"]):
        response = upload(
            client, headers, category=category, data=f"Content number {index}".encode()
        )
        assert response.status_code == 202


def test_upload_requires_authentication(client):
    response = client.post(
        "/documents/upload",
        data={"category": "general"},
        files={"file": ("a.txt", b"hello", "text/plain")},
    )

    assert response.status_code in (401, 403)


def test_unsupported_file_type_is_rejected(client, make_user):
    _, headers = make_user("finance")

    response = upload(client, headers, filename="program.exe", data=b"MZ\x90\x00")

    assert response.status_code == 415


def test_renamed_file_is_rejected(client, make_user):
    _, headers = make_user("finance")

    response = upload(client, headers, filename="fake.pdf", data=b"just text, not a pdf")

    assert response.status_code == 415


def test_empty_file_is_rejected(client, make_user):
    _, headers = make_user("finance")

    assert upload(client, headers, data=b"").status_code == 400


def test_oversized_file_is_rejected(client, make_user, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_bytes", 100)
    _, headers = make_user("finance")

    assert upload(client, headers, data=b"x" * 101).status_code == 413
    assert upload(client, headers, data=b"x" * 100).status_code == 202


def test_duplicate_content_is_rejected(client, make_user):
    _, headers = make_user("finance")

    assert upload(client, headers).status_code == 202

    response = upload(client, headers, filename="renamed.txt")

    assert response.status_code == 409


def test_duplicate_check_does_not_reveal_documents_the_user_cannot_see(client, make_user):
    _, hr_headers = make_user("hr")
    _, finance_headers = make_user("finance")
    secret = b"Confidential compensation review."

    assert upload(client, hr_headers, category="hr", data=secret).status_code == 202

    # Finance cannot see HR documents, so this must not be reported as a duplicate.
    assert upload(client, finance_headers, category="finance", data=secret).status_code == 202


def test_path_in_filename_is_stripped(client, make_user):
    _, headers = make_user("finance")

    response = upload(client, headers, filename="../../etc/evil.txt")

    assert response.status_code == 202
    assert response.json()["original_filename"] == "evil.txt"


def test_failed_ingestion_is_reported_on_the_document(client, make_user):
    _, headers = make_user("finance")

    response = upload(client, headers, data=b"   \n  ")
    detail = client.get(f"/documents/{response.json()['id']}", headers=headers).json()

    assert detail["ingestion_status"] == "failed"
    assert "No text" in detail["ingestion_error"]


def test_pdf_upload_keeps_page_numbers(client, make_user, make_pdf, vector_store, embedder):
    _, headers = make_user("finance")
    pdf = make_pdf(["Introduction to the annual plan", "Capital expenditure budget details"])

    response = upload(client, headers, filename="plan.pdf", data=pdf)
    assert response.status_code == 202

    hits = search(vector_store, embedder, "capital expenditure budget", ["finance"])
    assert hits[0].page == 2


def test_docx_upload_is_indexed(client, make_user, make_docx, vector_store, embedder):
    _, headers = make_user("marketing")
    data = make_docx(["Brand campaign launch schedule for spring"])

    response = upload(client, headers, category="marketing", filename="campaign.docx", data=data)

    assert response.status_code == 202
    assert search(vector_store, embedder, "campaign launch", ["marketing"])


def test_upload_is_recorded_in_the_audit_log(client, make_user, db_session):
    from sqlalchemy import select

    from app.db.models import AuditLog

    user, headers = make_user("finance")

    document_id = upload(client, headers).json()["id"]

    entry = db_session.execute(
        select(AuditLog).where(AuditLog.action == "document.upload")
    ).scalar_one()
    assert entry.user_id == user.id
    assert entry.resource_id == str(document_id)


def test_uploaded_documents_respect_role_visibility_in_the_list(client, make_user):
    _, finance_headers = make_user("finance")
    _, employee_headers = make_user("employee")
    upload(client, finance_headers, category="finance")

    assert len(client.get("/documents", headers=finance_headers).json()) == 1
    assert client.get("/documents", headers=employee_headers).json() == []


@pytest.mark.parametrize("role", ["employee", "marketing", "hr"])
def test_roles_without_access_get_403_for_a_finance_document(client, make_user, role):
    _, finance_headers = make_user("finance")
    document_id = upload(client, finance_headers).json()["id"]
    _, headers = make_user(role)

    assert client.get(f"/documents/{document_id}", headers=headers).status_code == 403
