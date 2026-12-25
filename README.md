# DocPulse — Async Document Ingestion, Job Queue & Signed Webhook API

A modern **FastAPI + Pydantic v2 + SQLAlchemy 2.0 (Async) + Alembic** backend service for idempotent document ingestion, asynchronous sliding-window text chunking, job retries, and HMAC-SHA256 signed webhook delivery.

## Key Engineering Highlights

- **Modern Python Stack:** FastAPI (`lifespan`, `Annotated` dependencies), Pydantic v2 (`BaseSettings`, `ConfigDict`, model/field validators), and SQLAlchemy 2.0 async ORM (`AsyncSession`, `Mapped`, `mapped_column`, `select`).
- **Idempotent Ingestion & Async Job Queue:** `POST /api/v1/documents/` supports `Idempotency-Key` deduplication, computes SHA-256 content fingerprints, creates atomic `Document` + `IngestionJob` records, and schedules background chunking (`QUEUED` → `PROCESSING` → `COMPLETED` / `FAILED`) with manual job retry (`POST /api/v1/jobs/{id}/retry`).
- **HMAC-SHA256 Signed Webhooks:** Dispatches `document.completed` and `document.failed` events with `X-DocPulse-Signature: t=<ts>,v1=<hmac>` headers via `httpx.AsyncClient` and logs every delivery attempt in `webhook_deliveries`.
- **Security & Multi-Tenant Isolation:** Salted `scrypt` password hashing (constant-time `hmac.compare_digest`), stateless `PyJWT` `HS256` tokens, and strict `owner_id` authorization checks across documents, jobs, and webhook delivery logs.
- **Database & Migrations:** Async Alembic migrations (`alembic/versions/001_initial_schema.py`) supporting both local SQLite (`aiosqlite`) and production PostgreSQL (`asyncpg` via `docker-compose.yml`).

## Quick Start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# Run tests
pytest -v

# Start local API
uvicorn app.main:app --reload
```

Open interactive Swagger docs at `http://127.0.0.1:8000/docs`.
