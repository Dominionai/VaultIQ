from tests.integration.test_document_upload_api import upload


def test_user_who_can_read_the_category_downloads_the_original_file(client, make_user):
    _, finance = make_user("finance")
    data = b"Quarterly revenue grew by twelve percent."
    document_id = upload(client, finance, data=data, filename="report.txt").json()["id"]

    response = client.get(f"/documents/{document_id}/download", headers=finance)

    assert response.status_code == 200
    assert response.content == data
    assert response.headers["content-type"].startswith("text/plain")
    assert "report.txt" in response.headers["content-disposition"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_executive_can_download_any_category(client, make_user):
    _, finance = make_user("finance")
    _, executive = make_user("executive")
    document_id = upload(client, finance).json()["id"]

    assert client.get(f"/documents/{document_id}/download", headers=executive).status_code == 200


def test_other_roles_are_refused_the_download(client, make_user):
    _, finance = make_user("finance")
    document_id = upload(client, finance).json()["id"]

    for role in ("employee", "hr", "marketing"):
        _, headers = make_user(role)
        response = client.get(f"/documents/{document_id}/download", headers=headers)
        assert response.status_code == 403, role


def test_download_needs_a_login(client, make_user):
    _, finance = make_user("finance")
    document_id = upload(client, finance).json()["id"]

    assert client.get(f"/documents/{document_id}/download").status_code == 401


def test_unknown_document_is_404(client, make_user):
    _, finance = make_user("finance")

    assert client.get("/documents/999999/download", headers=finance).status_code == 404
