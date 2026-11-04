from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.permissions import DocumentCategory


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    category: DocumentCategory
    storage_key: str = Field(min_length=1, max_length=1024)
    original_filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=100)
    file_size_bytes: int = Field(gt=0)

    @field_validator(
        "title",
        "storage_key",
        "original_filename",
        "mime_type",
    )
    @classmethod
    def reject_blank_strings(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("This field cannot be blank.")

        return value

    @field_validator("description")
    @classmethod
    def normalize_description(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        value = value.strip()
        return value or None


class DocumentResponse(BaseModel):
    id: int
    title: str
    description: str | None
    category: DocumentCategory
    original_filename: str
    mime_type: str
    file_size_bytes: int
    uploaded_by_id: int
    is_active: bool

    # Ingestion progress: pending -> processing -> ready (or failed).
    ingestion_status: str
    ingestion_error: str | None
    chunk_count: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
