from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


# ── Auth & Users ────────────────────────────────────────────────────────────────

class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, min_length=2, max_length=120)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower() if isinstance(v, str) else v


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str | None
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: UserOut


# ── Documents & Jobs ────────────────────────────────────────────────────────────

class DocumentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    source_type: Literal["markdown", "text", "pdf_extract", "html"] = "markdown"
    content: str = Field(min_length=10, max_length=200000)
    chunk_size: int = Field(default=400, ge=50, le=4000)
    chunk_overlap: int = Field(default=50, ge=0, le=1000)
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=128)

    @field_validator("title", "content")
    @classmethod
    def strip_text(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Field cannot be blank")
        return stripped

    @model_validator(mode="after")
    def validate_overlap(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        return self


class DocumentChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    chunk_index: int
    text: str
    char_start: int
    char_end: int
    word_count: int


class IngestionJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    status: str
    attempts: int
    max_attempts: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class DocumentSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int
    title: str
    source_type: str
    content_sha256: str
    idempotency_key: str | None
    chunk_size: int
    chunk_overlap: int
    status: str
    chunk_count: int
    created_at: datetime
    updated_at: datetime


class DocumentDetailOut(DocumentSummaryOut):
    content: str
    job: IngestionJobOut | None = None
    chunks: list[DocumentChunkOut] = Field(default_factory=list)


class DocumentIngestResponse(BaseModel):
    idempotent_replay: bool = False
    document: DocumentSummaryOut
    job: IngestionJobOut


class PaginatedDocumentsOut(BaseModel):
    items: list[DocumentSummaryOut]
    page: int
    limit: int
    total: int
    has_more: bool


# ── Webhooks ────────────────────────────────────────────────────────────────────

WebhookEventType = Literal["document.completed", "document.failed"]


class WebhookCreate(BaseModel):
    target_url: str = Field(min_length=8, max_length=1000)
    signing_secret: str = Field(min_length=12, max_length=255)
    events: list[WebhookEventType] = Field(default_factory=lambda: ["document.completed", "document.failed"], min_length=1)

    @field_validator("target_url")
    @classmethod
    def validate_http_url(cls, v: str) -> str:
        trimmed = v.strip()
        if not (trimmed.startswith("http://") or trimmed.startswith("https://")):
            raise ValueError("target_url must start with http:// or https://")
        return trimmed


class WebhookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    target_url: str
    events: list[str]
    active: bool
    created_at: datetime

    @field_validator("events", mode="before")
    @classmethod
    def split_events(cls, v):
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v


class WebhookDeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    subscription_id: int
    document_id: int
    event_type: str
    http_status: int | None
    success: bool
    signature_header: str
    error_message: str | None
    delivered_at: datetime


class MetricsOut(BaseModel):
    total_documents: int
    completed_documents: int
    failed_documents: int
    total_chunks: int
    total_webhook_deliveries: int
    successful_webhook_deliveries: int
