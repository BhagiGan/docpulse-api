from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..database import get_db
from ..models import Document, IngestionJob, User
from ..schemas import IngestionJobOut
from ..security import get_current_user
from ..services.worker import process_ingestion_job
from .documents import get_worker_session_factory

router = APIRouter(prefix="/api/v1/jobs", tags=["Jobs"])


@router.get("/{job_id}", response_model=IngestionJobOut)
async def get_job(
    job_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    res = await db.execute(select(IngestionJob).where(IngestionJob.id == job_id))
    job = res.scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if job.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return job


@router.post("/{job_id}/retry", response_model=IngestionJobOut, status_code=status.HTTP_202_ACCEPTED)
async def retry_job(
    job_id: int,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    session_factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_worker_session_factory)],
):
    res = await db.execute(select(IngestionJob).where(IngestionJob.id == job_id))
    job = res.scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if job.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if job.attempts >= job.max_attempts:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Maximum retry attempts exceeded")

    doc_res = await db.execute(select(Document).where(Document.id == job.document_id))
    document = doc_res.scalar_one_or_none()
    if document:
        document.status = "QUEUED"

    job.status = "QUEUED"
    job.error_message = None
    await db.commit()
    await db.refresh(job)

    background_tasks.add_task(process_ingestion_job, job.id, session_factory)
    return job
