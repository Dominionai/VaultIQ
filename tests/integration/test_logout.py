def test_logout_revokes_the_token(client, make_user):
    _, headers = make_user("employee")

    assert client.get("/auth/me", headers=headers).status_code == 200

    response = client.post("/auth/logout", headers=headers)
    assert response.status_code == 204

    # The signature is still valid, but the token is on the denylist.
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_logout_does_not_affect_other_sessions(client, make_user):
    user, headers_one = make_user("employee")

    from app.core.security import create_access_token

    headers_two = {"Authorization": f"Bearer {create_access_token(user_id=user.id)}"}

    client.post("/auth/logout", headers=headers_one)

    assert client.get("/auth/me", headers=headers_one).status_code == 401
    assert client.get("/auth/me", headers=headers_two).status_code == 200


def test_logout_requires_authentication(client):
    response = client.post("/auth/logout")

    assert response.status_code in (401, 403)


def test_redis_outage_blocks_authentication_instead_of_skipping_the_check(client, make_user):
    from fastapi import status
    from redis.exceptions import RedisError

    from app.core.redis import get_redis
    from app.main import app

    class BrokenRedis:
        def exists(self, *args, **kwargs):
            raise RedisError("down")

    _, headers = make_user("employee")
    app.dependency_overrides[get_redis] = lambda: BrokenRedis()

    response = client.get("/auth/me", headers=headers)

    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
