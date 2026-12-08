"""FastAPI routes for Stripe monthly subscriptions and BYOK API key management."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_active_user
from app.models.user import User
from app.modules.billing.schemas import (
    BillingModeUpdateRequest,
    CheckoutConfirmRequest,
    CheckoutSessionRequest,
)
from app.modules.billing.service import BillingService
from app.utils.responses import success_response

router = APIRouter(prefix="/billing", tags=["Billing & AI Access"])


@router.get(
    "/plans",
    status_code=status.HTTP_200_OK,
    summary="List calculated monthly subscription plans and cost breakdown",
)
async def list_billing_plans(
    current_user: User = Depends(get_current_active_user),  # noqa: ARG001
):
    plans = BillingService.get_plans()
    return success_response(
        data=plans.model_dump(mode="json"),
        message="Billing plans retrieved successfully",
        status_code=status.HTTP_200_OK,
    )


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Get company subscription, monthly usage, and BYOK status",
)
async def get_billing_status(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    data = await BillingService.get_status(db, current_user)
    return success_response(
        data=data.model_dump(mode="json"),
        message="Billing status retrieved successfully",
        status_code=status.HTTP_200_OK,
    )


@router.put(
    "/mode",
    status_code=status.HTTP_200_OK,
    summary="Switch between Stripe subscription and Bring Your Own API Key (BYOK)",
)
async def update_billing_mode(
    request: BillingModeUpdateRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    data = await BillingService.update_mode(db, current_user, request)
    return success_response(
        data=data.model_dump(mode="json"),
        message="AI access mode updated successfully",
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/checkout",
    status_code=status.HTTP_200_OK,
    summary="Create a Stripe Checkout session for a monthly subscription plan",
)
async def create_checkout_session(
    request: CheckoutSessionRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    data = await BillingService.create_checkout_session(db, current_user, request)
    return success_response(
        data=data,
        message="Stripe checkout session created",
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/checkout/confirm",
    status_code=status.HTTP_200_OK,
    summary="Confirm a completed Stripe Checkout session and activate subscription",
)
async def confirm_checkout_session(
    request: CheckoutConfirmRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    data = await BillingService.confirm_checkout_session(db, current_user, request.session_id)
    return success_response(
        data=data.model_dump(mode="json"),
        message="Subscription activated successfully",
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/portal",
    status_code=status.HTTP_200_OK,
    summary="Create a simulated Stripe Billing Portal redirect",
)
async def create_billing_portal(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    data = await BillingService.create_portal_session(db, current_user)
    return success_response(
        data=data,
        message="Billing portal session created",
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/cancel",
    status_code=status.HTTP_200_OK,
    summary="Cancel the simulated monthly subscription",
)
async def cancel_subscription(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    data = await BillingService.cancel_subscription(db, current_user)
    return success_response(
        data=data.model_dump(mode="json"),
        message="Simulated subscription canceled",
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/webhook",
    status_code=status.HTTP_200_OK,
    summary="Stripe webhook endpoint (HMAC-SHA256 verified)",
)
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: AsyncSession = Depends(get_db),
):
    raw_body = await request.body()
    data = await BillingService.handle_webhook(db, raw_body, stripe_signature)
    return success_response(
        data=data,
        message="Webhook processed",
        status_code=status.HTTP_200_OK,
    )
