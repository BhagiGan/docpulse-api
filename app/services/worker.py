import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..database import AsyncSessionLocal
from ..models import Document, DocumentChunk, IngestionJob, utcnow
from .chunker import split_into_chunks
from .webhooks import dispatch_webhooks_for_event


async def process_ingestion_job(
    job_id: int,
    session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    async with session_factory() as db:
        job_res = await db.execute(select(IngestionJob).where(IngestionJob.id == job_id))
        job = job_res.scalar_one_or_none()
        if job is None:
            return

        doc_res = await db.execute(select(Document).where(Document.id == job.document_id))
        document = doc_res.scalar_one_or_none()
        if document is None:
            return

        job.status = "PROCESSING"
        job.attempts += 1
        job.started_at = utcnow()
        job.error_message = None
        document.status = "PROCESSING"
        await db.commit()

        try:
            await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
            slices = split_into_chunks(
                document.content,
                chunk_size=document.chunk_size,
                chunk_overlap=document.chunk_overlap,
            )
            if not slices:
                raise ValueError("Document produced zero chunks")

            chunk_rows = [
                DocumentChunk(
                    document_id=document.id,
                    chunk_index=s.chunk_index,
                    text=s.text,
                    char_start=s.char_start,
                    char_end=s.char_end,
                    word_count=s.word_count,
                )
                for s in slices
            ]
            db.add_all(chunk_rows)

            document.status = "COMPLETED"
            document.chunk_count = len(chunk_rows)
            job.status = "COMPLETED"
            job.completed_at = utcnow()
            await db.flush()

            await dispatch_webhooks_for_event(
                db=db,
                owner_id=document.owner_id,
                document=document,
                event_type="document.completed",
                http_client=http_client,
            )
            await db.commit()
        except Exception as exc:
            document.status = "FAILED"
            job.status = "FAILED"
            job.error_message = str(exc)[:1000]
            job.completed_at = utcnow()
            await db.flush()

            await dispatch_webhooks_for_event(
                db=db,
                owner_id=document.owner_id,
                document=document,
                event_type="document.failed",
                http_client=http_client,
            )
            await db.commit()
