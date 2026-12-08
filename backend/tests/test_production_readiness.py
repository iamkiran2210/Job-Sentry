"""Production readiness, security, email encryption, and end-to-end lifecycle tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.company import Company
from app.models.user import User
from app.modules.candidate_intelligence.notifications import (
    _LEGACY_SMTP_FALLBACK_KEY,
    _fernet_for_secret,
    build_candidate_email,
    decrypt_smtp_password,
    encrypt_smtp_password,
    infer_smtp_defaults,
    send_candidate_notification,
)


def test_settings_load_without_google_oauth_credentials(monkeypatch):
    """Settings must initialize cleanly when Google OAuth env vars are unset (CI/Alembic/self-hosted)."""
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    cfg = Settings(_env_file=None, ENVIRONMENT="development")
    assert cfg.GOOGLE_CLIENT_ID == ""
    assert cfg.GOOGLE_CLIENT_SECRET == ""


def test_production_app_docs_consistent_with_docs_enabled():
    """Verify docs_url, redoc_url, and openapi_url all follow settings.DOCS_ENABLED consistently."""
    from app.core.config import settings
    from app.main import app

    if settings.DOCS_ENABLED:
        assert app.docs_url == "/docs"
        assert app.redoc_url == "/redoc"
        assert app.openapi_url == "/openapi.json"
    else:
        assert app.docs_url is None
        assert app.redoc_url is None
        assert app.openapi_url is None


def test_smtp_password_encryption_uses_jwt_secret_and_supports_legacy_fallback(monkeypatch):
    """SMTP credentials must encrypt using JWT_SECRET and still decrypt legacy fallback ciphertexts."""
    monkeypatch.setenv("JWT_SECRET", "prod-super-secret-jwt-key-at-least-32-bytes-long")
    monkeypatch.delenv("SMTP_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    plaintext = "app-specific-smtp-password-1234"
    ciphertext = encrypt_smtp_password(plaintext)
    assert ciphertext != plaintext
    assert plaintext not in ciphertext
    assert decrypt_smtp_password(ciphertext) == plaintext

    # Must NOT be decryptable by the legacy fallback key alone
    legacy_fernet = _fernet_for_secret(_LEGACY_SMTP_FALLBACK_KEY)
    with pytest.raises(Exception):
        legacy_fernet.decrypt(ciphertext.encode("ascii"))

    # Legacy ciphertexts encrypted before JWT_SECRET binding must still decrypt cleanly
    legacy_ciphertext = legacy_fernet.encrypt(b"legacy-saved-pass").decode("ascii")
    assert decrypt_smtp_password(legacy_ciphertext) == "legacy-saved-pass"


@pytest.mark.parametrize(
    ("email", "expected_host", "expected_port"),
    [
        ("hr@gmail.com", "smtp.gmail.com", 587),
        ("hiring@outlook.com", "smtp-mail.outlook.com", 587),
        ("talent@zoho.com", "smtp.zoho.com", 587),
        ("team@proton.me", "smtp.protonmail.ch", 587),
        ("team@protonmail.com", "smtp.protonmail.ch", 587),
        ("team@pm.me", "smtp.protonmail.ch", 587),
    ],
)
def test_smtp_provider_defaults_cover_major_providers_and_proton(
    email: str, expected_host: str, expected_port: int
):
    host, port, use_tls = infer_smtp_defaults(email)
    assert host == expected_host
    assert port == expected_port
    assert use_tls is True


@pytest.mark.parametrize("outcome", ["shortlisted", "rejected"])
def test_candidate_notification_templates_are_professional_and_score_free(outcome: str):
    """Shortlist and rejection emails must be structured and never expose numeric scores."""
    subject, text_body, html_body = build_candidate_email(
        candidate_name="Priya Nair",
        job_title="Senior Backend Engineer",
        company_name="Acme Robotics",
        outcome=outcome,
        score=87.5,
        include_score=False,
    )
    assert "Senior Backend Engineer" in subject
    assert "Priya Nair" in text_body
    assert "Acme Robotics" in text_body
    assert "87.5" not in text_body
    assert "87.5" not in html_body
    assert "88%" not in text_body
    assert "score" not in subject.lower()


@pytest.mark.asyncio
async def test_company_email_settings_lifecycle_and_rbac(
    client: AsyncClient,
    company_with_admin: tuple[Company, User],
    admin_headers: dict,
    db_session: AsyncSession,
):
    """Admin can configure Proton/SMTP email settings, secrets are never leaked, and test send works."""
    update_payload = {
        "notification_email": "careers@proton.me",
        "notification_sender_name": "Acme Hiring Team",
        "notification_provider": "smtp",
        "smtp_password": "proton-smtp-token-secret",
    }
    res = await client.put(
        "/api/v1/companies/me/email-settings",
        json=update_payload,
        headers=admin_headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    data = body["data"]
    assert data["notification_email"] == "careers@proton.me"
    assert data["notification_sender_name"] == "Acme Hiring Team"
    assert data["smtp_host"] == "smtp.protonmail.ch"
    assert data["smtp_port"] == 587
    assert data["smtp_password_configured"] is True
    # Ensure secret material never leaks in API response
    raw_text = res.text
    assert "proton-smtp-token-secret" not in raw_text
    assert "smtp_password_encrypted" not in data

    # Email status endpoint reflects readiness without exposing secrets
    with patch(
        "app.modules.candidate_intelligence.notifications.fetch_sendpulse_verified_senders",
        new=AsyncMock(return_value=[]),
    ):
        status_res = await client.get("/api/v1/companies/me/email-settings/status", headers=admin_headers)
    assert status_res.status_code == 200
    status_data = status_res.json()["data"]
    assert status_data["selected_email"] == "careers@proton.me"
    assert status_data["company_smtp_ready"] is True

    # Test email endpoint routes through company SMTP cleanly
    with patch(
        "app.modules.candidate_intelligence.notifications.send_email_smtp",
        new=AsyncMock(return_value={"status": "sent", "provider": "smtp", "message_id": "<test@proton.me>"}),
    ) as mock_smtp:
        test_res = await client.post(
            "/api/v1/companies/me/email-settings/test",
            json={"test_recipient": "candidate@example.com", "outcome": "shortlisted"},
            headers=admin_headers,
        )
    assert test_res.status_code == 200
    test_data = test_res.json()["data"]
    assert test_data["delivered"] is True
    assert test_data["channel"] == "company_smtp"
    assert test_data["sender"] == "careers@proton.me"
    mock_smtp.assert_awaited_once()
    call_kwargs = mock_smtp.await_args.kwargs
    assert call_kwargs["to_email"] == "candidate@example.com"
    assert call_kwargs["mail_cfg"].from_email == "careers@proton.me"
    assert call_kwargs["mail_cfg"].smtp_host == "smtp.protonmail.ch"


@pytest.mark.asyncio
async def test_full_recruiter_workflow_and_cross_tenant_isolation(client: AsyncClient):
    """End-to-end API flow: register -> login -> refresh -> company -> job -> requirements -> publish -> tenant isolation."""
    # 1. Register Company A admin & log in
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Demo Admin A",
            "email": "admin.a@democorp.example",
            "password": "StrongPassword123!",
        },
    )
    assert reg_a.status_code == 201

    login_a = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin.a@democorp.example", "password": "StrongPassword123!"},
    )
    assert login_a.status_code == 200
    tokens_a = login_a.json()["data"]
    assert tokens_a["access_token"]
    assert tokens_a["refresh_token"]

    # 2. Refresh token flow works
    refresh_a = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens_a["refresh_token"]},
    )
    assert refresh_a.status_code == 200
    headers_a = {"Authorization": f"Bearer {refresh_a.json()['data']['access_token']}"}

    # 3. Create Company A
    comp_a = await client.post(
        "/api/v1/companies",
        json={"name": "Demo Corp A", "industry": "AI & SaaS", "location": "Bengaluru"},
        headers=headers_a,
    )
    assert comp_a.status_code == 201

    # Re-login to get token with company_id & admin role claim
    login_a2 = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin.a@democorp.example", "password": "StrongPassword123!"},
    )
    headers_a = {"Authorization": f"Bearer {login_a2.json()['data']['access_token']}"}

    # 4. Create job, add mandatory requirement, and publish
    job_res = await client.post(
        "/api/v1/jobs",
        json={
            "title": "Staff Python Engineer",
            "description": "Build resilient distributed AI recruitment services in FastAPI and PostgreSQL.",
            "department": "Engineering",
            "location": "Remote",
            "employment_type": "full_time",
            "work_mode": "remote",
            "openings": 2,
        },
        headers=headers_a,
    )
    assert job_res.status_code == 201
    job_id = job_res.json()["data"]["id"]

    req_res = await client.post(
        f"/api/v1/jobs/{job_id}/requirements",
        json={
            "category": "skills",
            "name": "Python",
            "requirement_type": "mandatory",
            "importance": "high",
            "weight": 0,
            "is_mandatory": True,
        },
        headers=headers_a,
    )
    assert req_res.status_code == 201

    pub_res = await client.post(f"/api/v1/jobs/{job_id}/publish", headers=headers_a)
    assert pub_res.status_code == 200
    assert pub_res.json()["data"]["status"] == "active"

    # 5. Register Company B admin and verify strict cross-tenant isolation
    await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Demo Admin B",
            "email": "admin.b@othercorp.example",
            "password": "StrongPassword123!",
        },
    )
    login_b = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin.b@othercorp.example", "password": "StrongPassword123!"},
    )
    headers_b = {"Authorization": f"Bearer {login_b.json()['data']['access_token']}"}
    await client.post("/api/v1/companies", json={"name": "Other Corp B"}, headers=headers_b)
    login_b2 = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin.b@othercorp.example", "password": "StrongPassword123!"},
    )
    headers_b = {"Authorization": f"Bearer {login_b2.json()['data']['access_token']}"}

    # Tenant B cannot read, modify, or notify Tenant A's job
    assert (await client.get(f"/api/v1/jobs/{job_id}", headers=headers_b)).status_code in {403, 404}
    assert (await client.post(f"/api/v1/jobs/{job_id}/notify", json={}, headers=headers_b)).status_code in {403, 404}

    # Unauthenticated access to private endpoints is always blocked
    assert (await client.get(f"/api/v1/jobs/{job_id}")).status_code == 401
    assert (await client.get("/api/v1/companies/me")).status_code == 401

    # Invalid UUID returns structured 422 JSON envelope (never 500)
    bad_id = await client.get("/api/v1/jobs/not-a-valid-uuid", headers=headers_a)
    assert bad_id.status_code == 422
    assert bad_id.json()["success"] is False

    # Missing job returns structured 404 JSON envelope (never 500)
    missing = await client.get(f"/api/v1/jobs/{uuid4()}", headers=headers_a)
    assert missing.status_code == 404
    assert missing.json()["success"] is False


@pytest.mark.asyncio
async def test_notification_fallback_to_audit_outbox_when_no_provider_configured():
    """When neither company SMTP nor SendPulse is configured, notifications safely write to audit_outbox."""
    with patch(
        "app.modules.candidate_intelligence.notifications.load_sendpulse_config",
        return_value=None,
    ):
        result = await send_candidate_notification(
            recipient_email="applicant@example.com",
            candidate_name="Alex Rivera",
            job_title="Frontend Engineer",
            company_name="Acme Corp",
            outcome="rejected",
            include_score=False,
        )
    assert result["delivered"] is False
    assert result["channel"] == "audit_outbox"
    assert result["recipient"] == "applicant@example.com"
