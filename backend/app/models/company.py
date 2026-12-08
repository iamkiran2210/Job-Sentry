from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from app.models.base import BaseModel
from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.models.job import Job
    from app.models.user import User


class Company(BaseModel):
    """
    Company model representing an organization registered in Job Sentry.
    """

    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    industry: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    website: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Company-selected notification sender settings (used across all job/ranking notifications)
    notification_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    notification_sender_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    notification_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="auto")
    smtp_host: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    smtp_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=587)
    smtp_username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    smtp_password_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    smtp_use_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # AI Access Mode (BYOK default — users provide their own API key; Stripe checkout is simulated/dummy)
    ai_access_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="byok")
    subscription_tier: Mapped[str] = mapped_column(String(32), nullable=False, default="free_trial")
    subscription_status: Mapped[str] = mapped_column(String(32), nullable=False, default="inactive")
    stripe_customer_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    stripe_subscription_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    subscription_current_period_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    monthly_candidate_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=25)
    byok_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    byok_model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    byok_api_key_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    byok_api_key_last4: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)

    @property
    def smtp_password_configured(self) -> bool:
        return bool(self.smtp_password_encrypted)

    @property
    def byok_api_key_configured(self) -> bool:
        return bool(self.byok_api_key_encrypted)

    # Relationships
    users: Mapped[List["User"]] = relationship(
        "User",
        back_populates="company",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    jobs: Mapped[List["Job"]] = relationship(
        "Job",
        back_populates="company",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
