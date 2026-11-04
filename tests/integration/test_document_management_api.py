from app.core.cache import get_corpus_version


def upload(client, headers, *, category="finance", data=b"Net revenue rose in the third quarter."):
    response = client.post(
        "/documents/upload",
        headers=headers,
        data={"category": category},
        files={"file": ("report.txt", data, "text/plain")},
    )
    assert response.status_code == 202
    return response.json()["id"]


def searchable(vector_store, embedder, query, categories):
    return bool(
        vector_store.search(
            embedder.embed_query(query), categories=categories, limit=5, min_score=0.0
        )
    )


def test_uploader_can_delete_their_document(client, make_user, vector_store, embedder):
    _, headers = make_user("finance")
    document_id = upload(client, headers)

    assert client.delete(f"/documents/{document_id}", headers=headers).status_code == 204

    assert client.get(f"/documents/{document_id}", headers=headers).status_code == 404
    assert client.get("/documents", headers=headers).json() == []
    assert not searchable(vector_store, embedder, "net revenue", ["finance"])


def test_executive_can_delete_any_document(client, make_user):
    _, finance_headers = make_user("finance")
    _, executive_headers = make_user("executive")
    document_id = upload(client, finance_headers)

    assert client.delete(f"/documents/{document_id}", headers=executive_headers).status_code == 204


def test_colleague_with_access_cannot_delete_someone_elses_document(client, make_user):
    _, owner_headers = make_user("finance")
    _, colleague_headers = make_user("finance")
    document_id = upload(client, owner_headers)

    response = client.delete(f"/documents/{document_id}", headers=colleague_headers)

    assert response.status_code == 403
    assert client.get(f"/documents/{document_id}", headers=owner_headers).status_code == 200


def test_user_without_access_cannot_even_learn_the_document_exists(client, make_user):
    _, finance_headers = make_user("finance")
    _, hr_headers = make_user("hr")
    document_id = upload(client, finance_headers)

    delete_response = client.delete(f"/documents/{document_id}", headers=hr_headers)
    reindex_response = client.post(f"/documents/{document_id}/reindex", headers=hr_headers)

    assert delete_response.status_code == 404
    assert reindex_response.status_code == 404


def test_deleting_an_unknown_document_returns_404(client, make_user):
    _, headers = make_user("finance")

    assert client.delete("/documents/999999", headers=headers).status_code == 404


def test_deleting_twice_returns_404_the_second_time(client, make_user):
    _, headers = make_user("finance")
    document_id = upload(client, headers)

    assert client.delete(f"/documents/{document_id}", headers=headers).status_code == 204
    assert client.delete(f"/documents/{document_id}", headers=headers).status_code == 404


def test_delete_requires_authentication(client):
    assert client.delete("/documents/1").status_code in (401, 403)


def test_deleted_content_can_be_uploaded_again(client, make_user):
    _, headers = make_user("finance")
    document_id = upload(client, headers)
    client.delete(f"/documents/{document_id}", headers=headers)

    upload(client, headers)


def test_delete_and_upload_change_the_corpus_version(client, make_user, redis_client):
    _, headers = make_user("finance")
    before = get_corpus_version(redis_client)

    document_id = upload(client, headers)
    after_upload = get_corpus_version(redis_client)
    client.delete(f"/documents/{document_id}", headers=headers)
    after_delete = get_corpus_version(redis_client)

    assert len({before, after_upload, after_delete}) == 3


def test_delete_is_recorded_in_the_audit_log(client, make_user, db_session):
    from sqlalchemy import select

    from app.db.models import AuditLog

    user, headers = make_user("finance")
    document_id = upload(client, headers)

    client.delete(f"/documents/{document_id}", headers=headers)

    entry = db_session.execute(
        select(AuditLog).where(AuditLog.action == "document.delete")
    ).scalar_one()
    assert entry.user_id == user.id
    assert entry.resource_id == str(document_id)


def test_reindex_restores_a_failed_document(client, make_user, storage, db_session):
    from app.db.models import Document

    _, headers = make_user("finance")
    document_id = upload(client, headers, data=b"   ")
    document = db_session.get(Document, document_id)
    assert document.ingestion_status == "failed"

    storage.save(document.storage_key, b"Real content arrives later.", "text/plain")
    response = client.post(f"/documents/{document_id}/reindex", headers=headers)

    assert response.status_code == 202
    db_session.refresh(document)
    assert document.ingestion_status == "ready"


def test_reindex_is_refused_for_non_owners(client, make_user):
    _, owner_headers = make_user("finance")
    _, colleague_headers = make_user("finance")
    document_id = upload(client, owner_headers)

    response = client.post(f"/documents/{document_id}/reindex", headers=colleague_headers)

    assert response.status_code == 403


def test_reindex_is_refused_while_processing(client, make_user, db_session):
    from app.db.models import Document

    _, headers = make_user("finance")
    document_id = upload(client, headers)
    db_session.get(Document, document_id).ingestion_status = "processing"
    db_session.flush()

    assert client.post(f"/documents/{document_id}/reindex", headers=headers).status_code == 409
