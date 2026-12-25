from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import (
    Document,
    DocumentChunk,
    User,
    WebhookDelivery,
    WebhookSubscription,
)
from ..schemas import MetricsOut
from ..security import get_current_user

router = APIRouter(prefix="/api/v1", tags=["System"])


@router.get("/health")
async def health(db: Annotated[AsyncSession, Depends(get_db)]):
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "up"}


@router.get("/metrics", response_model=MetricsOut)
async def metrics(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    total_docs = (
        await db.execute(select(func.count(Document.id)).where(Document.owner_id == current_user.id))
    ).scalar_one()
    completed_docs = (
        await db.execute(
            select(func.count(Document.id)).where(
                Document.owner_id == current_user.id,
                Document.status == "COMPLETED",
            )
        )
    ).scalar_one()
    failed_docs = (
        await db.execute(
            select(func.count(Document.id)).where(
                Document.owner_id == current_user.id,
                Document.status == "FAILED",
            )
        )
    ).scalar_one()
    total_chunks = (
        await db.execute(
            select(func.count(DocumentChunk.id))
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(Document.owner_id == current_user.id)
        )
    ).scalar_one()
    total_deliveries = (
        await db.execute(
            select(func.count(WebhookDelivery.id))
            .join(WebhookSubscription, WebhookDelivery.subscription_id == WebhookSubscription.id)
            .where(WebhookSubscription.owner_id == current_user.id)
        )
    ).scalar_one()
    successful_deliveries = (
        await db.execute(
            select(func.count(WebhookDelivery.id))
            .join(WebhookSubscription, WebhookDelivery.subscription_id == WebhookSubscription.id)
            .where(
                WebhookSubscription.owner_id == current_user.id,
                WebhookDelivery.success.is_(True),
            )
        )
    ).scalar_one()

    return MetricsOut(
        total_documents=int(total_docs or 0),
        completed_documents=int(completed_docs or 0),
        failed_documents=int(failed_docs or 0),
        total_chunks=int(total_chunks or 0),
        total_webhook_deliveries=int(total_deliveries or 0),
        successful_webhook_deliveries=int(successful_deliveries or 0),
    )
