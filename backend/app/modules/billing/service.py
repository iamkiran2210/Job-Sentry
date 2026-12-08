"""Stripe monthly subscription & BYOK (Bring Your Own API Key) service."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any
from urllib.parse import urlparse
import uuid

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_features.models.application import Application
from app.core.config import settings
from app.core.exceptions import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
)
from app.models.company import Company
from app.models.job import Job
from app.models.user import User, UserRole
from app.modules.billing.schemas import (
    BillingModeUpdateRequest,
    BillingPlansResponse,
    BillingStatusResponse,
    CheckoutSessionRequest,
    CostBreakdownItem,
    SubscriptionPlanInfo,
)

logger = logging.getLogger("job_sentry.billing")

STRIPE_API_BASE = "https://api.stripe.com/v1"

# Grounded per-candidate cost breakdown for Job Sentry's 3-tier AI + 12-check verification pipeline
COST_BREAKDOWN: tuple[CostBreakdownItem, ...] = (
    CostBreakdownItem(
        label="Grounded Resume Extraction (Primary Tier)",
        usd_per_candidate=0.018,
        detail="High-recall verbatim structured parsing (PDF/DOCX/OCR) via gpt-5.4 / equivalent",
    ),
    CostBreakdownItem(
        label="4-Agent Decision Panel & External AI Audits (Fast Tier)",
        usd_per_candidate=0.014,
        detail="4-agent decision panel, score explanation, GitHub/Portfolio/LinkedIn AI verdicts",
    ),
    CostBreakdownItem(
        label="Requirement Relevance & Project Link Checks (Nano Tier)",
        usd_per_candidate=0.004,
        detail="Per-requirement claim matching and live link consistency classification",
    ),
    CostBreakdownItem(
        label="External Verification I/O (Bright Data LinkedIn, DNS/MX, HTML)",
        usd_per_candidate=0.025,
        detail="Live LinkedIn profile lookup, GitHub API, and SSRF-safe web checks",
    ),
    CostBreakdownItem(
        label="Managed Infrastructure, Redis Cache & Notifications",
        usd_per_candidate=0.014,
        detail="PostgreSQL pgvector storage, Celery OCR workers, L2 cache, email delivery",
    ),
)

ESTIMATED_DIRECT_API_COST_PER_CANDIDATE = 0.036  # Direct LLM API cost when user brings own key
ESTIMATED_TOTAL_COGS_PER_CANDIDATE = 0.075  # Blended managed COGS per candidate analysis


@dataclass(frozen=True)
class PlanDefinition:
    id: str
    name: str
    tagline: str
    price_monthly_usd: int
    monthly_candidate_limit: int
    max_active_jobs: int | None
    max_team_members: int | None
    recommended: bool
    features: tuple[str, ...]

    @property
    def price_cents(self) -> int:
        return self.price_monthly_usd * 100

    @property
    def effective_cost_per_candidate_usd(self) -> float:
        return round(self.price_monthly_usd / max(1, self.monthly_candidate_limit), 3)


PLAN_CATALOG: dict[str, PlanDefinition] = {
    "starter": PlanDefinition(
        id="starter",
        name="Starter",
        tagline="For lean teams running focused hiring pipelines",
        price_monthly_usd=29,
        monthly_candidate_limit=250,
        max_active_jobs=5,
        max_team_members=3,
        recommended=False,
        features=(
            "Up to 250 AI candidate analyses / month",
            "Up to 5 active jobs & 3 team seats",
            "All 12 automated verification & fraud checks",
            "4-Agent Decision Panel & explainable evidence",
            "Company-branded email notifications (SMTP / SendPulse)",
        ),
    ),
    "growth": PlanDefinition(
        id="growth",
        name="Growth",
        tagline="Best value for active recruiting teams",
        price_monthly_usd=79,
        monthly_candidate_limit=1000,
        max_active_jobs=25,
        max_team_members=10,
        recommended=True,
        features=(
            "Up to 1,000 AI candidate analyses / month",
            "Up to 25 active jobs & 10 team seats",
            "Priority LinkedIn, GitHub & portfolio verification",
            "Shared Redis L2 AI cache for instant re-ranking",
            "Bulk score-free candidate status notifications & analytics",
        ),
    ),
    "scale": PlanDefinition(
        id="scale",
        name="Scale",
        tagline="High-volume recruiting with full auditability",
        price_monthly_usd=199,
        monthly_candidate_limit=3500,
        max_active_jobs=None,
        max_team_members=None,
        recommended=False,
        features=(
            "Up to 3,500 AI candidate analyses / month",
            "Unlimited active jobs & team seats",
            "Full immutable ranking & decision audit exports",
            "Dedicated throughput for large batch resume uploads",
            "Priority support & custom SMTP domain assistance",
        ),
    ),
}

DEFAULT_PROVIDER_MODELS: dict[str, str] = {
    "openai": "openai:gpt-5.4",
    "google": "google:gemini-2.5-flash",
    "anthropic": "anthropic:claude-sonnet-4-5",
}


def _byok_fernet() -> Fernet:
    raw_secret = (
        os.getenv("SMTP_ENCRYPTION_KEY")
        or (settings.SMTP_ENCRYPTION_KEY.get_secret_value() if settings.SMTP_ENCRYPTION_KEY else "")
        or os.getenv("JWT_SECRET")
        or settings.JWT_SECRET
        or ""
    ).strip()
    if not raw_secret:
        raw_secret = "job-sentry-byok-fallback-key"
    digest = hashlib.sha256(f"job-sentry-byok:{raw_secret}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_byok_api_key(plaintext: str) -> str:
    return _byok_fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_byok_api_key(ciphertext: str | None) -> str | None:
    if not ciphertext:
        return None
    try:
        return _byok_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        logger.warning("Failed to decrypt stored company BYOK API key")
        return None


def mask_api_key_last4(last4: str | None, provider: str | None) -> str | None:
    if not last4:
        return None
    prefix = "sk-" if provider in {"openai", "anthropic"} else "AIza" if provider == "google" else ""
    return f"{prefix}••••{last4}"


def _stripe_secret_key() -> str | None:
    env_val = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if env_val and not env_val.startswith("sk_test_your_") and not env_val.startswith("your-"):
        return env_val
    if settings.STRIPE_SECRET_KEY is not None:
        val = settings.STRIPE_SECRET_KEY.get_secret_value().strip()
        if val and not val.startswith("sk_test_your_") and not val.startswith("your-"):
            return val
    return None


def _stripe_publishable_key() -> str | None:
    val = (os.getenv("STRIPE_PUBLISHABLE_KEY") or settings.STRIPE_PUBLISHABLE_KEY or "").strip()
    if not val or val.startswith("pk_test_your_") or val.startswith("your-"):
        return None
    return val


def _stripe_webhook_secret() -> str | None:
    env_val = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
    if env_val and not env_val.startswith("whsec_your_") and not env_val.startswith("your-"):
        return env_val
    if settings.STRIPE_WEBHOOK_SECRET is not None:
        val = settings.STRIPE_WEBHOOK_SECRET.get_secret_value().strip()
        if val and not val.startswith("whsec_your_") and not val.startswith("your-"):
            return val
    return None


def _stripe_price_id(plan_id: str) -> str | None:
    mapping = {
        "starter": os.getenv("STRIPE_PRICE_STARTER_MONTHLY") or settings.STRIPE_PRICE_STARTER_MONTHLY,
        "growth": os.getenv("STRIPE_PRICE_GROWTH_MONTHLY") or settings.STRIPE_PRICE_GROWTH_MONTHLY,
        "scale": os.getenv("STRIPE_PRICE_SCALE_MONTHLY") or settings.STRIPE_PRICE_SCALE_MONTHLY,
    }
    raw = (mapping.get(plan_id) or "").strip()
    if not raw or raw.startswith("price_your_") or raw.startswith("your-"):
        return None
    return raw


def _safe_redirect_url(candidate: str | None, default_path: str) -> str:
    base = (os.getenv("FRONTEND_URL") or settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    if not candidate:
        return f"{base}{default_path}"
    parsed = urlparse(candidate)
    base_parsed = urlparse(base)
    allowed_hosts = {base_parsed.netloc, "localhost:3000", "localhost:5173", "127.0.0.1:3000"}
    for origin in settings.ALLOWED_CORS_ORIGINS if isinstance(settings.ALLOWED_CORS_ORIGINS, list) else []:
        allowed_hosts.add(urlparse(origin).netloc)
    if parsed.scheme in {"http", "https"} and parsed.netloc in allowed_hosts:
        return candidate
    return f"{base}{default_path}"


def verify_stripe_webhook_signature(payload: bytes, sig_header: str | None, secret: str, tolerance: int = 300) -> None:
    """Verify Stripe's HMAC-SHA256 `Stripe-Signature` header without external SDK dependency."""
    if not sig_header:
        raise BadRequestException("Missing Stripe-Signature header")
    parts: dict[str, list[str]] = {}
    for item in sig_header.split(","):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            parts.setdefault(k, []).append(v)
    timestamps = parts.get("t", [])
    signatures = parts.get("v1", [])
    if not timestamps or not signatures:
        raise BadRequestException("Malformed Stripe-Signature header")
    try:
        ts = int(timestamps[0])
    except ValueError as exc:
        raise BadRequestException("Invalid timestamp in Stripe-Signature header") from exc
    if abs(int(time.time()) - ts) > tolerance:
        raise BadRequestException("Stripe webhook signature timestamp outside tolerance window")
    signed_payload = f"{ts}.".encode("utf-8") + payload
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, sig) for sig in signatures):
        raise BadRequestException("Invalid Stripe webhook signature")


