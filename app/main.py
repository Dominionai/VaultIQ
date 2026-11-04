import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.chat.router import router as chat_router
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.providers import get_embedder, get_vector_store
from app.documents.router import router as documents_router
from app.users.router import router as users_router


configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create the Qdrant collection on startup. If Qdrant is not up yet the
    # API still starts, and /health/ready reports the problem. The collection
    # is also created on the first ingestion, so nothing breaks either way.
    if settings.environment != "test":
        try:
            get_vector_store().ensure_collection(get_embedder().dimension)
        except Exception:
            logger.warning("Could not prepare the vector collection", exc_info=True)

    yield


app = FastAPI(
    title="VaultIQ FinSolve RBAC RAG API",
    version="0.4.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Request-ID", "Retry-After"],
)


@app.middleware("http")
async def request_logging(request: Request, call_next):
    """Tag every request with an id and log how long it took."""

    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    started = time.perf_counter()

    response = await call_next(request)

    response.headers["X-Request-ID"] = request_id
    logger.info(
        "request",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        },
    )

    return response


app.include_router(health_router)
app.include_router(auth_router)
app.include_router(documents_router)
app.include_router(chat_router)
app.include_router(users_router)

# uv run uvicorn app.main:app --reload
