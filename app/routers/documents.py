import hashlib
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Response,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from ..database import AsyncSessionLocal, get_db
from ..models import Document, IngestionJob, User
from ..schemas import (
    DocumentCreate,
    DocumentDetailOut,
    DocumentIngestResponse,
    DocumentSummaryOut,
    IngestionJobOut,
    PaginatedDocumentsOut,
)
from ..security import get_current_user
from ..services.worker import process_ingestion_job

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])


def get_worker_session_factory() -> async_sessionmaker[AsyncSession]:
    return AsyncSessionLocal


@router.post("/", response_model=DocumentIngestResponse, status_code=status.HTTP_202_ACCEPTED)
async def ingest_document(
    payload: DocumentCreate,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    session_factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_worker_session_factory)],
    idempotency_key_header: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    effective_idem_key = payload.idempotency_key or (
        idempotency_key_header.strip() if idempotency_key_header and idempotency_key_header.strip() else None
    )

    if effective_idem_key:
        existing_res = await db.execute(
            select(Document)
            .options(selectinload(Document.job))
            .where(
                Document.owner_id == current_user.id,
                Document.idempotency_key == effective_idem_key,
            )
        )
        existing_doc = existing_res.scalar_one_or_none()
        if existing_doc is not None and existing_doc.job is not None:
            return DocumentIngestResponse(
                idempotent_replay=True,
                document=DocumentSummaryOut.model_validate(existing_doc),
                job=IngestionJobOut.model_validate(existing_doc.job),
            )

    content_hash = hashlib.sha256(payload.content.encode("utf-8")).hexdigest()
    document = Document(
        owner_id=current_user.id,
        title=payload.title,
        source_type=payload.source_type,
        content=payload.content,
        content_sha256=content_hash,
        idempotency_key=effective_idem_key,
        chunk_size=payload.chunk_size,
        chunk_overlap=payload.chunk_overlap,
        status="QUEUED",
        chunk_count=0,
    )
    db.add(document)
    await db.flush()

    job = IngestionJob(
        document_id=document.id,
        owner_id=current_user.id,
        status="QUEUED",
    )
    db.add(job)
    await db.commit()
    await db.refresh(document)
    await db.refresh(job)

    background_tasks.add_task(process_ingestion_job, job.id, session_factory)

    return DocumentIngestResponse(
        idempotent_replay=False,
        document=DocumentSummaryOut.model_validate(document),
        job=IngestionJobOut.model_validate(job),
    )


@router.get("/", response_model=PaginatedDocumentsOut)
async def list_documents(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
    doc_status: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
):
    filters = [Document.owner_id == current_user.id]
    if doc_status:
        filters.append(Document.status == doc_status.strip().upper())
    if q and q.strip():
        filters.append(Document.title.ilike(f"%{q.strip()}%"))

    total_res = await db.execute(select(func.count(Document.id)).where(*filters))
    total = int(total_res.scalar_one() or 0)

    offset = (page - 1) * limit
    items_res = await db.execute(
        select(Document)
        .where(*filters)
        .order_by(Document.created_at.desc(), Document.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = [DocumentSummaryOut.model_validate(d) for d in items_res.scalars().all()]

    return PaginatedDocumentsOut(
        items=items,
        page=page,
        limit=limit,
        total=total,
        has_more=(offset + len(items)) < total,
    )


@router.get("/{doc_id}", response_model=DocumentDetailOut)
async def get_document(
    doc_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    res = await db.execute(
        select(Document)
        .options(selectinload(Document.job), selectinload(Document.chunks))
        .where(Document.id == doc_id)
    )
    document = res.scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if document.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return DocumentDetailOut.model_validate(document)


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    doc_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    res = await db.execute(select(Document).where(Document.id == doc_id))
    document = res.scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if document.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    await db.delete(document)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
