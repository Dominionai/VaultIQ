from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ChatTurn(BaseModel):
    """One earlier message in the conversation."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)

    # The browser keeps the conversation and sends the last few turns back,
    # so the server stays stateless and easy to scale.
    history: list[ChatTurn] = Field(default_factory=list, max_length=6)

    @field_validator("question")
    @classmethod
    def reject_blank_question(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("The question cannot be blank.")

        return value


class SourceResponse(BaseModel):
    """A document excerpt the answer is based on. [n] in the answer is sources[n-1]."""

    document_id: int
    title: str
    category: str
    page: int | None
    score: float
    snippet: str
    # False when the answer does not cite this excerpt (the UI hides these).
    cited: bool = True


class ChatResponse(BaseModel):
    answer: str
    sources: list[SourceResponse]
    cached: bool
