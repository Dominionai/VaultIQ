import logging
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, status
from redis import Redis
from sqlalchemy.orm import Session

from app.chat.schemas import ChatRequest, ChatResponse
from app.chat.service import answer_question
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.providers import get_embedder, get_llm, get_vector_store
from app.core.rate_limit import enforce_rate_limit
from app.core.redis import get_redis
from app.db.models import User
from app.db.session import get_db
from app.llm.base import LLMClient, LLMError, LLMNotConfiguredError
from app.vectorstore.base import VectorStore
from app.vectorstore.embeddings import Embedder


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/chat",
    tags=["Chat"],
)


@router.post("", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    redis_client: Redis = Depends(get_redis),
    embedder: Embedder = Depends(get_embedder),
    vector_store: VectorStore = Depends(get_vector_store),
    llm: LLMClient = Depends(get_llm),
) -> ChatResponse:
    """Ask a question. The answer only draws on documents your role can read."""

    # Each call can cost an LLM request, so limit them per user.
    enforce_rate_limit(
        redis_client,
        scope="chat",
        identifier=str(current_user.id),
        limit=settings.rate_limit_chat_per_minute,
    )

    try:
        result = answer_question(
            db,
            redis_client,
            user=current_user,
            question=payload.question,
            history=[turn.model_dump() for turn in payload.history],
            embedder=embedder,
            vector_store=vector_store,
            llm=llm,
        )
    except LLMNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except LLMError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The language model is unavailable right now. Please try again.",
        ) from exc

    return ChatResponse(
        answer=result.answer,
        sources=[asdict(source) for source in result.sources],
        cached=result.cached,
    )
