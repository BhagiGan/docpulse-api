from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import User, WebhookDelivery, WebhookSubscription
from ..schemas import WebhookCreate, WebhookDeliveryOut, WebhookOut
from ..security import get_current_user

router = APIRouter(prefix="/api/v1/webhooks", tags=["Webhooks"])


@router.post("/", response_model=WebhookOut, status_code=status.HTTP_201_CREATED)
async def create_webhook(
    payload: WebhookCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    sub = WebhookSubscription(
        owner_id=current_user.id,
        target_url=payload.target_url,
        signing_secret=payload.signing_secret,
        events=",".join(payload.events),
        active=True,
    )
    db.add(sub)
    await db.commit()
    await db.refresh(sub)
    return WebhookOut.model_validate(sub)


@router.get("/", response_model=list[WebhookOut])
async def list_webhooks(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    res = await db.execute(
        select(WebhookSubscription)
        .where(WebhookSubscription.owner_id == current_user.id)
        .order_by(WebhookSubscription.created_at.desc())
    )
    return [WebhookOut.model_validate(s) for s in res.scalars().all()]


@router.get("/{webhook_id}/deliveries", response_model=list[WebhookDeliveryOut])
async def list_deliveries(
    webhook_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    sub_res = await db.execute(select(WebhookSubscription).where(WebhookSubscription.id == webhook_id))
    sub = sub_res.scalar_one_or_none()
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook subscription not found")
    if sub.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    deliv_res = await db.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.subscription_id == webhook_id)
        .order_by(WebhookDelivery.delivered_at.desc(), WebhookDelivery.id.desc())
    )
    return [WebhookDeliveryOut.model_validate(d) for d in deliv_res.scalars().all()]


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(
    webhook_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    sub_res = await db.execute(select(WebhookSubscription).where(WebhookSubscription.id == webhook_id))
    sub = sub_res.scalar_one_or_none()
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook subscription not found")
    if sub.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    await db.delete(sub)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
