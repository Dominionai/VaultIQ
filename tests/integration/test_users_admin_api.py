import pytest


def test_executive_can_list_users(client, make_user):
    _, headers = make_user("executive")
    make_user("employee")

    response = client.get("/users", headers=headers)

    assert response.status_code == 200
    assert len(response.json()) >= 2
    assert "password_hash" not in response.json()[0]


@pytest.mark.parametrize("role", ["employee", "finance", "marketing", "hr"])
def test_other_roles_cannot_list_users(client, make_user, role):
    _, headers = make_user(role)

    assert client.get("/users", headers=headers).status_code == 403


def test_list_users_requires_authentication(client):
    assert client.get("/users").status_code in (401, 403)


def test_executive_can_promote_a_user(client, make_user):
    _, headers = make_user("executive")
    target, _ = make_user("employee")

    response = client.patch(
        f"/users/{target.id}",
        json={"role": "finance"},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["role"] == "finance"


def test_non_executive_cannot_promote_anyone(client, make_user):
    _, headers = make_user("hr")
    target, _ = make_user("employee")

    response = client.patch(
        f"/users/{target.id}",
        json={"role": "executive"},
        headers=headers,
    )

    assert response.status_code == 403


def test_employee_cannot_promote_themselves(client, make_user):
    user, headers = make_user("employee")

    response = client.patch(
        f"/users/{user.id}",
        json={"role": "executive"},
        headers=headers,
    )

    assert response.status_code == 403


def test_executive_cannot_demote_themselves(client, make_user):
    admin, headers = make_user("executive")

    response = client.patch(
        f"/users/{admin.id}",
        json={"role": "employee"},
        headers=headers,
    )

    assert response.status_code == 400


def test_unknown_role_is_rejected(client, make_user):
    _, headers = make_user("executive")
    target, _ = make_user("employee")

    response = client.patch(
        f"/users/{target.id}",
        json={"role": "superuser"},
        headers=headers,
    )

    assert response.status_code == 422


def test_empty_update_is_rejected(client, make_user):
    _, headers = make_user("executive")
    target, _ = make_user("employee")

    response = client.patch(f"/users/{target.id}", json={}, headers=headers)

    assert response.status_code == 422


def test_unknown_user_returns_404(client, make_user):
    _, headers = make_user("executive")

    response = client.patch(
        "/users/999999",
        json={"role": "hr"},
        headers=headers,
    )

    assert response.status_code == 404


def test_deactivated_user_loses_access(client, make_user):
    _, admin_headers = make_user("executive")
    target, target_headers = make_user("employee")

    assert client.get("/auth/me", headers=target_headers).status_code == 200

    client.patch(
        f"/users/{target.id}",
        json={"is_active": False},
        headers=admin_headers,
    )

    assert client.get("/auth/me", headers=target_headers).status_code == 401