class BillingService:
    """Manages subscription plans, Stripe checkout/portal/webhooks, and BYOK AI credentials."""

    @staticmethod
    def _require_admin(user: User) -> None:
        if not user.company_id:
            raise NotFoundException("User does not belong to any company")
        if user.role != UserRole.ADMIN:
            raise ForbiddenException("Only company administrators can manage billing and AI keys")

    @staticmethod
    async def _get_company(db: AsyncSession, user: User) -> Company:
        if not user.company_id:
            raise NotFoundException("User does not belong to any company")
        company = (
            await db.execute(select(Company).where(Company.id == user.company_id))
        ).scalar_one_or_none()
        if not company:
            raise NotFoundException("Associated company could not be found")
        return company

    @staticmethod
    def get_plans() -> BillingPlansResponse:
        plans = [
            SubscriptionPlanInfo(
                id=p.id,  # type: ignore[arg-type]
                name=p.name,
                tagline=p.tagline,
                price_monthly_usd=p.price_monthly_usd,
                price_cents=p.price_cents,
                monthly_candidate_limit=p.monthly_candidate_limit,
                max_active_jobs=p.max_active_jobs,
                max_team_members=p.max_team_members,
                effective_cost_per_candidate_usd=p.effective_cost_per_candidate_usd,
                recommended=p.recommended,
                features=list(p.features),
            )
            for p in PLAN_CATALOG.values()
        ]
        return BillingPlansResponse(
            currency="usd",
            stripe_configured=True,
            dummy_payment_mode=True,
            stripe_publishable_key=_stripe_publishable_key(),
            estimated_direct_api_cost_per_candidate_usd=ESTIMATED_DIRECT_API_COST_PER_CANDIDATE,
            estimated_total_cogs_per_candidate_usd=ESTIMATED_TOTAL_COGS_PER_CANDIDATE,
            cost_breakdown=list(COST_BREAKDOWN),
            plans=plans,
        )

    @staticmethod
    async def count_monthly_usage(db: AsyncSession, company_id: uuid.UUID) -> int:
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        count = (
            await db.execute(
                select(func.count(Application.id))
                .join(Job, Job.id == Application.job_id)
                .where(Job.company_id == company_id, Application.created_at >= month_start)
            )
        ).scalar_one()
        return int(count or 0)

    @staticmethod
    async def get_status(db: AsyncSession, user: User) -> BillingStatusResponse:
        company = await BillingService._get_company(db, user)
        used = await BillingService.count_monthly_usage(db, company.id)
        mode = "byok" if company.ai_access_mode == "byok" else "subscription"
        has_own_key = bool(company.byok_api_key_encrypted and company.byok_provider)

        if has_own_key and company.byok_provider:
            if mode == "subscription" and company.subscription_status in {"active", "trialing"} and company.subscription_tier in PLAN_CATALOG:
                plan = PLAN_CATALOG[company.subscription_tier]
                summary = (
                    f"{plan.name} plan active (simulated · ${plan.price_monthly_usd}/mo) using your "
                    f"{company.byok_provider.title()} API key."
                )
            else:
                summary = f"Using your own {company.byok_provider.title()} API key (no platform charges)."
        else:
            summary = (
                "Add your own OpenAI, Google Gemini, or Anthropic API key to run AI extraction, "
                "verification, and ranking. Platform developer keys are never used."
            )

        return BillingStatusResponse(
            ai_access_mode=mode,  # type: ignore[arg-type]
            subscription_tier=company.subscription_tier or "free_trial",
            subscription_status=company.subscription_status or "inactive",
            monthly_candidate_limit=int(company.monthly_candidate_limit or 25),
            monthly_candidates_used=used,
            subscription_current_period_end=company.subscription_current_period_end,
            stripe_configured=True,
            dummy_payment_mode=True,
            has_stripe_customer=bool(company.stripe_customer_id),
            byok_provider=company.byok_provider,
            byok_model=company.byok_model,
            byok_api_key_configured=bool(company.byok_api_key_encrypted),
            byok_api_key_masked=mask_api_key_last4(company.byok_api_key_last4, company.byok_provider)
            if company.byok_api_key_encrypted
            else None,
            ready_for_ai=has_own_key,
            status_summary=summary,
        )

    @staticmethod
    async def update_mode(
        db: AsyncSession, user: User, request: BillingModeUpdateRequest
    ) -> BillingStatusResponse:
        BillingService._require_admin(user)
        company = await BillingService._get_company(db, user)

        company.ai_access_mode = request.ai_access_mode

        if request.clear_byok_api_key:
            company.byok_api_key_encrypted = None
            company.byok_api_key_last4 = None

        if request.byok_provider is not None:
            company.byok_provider = request.byok_provider
            if not request.byok_model and not company.byok_model:
                company.byok_model = DEFAULT_PROVIDER_MODELS.get(request.byok_provider)

        if request.byok_model is not None:
            company.byok_model = request.byok_model

        if request.byok_api_key is not None:
            raw_key = request.byok_api_key.strip()
            if len(raw_key) < 12:
                raise BadRequestException("API key looks too short. Please paste a valid provider API key.")
            company.byok_api_key_encrypted = encrypt_byok_api_key(raw_key)
            company.byok_api_key_last4 = raw_key[-4:]
            if not company.byok_provider:
                if raw_key.startswith("sk-ant-"):
                    company.byok_provider = "anthropic"
                elif raw_key.startswith("AIza"):
                    company.byok_provider = "google"
                else:
                    company.byok_provider = "openai"
            if not company.byok_model:
                company.byok_model = DEFAULT_PROVIDER_MODELS.get(company.byok_provider)

        if company.ai_access_mode == "byok" and not company.byok_api_key_encrypted:
            raise BadRequestException(
                "Please provide an OpenAI, Google Gemini, or Anthropic API key when selecting Bring Your Own Key."
            )

        await db.commit()
        await db.refresh(company)
        return await BillingService.get_status(db, user)

    @staticmethod
    async def create_checkout_session(
        db: AsyncSession,
        user: User,
        request: CheckoutSessionRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,  # noqa: ARG004 - kept for API compatibility
    ) -> dict[str, Any]:
        """Dummy/simulated Stripe checkout — activates the selected plan locally with ZERO real charges or external API calls."""
        BillingService._require_admin(user)
        company = await BillingService._get_company(db, user)
        plan = PLAN_CATALOG.get(request.plan_id)
        if not plan:
            raise BadRequestException("Unknown subscription plan")

        session_id = f"cs_demo_{uuid.uuid4().hex[:16]}"
        company.ai_access_mode = "subscription"
        company.subscription_tier = plan.id
        company.subscription_status = "active"
        company.monthly_candidate_limit = plan.monthly_candidate_limit
        if not company.stripe_customer_id:
            company.stripe_customer_id = f"cus_demo_{company.id.hex[:12]}"
        company.stripe_subscription_id = f"sub_demo_{uuid.uuid4().hex[:12]}"
        company.subscription_current_period_end = datetime.now(timezone.utc) + timedelta(days=30)

        await db.commit()
        await db.refresh(company)

        status_data = await BillingService.get_status(db, user)
        return {
            "checkout_url": f"/billing?checkout=success&session_id={session_id}&simulated=true",
            "session_id": session_id,
            "plan_id": plan.id,
            "price_monthly_usd": plan.price_monthly_usd,
            "simulated": True,
            "billing_status": status_data.model_dump(mode="json"),
        }

    @staticmethod
    async def confirm_checkout_session(
        db: AsyncSession,
        user: User,
        session_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,  # noqa: ARG004
    ) -> BillingStatusResponse:
        """Confirm a simulated checkout session without calling external Stripe APIs."""
        BillingService._require_admin(user)
        if not session_id or len(session_id.strip()) < 8:
            raise BadRequestException("Invalid checkout session ID")
        return await BillingService.get_status(db, user)

    @staticmethod
    async def cancel_subscription(
        db: AsyncSession,
        user: User,
    ) -> BillingStatusResponse:
        """Cancel the simulated monthly subscription locally with zero external transactions."""
        BillingService._require_admin(user)
        company = await BillingService._get_company(db, user)
        company.subscription_status = "canceled"
        company.subscription_tier = "free_trial"
        company.monthly_candidate_limit = 25
        company.subscription_current_period_end = None
        company.ai_access_mode = "byok"
        await db.commit()
        await db.refresh(company)
        return await BillingService.get_status(db, user)

    @staticmethod
    async def create_portal_session(
        db: AsyncSession,
        user: User,
        *,
        transport: httpx.AsyncBaseTransport | None = None,  # noqa: ARG004
    ) -> dict[str, str]:
        """Simulated billing portal redirect (no real Stripe transaction or external call)."""
        BillingService._require_admin(user)
        await BillingService._get_company(db, user)
        return {"portal_url": "/billing?portal=simulated"}

    @staticmethod
    async def handle_webhook(db: AsyncSession, payload: bytes, sig_header: str | None) -> dict[str, Any]:
        webhook_secret = _stripe_webhook_secret()
        if not webhook_secret:
            raise BadRequestException("STRIPE_WEBHOOK_SECRET is not configured")
        verify_stripe_webhook_signature(payload, sig_header, webhook_secret)

        try:
            event = json.loads(payload.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise BadRequestException("Invalid JSON webhook payload") from exc

        event_type = str(event.get("type") or "")
        obj = (event.get("data") or {}).get("object") or {}
        meta = obj.get("metadata") or {}

        company: Company | None = None
        raw_company_id = obj.get("client_reference_id") or meta.get("company_id")
        if raw_company_id:
            try:
                company = (
                    await db.execute(select(Company).where(Company.id == uuid.UUID(str(raw_company_id))))
                ).scalar_one_or_none()
            except ValueError:
                company = None
        if company is None and obj.get("customer"):
            company = (
                await db.execute(select(Company).where(Company.stripe_customer_id == str(obj["customer"])))
            ).scalar_one_or_none()

        if company is None:
            return {"received": True, "event_type": event_type, "matched_company": False}

        if event_type == "checkout.session.completed":
            plan_id = str(meta.get("plan_id") or "starter")
            plan = PLAN_CATALOG.get(plan_id, PLAN_CATALOG["starter"])
            company.ai_access_mode = "subscription"
            company.subscription_tier = plan.id
            company.subscription_status = "active"
            company.monthly_candidate_limit = plan.monthly_candidate_limit
            if obj.get("customer"):
                company.stripe_customer_id = str(obj["customer"])
            if obj.get("subscription"):
                company.stripe_subscription_id = str(obj["subscription"])
            await db.commit()
        elif event_type in {"customer.subscription.updated", "customer.subscription.created"}:
            status_val = str(obj.get("status") or "active")
            plan_id = str(meta.get("plan_id") or company.subscription_tier or "starter")
            plan = PLAN_CATALOG.get(plan_id)
            company.subscription_status = status_val
            if plan and status_val in {"active", "trialing"}:
                company.subscription_tier = plan.id
                company.monthly_candidate_limit = plan.monthly_candidate_limit
            if obj.get("current_period_end"):
                company.subscription_current_period_end = datetime.fromtimestamp(
                    int(obj["current_period_end"]), tz=timezone.utc
                )
            await db.commit()
        elif event_type == "customer.subscription.deleted":
            company.subscription_status = "canceled"
            company.subscription_tier = "free_trial"
            company.monthly_candidate_limit = 25
            await db.commit()
        elif event_type == "invoice.payment_failed":
            company.subscription_status = "past_due"
            await db.commit()

        return {"received": True, "event_type": event_type, "matched_company": True}
