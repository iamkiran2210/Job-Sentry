"""Tests for dummy Stripe subscriptions, mandatory user BYOK AI API keys, Google Sign-In config, and secret leak prevention."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_features.ai.settings import (
    AISettings,
    build_company_ai_settings,
    company_ai_context,
    get_effective_ai_settings,
)
from app.core.exceptions import AppException
from app.core.observability import redact
from app.core.security import create_access_token, hash_password, verify_google_id_token
from app.models.company import Company
from app.models.user import AuthProvider, User, UserRole
from app.modules.billing.schemas import CheckoutSessionRequest
from app.modules.billing.service import (
    BillingService,
    decrypt_byok_api_key,
    encrypt_byok_api_key,
)


@pytest.mark.asyncio
async def test_billing_plans_and_cost_calculations(
    client: AsyncClient,
    company_with_admin: tuple[Company, User],
    admin_headers: dict,
):
    res = await client.get("/api/v1/billing/plans", headers=admin_headers)
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["currency"] == "usd"
    assert data["dummy_payment_mode"] is True
    assert data["estimated_total_cogs_per_candidate_usd"] == pytest.approx(0.075, abs=0.005)
    assert len(data["cost_breakdown"]) >= 4
    plans = {p["id"]: p for p in data["plans"]}
    assert set(plans.keys()) == {"starter", "growth", "scale"}
    assert plans["starter"]["price_monthly_usd"] == 29
    assert plans["growth"]["price_monthly_usd"] == 79
    assert plans["scale"]["price_monthly_usd"] == 199
    assert plans["growth"]["recommended"] is True


@pytest.mark.asyncio
async def test_never_uses_developer_api_keys_and_requires_user_api_key(
    company_with_admin: tuple[Company, User],
    monkeypatch,
):
    """Live AI execution must refuse to use host/developer API keys when company has no own key."""
    company, _ = company_with_admin
    host_settings = AISettings(
        _env_file=None,
        model="openai:gpt-5.4",
        openai_api_key="sk-host-developer-key-must-never-be-used",
        google_api_key="AIzaHostKeyMustNeverBeUsed",
    )
    monkeypatch.setattr("app.ai_features.ai.settings.get_ai_settings", lambda: host_settings)

    # Without user's own key -> 402 asking for user's API key
    with pytest.raises(AppException) as exc_info:
        build_company_ai_settings(company)
    assert exc_info.value.status_code == 402
    assert "api key" in exc_info.value.message.lower()

    # With user's own Google key -> host OpenAI key is stripped to None, only user's Google key is set
    company.byok_provider = "google"
    company.byok_api_key_encrypted = encrypt_byok_api_key("AIzaUserOwnKey1234567890")
    scoped = build_company_ai_settings(company)
    assert scoped is not None
    assert scoped.openai_api_key is None
    assert scoped.anthropic_api_key is None
    assert scoped.google_api_key is not None
    assert scoped.google_api_key.get_secret_value() == "AIzaUserOwnKey1234567890"


@pytest.mark.asyncio
async def test_byok_mode_encrypts_key_masks_response_and_overrides_ai_context(
    client: AsyncClient,
    company_with_admin: tuple[Company, User],
    admin_headers: dict,
    db_session: AsyncSession,
    monkeypatch,
):
    company, _ = company_with_admin
    raw_key = "sk-proj-test-company-secret-key-9876543210"

    res = await client.put(
        "/api/v1/billing/mode",
        json={
            "ai_access_mode": "byok",
            "byok_provider": "openai",
            "byok_model": "openai:gpt-5.4",
            "byok_api_key": raw_key,
        },
        headers=admin_headers,
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["ai_access_mode"] == "byok"
    assert data["byok_provider"] == "openai"
    assert data["byok_api_key_configured"] is True
    assert data["byok_api_key_masked"] == "sk-••••3210"
    assert data["ready_for_ai"] is True
    # Ensure secret material never leaks in response
    assert raw_key not in res.text
    assert "byok_api_key_encrypted" not in data

    # Verify DB stores encrypted value (never plaintext) and decrypts properly
    await db_session.refresh(company)
    assert company.byok_api_key_encrypted is not None
    assert company.byok_api_key_encrypted != raw_key
    assert raw_key not in company.byok_api_key_encrypted
    assert decrypt_byok_api_key(company.byok_api_key_encrypted) == raw_key

    # Verify runtime BYOK context overrides effective AI settings without mutating global settings
    live_base = AISettings(_env_file=None, model="openai:gpt-5.4")
    monkeypatch.setattr("app.ai_features.ai.settings.get_ai_settings", lambda: live_base)
    before = get_effective_ai_settings()
    with company_ai_context(company):
        scoped = get_effective_ai_settings()
        assert scoped.openai_api_key is not None
        assert scoped.openai_api_key.get_secret_value() == raw_key
    after = get_effective_ai_settings()
    assert after is before


@pytest.mark.asyncio
async def test_non_admin_cannot_modify_billing_or_byok_keys(
    client: AsyncClient,
    company_with_admin: tuple[Company, User],
    db_session: AsyncSession,
):
    company, _ = company_with_admin
    recruiter = User(
        name="Recruiter Member",
        email="recruiter.billing@acme.example.com",
        password_hash=hash_password("Pass123!"),
        role=UserRole.RECRUITER,
        company_id=company.id,
        auth_provider=AuthProvider.EMAIL,
        is_active=True,
        is_verified=True,
    )
    db_session.add(recruiter)
    await db_session.commit()
    await db_session.refresh(recruiter)
    token = create_access_token(str(recruiter.id), recruiter.role.value, str(company.id))
    headers = {"Authorization": f"Bearer {token}"}

    # Can read billing status
    status_res = await client.get("/api/v1/billing/status", headers=headers)
    assert status_res.status_code == 200

    # Cannot change mode or start checkout
    mode_res = await client.put(
        "/api/v1/billing/mode",
        json={"ai_access_mode": "byok", "byok_provider": "openai", "byok_api_key": "sk-proj-123456789012"},
        headers=headers,
    )
    assert mode_res.status_code == 403

    checkout_res = await client.post(
        "/api/v1/billing/checkout",
        json={"plan_id": "growth"},
        headers=headers,
    )
    assert checkout_res.status_code == 403


@pytest.mark.asyncio
async def test_dummy_stripe_checkout_makes_zero_external_transactions_and_can_cancel(
    client: AsyncClient,
    company_with_admin: tuple[Company, User],
    admin_headers: dict,
    db_session: AsyncSession,
    monkeypatch,
):
    company, admin = company_with_admin
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_mock_secret_abcdef")

    # Dummy checkout succeeds with zero Stripe secret key and zero outbound network calls
    checkout = await BillingService.create_checkout_session(
        db_session, admin, CheckoutSessionRequest(plan_id="growth")
    )
    assert checkout["simulated"] is True
    assert checkout["session_id"].startswith("cs_demo_")
    assert checkout["price_monthly_usd"] == 79
    assert checkout["billing_status"]["subscription_tier"] == "growth"
    assert checkout["billing_status"]["subscription_status"] == "active"
    assert checkout["billing_status"]["monthly_candidate_limit"] == 1000
    # Even with dummy subscription active, user's own API key is still required for AI
    assert checkout["billing_status"]["ready_for_ai"] is False

    # Cancel dummy subscription locally via endpoint
    cancel_res = await client.post("/api/v1/billing/cancel", headers=admin_headers)
    assert cancel_res.status_code == 200
    assert cancel_res.json()["data"]["subscription_status"] == "canceled"
    assert cancel_res.json()["data"]["monthly_candidate_limit"] == 25

    # Forged webhook signature must still be rejected
    bad_wh = await client.post(
        "/api/v1/billing/webhook",
        content=b'{"type":"customer.subscription.deleted"}',
        headers={"Stripe-Signature": "t=12345,v1=invalid"},
    )
    assert bad_wh.status_code == 400

    # Valid HMAC-SHA256 signed webhook still works
    event_body = json.dumps(
        {
            "type": "customer.subscription.deleted",
            "data": {"object": {"metadata": {"company_id": str(company.id)}}},
        }
    ).encode("utf-8")
    ts = int(time.time())
    sig = hmac.new(b"whsec_mock_secret_abcdef", f"{ts}.".encode() + event_body, hashlib.sha256).hexdigest()
    good_wh = await client.post(
        "/api/v1/billing/webhook",
        content=event_body,
        headers={"Stripe-Signature": f"t={ts},v1={sig}"},
    )
    assert good_wh.status_code == 200
    assert good_wh.json()["data"]["matched_company"] is True


@pytest.mark.asyncio
async def test_google_auth_runtime_config_and_production_guard(client: AsyncClient, monkeypatch):
    from app.core.config import settings
    from app.core.exceptions import UnauthorizedException

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "123456-valid.apps.googleusercontent.com")
    res = await client.get("/api/v1/auth/google/config")
    assert res.status_code == 200
    assert res.json()["data"] == {
        "enabled": True,
        "client_id": "123456-valid.apps.googleusercontent.com",
    }

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "your-google-client-id.apps.googleusercontent.com")
    res2 = await client.get("/api/v1/auth/google/config")
    assert res2.status_code == 200
    assert res2.json()["data"]["enabled"] is False
    assert res2.json()["data"]["client_id"] is None

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(UnauthorizedException, match="not configured"):
        verify_google_id_token("fake-google-jwt")


def test_observability_redacts_stripe_byok_and_database_secrets():
    sample = {
        "stripe_secret_key": "sk_live_secret",
        "byok_api_key": "sk-proj-secret",
        "database_url": "postgresql+asyncpg://user:pass@db:5432/prod",
        "redis_url": "redis://:pass@redis:6379/0",
        "safe_field": "ok",
    }
    redacted = redact(sample)
    assert redacted["stripe_secret_key"] == "[REDACTED]"
    assert redacted["byok_api_key"] == "[REDACTED]"
    assert redacted["database_url"] == "[REDACTED]"
    assert redacted["redis_url"] == "[REDACTED]"
    assert redacted["safe_field"] == "ok"


def test_byok_fernet_roundtrip():
    token = encrypt_byok_api_key("AIzaSyTestKey123456")
    assert "AIzaSy" not in token
    assert decrypt_byok_api_key(token) == "AIzaSyTestKey123456"
