import hashlib
import hmac
import httpx
import pytest

from app.security import hash_password, verify_password
from app.services.chunker import split_into_chunks
from app.services.webhooks import dispatch_webhooks_for_event
from app.models import Document


def test_scrypt_hashing_and_chunking():
    hashed = hash_password("SuperSecret123!")
    assert hashed.startswith("scrypt$")
    assert verify_password("SuperSecret123!", hashed) is True
    assert verify_password("WrongPassword", hashed) is False

    text = " ".join(f"word{i}" for i in range(120))
    chunks = split_into_chunks(text, chunk_size=120, chunk_overlap=20)
    assert len(chunks) > 3
    assert chunks[0].chunk_index == 0
    assert chunks[-1].char_end == len(text)


@pytest.mark.asyncio
async def test_auth_and_tenant_isolation(client):
    reg1 = await client.post(
        "/api/v1/auth/register",
        json={"email": "Alice@Example.com", "password": "Password123!", "full_name": "Alice"},
    )
    assert reg1.status_code == 201
    token1 = reg1.json()["access_token"]
    assert reg1.json()["user"]["email"] == "alice@example.com"

    dup = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice@example.com", "password": "Password123!"},
    )
    assert dup.status_code == 409

    login = await client.post(
        "/api/v1/auth/login",
        data={"username": "alice@example.com", "password": "Password123!"},
    )
    assert login.status_code == 200

    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token1}"})
    assert me.status_code == 200
    assert me.json()["email"] == "alice@example.com"

    # Alice ingests a document
    ingest = await client.post(
        "/api/v1/documents/",
        headers={
            "Authorization": f"Bearer {token1}",
            "Idempotency-Key": "req-abc-001",
        },
        json={
            "title": "FDE Onboarding Runbook",
            "source_type": "markdown",
            "content": " ".join(f"paragraph{i} ingestion pipeline step" for i in range(40)),
            "chunk_size": 150,
            "chunk_overlap": 30,
        },
    )
    assert ingest.status_code == 202
    data1 = ingest.json()
    assert data1["idempotent_replay"] is False
    doc_id = data1["document"]["id"]
    job_id = data1["job"]["id"]

    # Idempotent replay returns same document + job
    replay = await client.post(
        "/api/v1/documents/",
        headers={
            "Authorization": f"Bearer {token1}",
            "Idempotency-Key": "req-abc-001",
        },
        json={
            "title": "FDE Onboarding Runbook",
            "source_type": "markdown",
            "content": "Different body ignored on same key",
            "chunk_size": 150,
            "chunk_overlap": 30,
        },
    )
    assert replay.status_code == 202
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["document"]["id"] == doc_id

    # Background task completed chunking
    detail = await client.get(f"/api/v1/documents/{doc_id}", headers={"Authorization": f"Bearer {token1}"})
    assert detail.status_code == 200
    detail_json = detail.json()
    assert detail_json["status"] == "COMPLETED"
    assert detail_json["chunk_count"] >= 3
    assert len(detail_json["chunks"]) == detail_json["chunk_count"]

    # Second user cannot access or delete Alice's document or job (IDOR check)
    reg2 = await client.post(
        "/api/v1/auth/register",
        json={"email": "bob@example.com", "password": "Password123!"},
    )
    token2 = reg2.json()["access_token"]

    bob_get = await client.get(f"/api/v1/documents/{doc_id}", headers={"Authorization": f"Bearer {token2}"})
    assert bob_get.status_code == 403

    bob_del = await client.delete(f"/api/v1/documents/{doc_id}", headers={"Authorization": f"Bearer {token2}"})
    assert bob_del.status_code == 403

    bob_job = await client.get(f"/api/v1/jobs/{job_id}", headers={"Authorization": f"Bearer {token2}"})
    assert bob_job.status_code == 403

    # Metrics reflect Alice's completed document and chunks
    metrics = await client.get("/api/v1/metrics", headers={"Authorization": f"Bearer {token1}"})
    assert metrics.status_code == 200
    assert metrics.json()["completed_documents"] == 1
    assert metrics.json()["total_chunks"] == detail_json["chunk_count"]


@pytest.mark.asyncio
async def test_signed_webhook_dispatch_and_audit_log(client, test_session_factory):
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "webhook-user@example.com", "password": "Password123!"},
    )
    token = reg.json()["access_token"]
    user_id = reg.json()["user"]["id"]

    sub_res = await client.post(
        "/api/v1/webhooks/",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "target_url": "https://hooks.example.test/docpulse",
            "signing_secret": "whsec_super_secret_key_123",
            "events": ["document.completed"],
        },
    )
    assert sub_res.status_code == 201
    webhook_id = sub_res.json()["id"]

    captured = {}

    def mock_handler(request: httpx.Request) -> httpx.Response:
        captured["sig"] = request.headers.get("X-DocPulse-Signature")
        captured["event"] = request.headers.get("X-DocPulse-Event")
        captured["body"] = request.content
        return httpx.Response(200, json={"received": True})

    async with test_session_factory() as db:
        doc = Document(
            owner_id=user_id,
            title="Webhook Test Doc",
            source_type="text",
            content="Hello world document content for webhook test.",
            content_sha256="abc123",
            chunk_size=200,
            chunk_overlap=20,
            status="COMPLETED",
            chunk_count=1,
        )
        db.add(doc)
        await db.commit()
        await db.refresh(doc)

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as mock_http:
            deliveries = await dispatch_webhooks_for_event(
                db=db,
                owner_id=user_id,
                document=doc,
                event_type="document.completed",
                http_client=mock_http,
            )
            await db.commit()
            assert len(deliveries) == 1
            assert deliveries[0].success is True
            assert deliveries[0].http_status == 200

    # Verify HMAC-SHA256 signature matches payload
    ts_part, sig_part = captured["sig"].split(",")
    timestamp = ts_part.split("=")[1]
    received_sig = sig_part.split("=")[1]
    expected_sig = hmac.new(
        b"whsec_super_secret_key_123",
        f"{timestamp}.".encode("utf-8") + captured["body"],
        hashlib.sha256,
    ).hexdigest()
    assert hmac.compare_digest(received_sig, expected_sig)

    # Delivery audit log is visible via API
    deliv_res = await client.get(
        f"/api/v1/webhooks/{webhook_id}/deliveries",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert deliv_res.status_code == 200
    assert len(deliv_res.json()) == 1
    assert deliv_res.json()[0]["success"] is True
