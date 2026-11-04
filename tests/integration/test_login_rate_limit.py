from app.core.config import settings


def register(client, email="rate@example.com", password="CorrectHorse123"):
    response = client.post(
        "/auth/register",
        json={"email": email, "password": password},
    )
    assert response.status_code == 201


def login(client, email, password):
    return client.post(
        "/auth/login",
        data={"username": email, "password": password},
    )


def test_repeated_failed_logins_are_throttled(client):
    register(client)
    limit = settings.rate_limit_login_per_minute

    for _ in range(limit):
        assert login(client, "rate@example.com", "wrong-password").status_code == 401

    response = login(client, "rate@example.com", "wrong-password")

    assert response.status_code == 429
    assert "Retry-After" in response.headers


def test_throttle_is_per_email(client):
    register(client)
    limit = settings.rate_limit_login_per_minute

    for _ in range(limit + 1):
        login(client, "rate@example.com", "wrong-password")

    # A different account from the same client is not blocked.
    register(client, email="other@example.com")
    response = login(client, "other@example.com", "CorrectHorse123")

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
