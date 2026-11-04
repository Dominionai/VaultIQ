import logging

from fastapi import APIRouter, Depends, Response, status
from redis import Redis
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.providers import get_vector_store
from app.core.redis import get_redis
from app.db.session import get_db
from app.vectorstore.base import VectorStore


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/health",
    tags=["Health"],
)


@router.get("")
def liveness() -> dict[str, str]:
    """Is the process up? Used by container and load balancer checks."""

    return {"status": "ok"}


@router.get("/ready")
def readiness(
    response: Response,
    db: Session = Depends(get_db),
    redis_client: Redis = Depends(get_redis),
    vector_store: VectorStore = Depends(get_vector_store),
) -> dict[str, object]:
    """Can the app reach every dependency it needs to serve requests?"""

    checks: dict[str, str] = {}

    def run(name: str, check) -> None:
        try:
            check()
            checks[name] = "ok"
        except Exception:
            logger.warning("Readiness check failed: %s", name, exc_info=True)
            checks[name] = "unavailable"

    run("postgres", lambda: db.execute(text("SELECT 1")))
    run("redis", redis_client.ping)
    run("qdrant", vector_store.ping)

    healthy = all(value == "ok" for value in checks.values())

    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {"status": "ok" if healthy else "degraded", "checks": checks}
