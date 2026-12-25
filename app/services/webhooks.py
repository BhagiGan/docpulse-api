import json
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..models import Document, WebhookDelivery, WebhookSubscription
from ..security import sign_webhook_payload


async def dispatch_webhooks_for_event(
    db: AsyncSession,
    owner_id: int,
    document: Document,
    event_type: str,
    http_client: httpx.AsyncClient | None = None,
) -> list[WebhookDelivery]:
    result = await db.execute(
        select(WebhookSubscription).where(
            WebhookSubscription.owner_id == owner_id,
            WebhookSubscription.active.is_(True),
        )
    )
    subscriptions = list(result.scalars().all())
    matching = [
        sub
        for sub in subscriptions
        if event_type in {item.strip() for item in sub.events.split(",") if item.strip()}
    ]
    if not matching:
        return []

    payload = {
        "event_type": event_type,
        "document_id": document.id,
        "title": document.title,
        "status": document.status,
        "chunk_count": document.chunk_count,
        "content_sha256": document.content_sha256,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    settings = get_settings()
    deliveries: list[WebhookDelivery] = []

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=settings.webhook_timeout_seconds)

    try:
        for sub in matching:
            ts = int(time.time())
            sig_header = sign_webhook_payload(sub.signing_secret, ts, payload_bytes)
            http_status: int | None = None
            success = False
            error_msg: str | None = None

            try:
                response = await client.post(
                    sub.target_url,
                    content=payload_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "X-DocPulse-Event": event_type,
                        "X-DocPulse-Signature": sig_header,
                    },
                )
                http_status = response.status_code
                success = 200 <= response.status_code < 300
                if not success:
                    error_msg = f"Target returned HTTP {response.status_code}"
            except Exception as exc:
                error_msg = str(exc)[:1000]

            delivery = WebhookDelivery(
                subscription_id=sub.id,
                document_id=document.id,
                event_type=event_type,
                http_status=http_status,
                success=success,
                signature_header=sig_header,
                error_message=error_msg,
            )
            db.add(delivery)
            deliveries.append(delivery)
    finally:
        if owns_client:
            await client.aclose()

    return deliveries
