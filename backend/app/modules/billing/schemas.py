"""Pydantic schemas for monthly subscriptions (Stripe) and BYOK API key management."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class CostBreakdownItem(BaseModel):
    label: str
    usd_per_candidate: float
    detail: str


class SubscriptionPlanInfo(BaseModel):
    id: Literal["starter", "growth", "scale"]
    name: str
    tagline: str
    price_monthly_usd: int
    price_cents: int
    monthly_candidate_limit: int
    max_active_jobs: Optional[int] = None
    max_team_members: Optional[int] = None
    effective_cost_per_candidate_usd: float
    recommended: bool = False
    features: List[str]


class BillingPlansResponse(BaseModel):
    currency: str = "usd"
    stripe_configured: bool
    dummy_payment_mode: bool = True
    stripe_publishable_key: Optional[str] = None
    estimated_direct_api_cost_per_candidate_usd: float
    estimated_total_cogs_per_candidate_usd: float
    cost_breakdown: List[CostBreakdownItem]
    plans: List[SubscriptionPlanInfo]


class BillingStatusResponse(BaseModel):
    ai_access_mode: Literal["subscription", "byok"]
    subscription_tier: str
    subscription_status: str
    monthly_candidate_limit: int
    monthly_candidates_used: int
    subscription_current_period_end: Optional[datetime] = None
    stripe_configured: bool
    dummy_payment_mode: bool = True
    has_stripe_customer: bool
    byok_provider: Optional[str] = None
    byok_model: Optional[str] = None
    byok_api_key_configured: bool = False
    byok_api_key_masked: Optional[str] = None
    ready_for_ai: bool
    status_summary: str


class BillingModeUpdateRequest(BaseModel):
    ai_access_mode: Literal["subscription", "byok"]
    byok_provider: Optional[Literal["openai", "google", "anthropic"]] = None
    byok_model: Optional[str] = Field(default=None, max_length=128)
    byok_api_key: Optional[str] = Field(default=None, max_length=512)
    clear_byok_api_key: bool = False

    @field_validator("byok_model", "byok_api_key", mode="before")
    @classmethod
    def _strip_empty(cls, v):
        if isinstance(v, str):
            stripped = v.strip()
            return stripped if stripped else None
        return v


class CheckoutSessionRequest(BaseModel):
    plan_id: Literal["starter", "growth", "scale"]
    success_url: Optional[str] = Field(default=None, max_length=500)
    cancel_url: Optional[str] = Field(default=None, max_length=500)


class CheckoutConfirmRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=255)


class CheckoutSessionResponse(BaseModel):
    checkout_url: str
    session_id: str
    plan_id: str
    price_monthly_usd: int


class BillingPortalResponse(BaseModel):
    portal_url: str
