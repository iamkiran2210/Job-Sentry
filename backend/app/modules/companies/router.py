import uuid

from app.core.database import get_db
from app.core.dependencies import get_current_active_user
from app.models.user import User
from app.modules.companies.service import CompaniesService
from app.schemas.company import (
    CompanyCreateRequest,
    CompanyEmailSettingsUpdateRequest,
    CompanyEmailTestRequest,
    CompanyMemberGrantRequest,
    CompanyResponse,
    CompanyUpdateRequest,
)
from app.schemas.user import UserPublicResponse
from app.utils.responses import success_response
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/companies", tags=["Companies"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create a new company",
    description="Creates a company organization and assigns the creator as administrator.",
)
async def create_company(
    request: CompanyCreateRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    company = await CompaniesService.create_company(db, current_user, request)
    return success_response(
        data=CompanyResponse.model_validate(company).model_dump(mode="json"),
        message="Company created successfully",
        status_code=status.HTTP_201_CREATED,
    )


@router.get(
    "/me",
    status_code=status.HTTP_200_OK,
    summary="Get current user company",
    description="Returns company information for the authenticated user (recruiters and admins).",
)
async def get_my_company(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    company = await CompaniesService.get_user_company(db, current_user)
    return success_response(
        data=CompanyResponse.model_validate(company).model_dump(mode="json"),
        message="Company details retrieved successfully",
        status_code=status.HTTP_200_OK,
    )


@router.put(
    "/me",
    status_code=status.HTTP_200_OK,
    summary="Update current company",
    description="Updates company information. Restricted to company administrators.",
)
async def update_my_company(
    request: CompanyUpdateRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    company = await CompaniesService.update_company(db, current_user, request)
    return success_response(
        data=CompanyResponse.model_validate(company).model_dump(mode="json"),
        message="Company updated successfully",
        status_code=status.HTTP_200_OK,
    )


@router.get(
    "/me/email-settings/status",
    status_code=status.HTTP_200_OK,
    summary="Check SendPulse verified senders and email delivery readiness",
)
async def get_my_company_email_status(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    from app.modules.candidate_intelligence.notifications import (
        fetch_sendpulse_verified_senders,
        load_sendpulse_config,
    )

    company = await CompaniesService.get_user_company(db, current_user)
    sp_cfg = load_sendpulse_config()
    verified_senders = await fetch_sendpulse_verified_senders(config=sp_cfg) if sp_cfg else []
    selected = (company.notification_email or "").strip().lower() or None
    return success_response(
        data={
            "sendpulse_configured": sp_cfg is not None,
            "sendpulse_verified_senders": verified_senders,
            "selected_email": selected,
            "selected_email_verified_in_sendpulse": bool(selected and selected in verified_senders),
            "company_smtp_ready": bool(
                selected and company.smtp_host and company.smtp_password_encrypted
            ),
        },
        message="Email provider status retrieved",
        status_code=status.HTTP_200_OK,
    )


@router.put(
    "/me/email-settings",
    status_code=status.HTTP_200_OK,
    summary="Configure company notification sender email",
    description="Sets the company's sender email address and optional direct SMTP credentials (via aiosmtplib) used across all candidate notifications.",
)
async def update_my_company_email_settings(
    request: CompanyEmailSettingsUpdateRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    company = await CompaniesService.update_email_settings(db, current_user, request)
    return success_response(
        data=CompanyResponse.model_validate(company).model_dump(mode="json"),
        message="Company notification email settings updated successfully",
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/me/email-settings/test",
    status_code=status.HTTP_200_OK,
    summary="Send a test candidate notification email using company email settings",
    description="Sends a sample shortlist or rejection email using the company's configured sender address and provider.",
)
async def test_my_company_email_settings(
    request: CompanyEmailTestRequest = CompanyEmailTestRequest(),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    from app.modules.candidate_intelligence.notifications import send_candidate_notification

    CompaniesService._require_company_admin(current_user)
    company = await CompaniesService.get_user_company(db, current_user)
    recipient = str(request.test_recipient) if request.test_recipient else current_user.email
    result = await send_candidate_notification(
        recipient_email=recipient,
        candidate_name=current_user.name or "Test Candidate",
        job_title="Sample Role (Email Configuration Test)",
        company_name=company.name,
        company=company,
        outcome=request.outcome,
        include_score=False,
    )
    return success_response(
        data=result,
        message="Test notification email processed",
        status_code=status.HTTP_200_OK,
    )


@router.get(
    "/me/members",
    status_code=status.HTTP_200_OK,
    summary="List company members",
    description="Returns all users belonging to the company. Restricted to company administrators.",
)
async def get_company_members(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    members = await CompaniesService.get_company_members(db, current_user)
    serialized_members = [
        UserPublicResponse.model_validate(m).model_dump(mode="json") for m in members
    ]
    return success_response(
        data=serialized_members,
        message="Company members retrieved successfully",
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/me/members",
    status_code=status.HTTP_201_CREATED,
    summary="Grant company access",
    description="Adds an existing registered user as a recruiter in the current company.",
)
async def add_company_member(
        request: CompanyMemberGrantRequest,
        current_user: User = Depends(get_current_active_user),
        db: AsyncSession = Depends(get_db),
):
    member = await CompaniesService.add_company_member(db, current_user, request)
    return success_response(
        data=UserPublicResponse.model_validate(member).model_dump(mode="json"),
        message="Company access granted successfully",
        status_code=status.HTTP_201_CREATED,
    )


@router.delete(
    "/me/members",
    status_code=status.HTTP_200_OK,
    summary="Remove all non-admin company members (Data Explorer)",
    description="Removes all non-administrator recruiters from the current company while preserving company administrators.",
)
async def remove_all_company_members(
        current_user: User = Depends(get_current_active_user),
        db: AsyncSession = Depends(get_db),
):
    counts = await CompaniesService.remove_all_company_members(db, current_user)
    return success_response(counts, "All removable team members removed successfully")


@router.delete(
    "/me/members/{member_id}",
    status_code=status.HTTP_200_OK,
    summary="Revoke company access",
    description="Removes a recruiter from the current company.",
)
async def remove_company_member(
        member_id: uuid.UUID,
        current_user: User = Depends(get_current_active_user),
        db: AsyncSession = Depends(get_db),
):
    await CompaniesService.remove_company_member(db, current_user, member_id)
    return success_response(None, "Company access revoked successfully")
