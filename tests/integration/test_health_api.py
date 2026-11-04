from redis.exceptions import RedisError

from app.core.redis import get_redis
from app.main import app


def test_liveness_needs_no_login(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_reports_every_dependency(client):
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"postgres": "ok", "redis": "ok", "qdrant": "ok"},
    }


def test_readiness_turns_503_when_a_dependency_is_down(client):
    class BrokenRedis:
        def ping(self):
            raise RedisError("down")

    app.dependency_overrides[get_redis] = lambda: BrokenRedis()

    response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["redis"] == "unavailable"
    assert body["checks"]["postgres"] == "ok"


def test_responses_carry_a_request_id(client):
    response = client.get("/health")

    assert response.headers["X-Request-ID"]


def test_a_supplied_request_id_is_echoed_back(client):
    response = client.get("/health", headers={"X-Request-ID": "trace-123"})

    assert response.headers["X-Request-ID"] == "trace-123"
