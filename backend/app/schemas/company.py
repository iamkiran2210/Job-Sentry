import uuid
from datetime import datetime
from typing import List, Literal, Optional

from app.schemas.user import UserPublicResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class CompanyCreateRequest(BaseModel):
    name: str
    industry: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None
    location: Optional[str] = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Company name must be at least 2 characters long")
        if len(v) > 255:
            raise ValueError("Company name cannot exceed 255 characters")
        return v


class CompanyUpdateRequest(BaseModel):
    name: Optional[str] = None
    industry: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None
    location: Optional[str] = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if len(v) < 2:
                raise ValueError("Company name must be at least 2 characters long")
            if len(v) > 255:
                raise ValueError("Company name cannot exceed 255 characters")
            return v
        return v


class CompanyResponse(BaseModel):
    id: uuid.UUID
    name: str
    industry: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None
    location: Optional[str] = None
    notification_email: Optional[str] = None
    notification_sender_name: Optional[str] = None
    notification_provider: str = "auto"
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = 587
    smtp_username: Optional[str] = None
    smtp_use_tls: bool = True
    smtp_password_configured: bool = False
    ai_access_mode: str = "subscription"
    subscription_tier: str = "free_trial"
    subscription_status: str = "inactive"
    monthly_candidate_limit: int = 25
    byok_provider: Optional[str] = None
    byok_model: Optional[str] = None
    byok_api_key_configured: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CompanyEmailSettingsUpdateRequest(BaseModel):
    notification_email: Optional[EmailStr] = None
    notification_sender_name: Optional[str] = Field(default=None, max_length=255)
    notification_provider: Literal["auto", "smtp", "sendpulse"] = "auto"
    smtp_host: Optional[str] = Field(default=None, max_length=255)
    smtp_port: Optional[int] = Field(default=587, ge=1, le=65535)
    smtp_username: Optional[str] = Field(default=None, max_length=255)
    smtp_password: Optional[str] = Field(default=None, max_length=512)
    clear_smtp_password: bool = False
    smtp_use_tls: bool = True

    @field_validator("notification_email", mode="before")
    @classmethod
    def _empty_email_to_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v.strip().lower() if isinstance(v, str) else v


class CompanyEmailTestRequest(BaseModel):
    test_recipient: Optional[EmailStr] = None
    outcome: Literal["shortlisted", "rejected"] = "shortlisted"


class CompanyMembersResponse(BaseModel):
    members: List[UserPublicResponse]


class CompanyMemberGrantRequest(BaseModel):
    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()
