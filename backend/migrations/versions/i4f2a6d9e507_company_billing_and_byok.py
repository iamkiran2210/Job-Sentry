"""Add per-company billing subscription and BYOK AI API key configuration columns.

Revision ID: i4f2a6d9e507
Revises: h3e1f5c8d406
"""

from alembic import op
import sqlalchemy as sa

revision = "i4f2a6d9e507"
down_revision = "h3e1f5c8d406"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column("ai_access_mode", sa.String(length=32), nullable=False, server_default="subscription"),
    )
    op.add_column(
        "companies",
        sa.Column("subscription_tier", sa.String(length=32), nullable=False, server_default="free_trial"),
    )
    op.add_column(
        "companies",
        sa.Column("subscription_status", sa.String(length=32), nullable=False, server_default="inactive"),
    )
    op.add_column("companies", sa.Column("stripe_customer_id", sa.String(length=255), nullable=True))
    op.add_column("companies", sa.Column("stripe_subscription_id", sa.String(length=255), nullable=True))
    op.add_column(
        "companies",
        sa.Column("subscription_current_period_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "companies",
        sa.Column("monthly_candidate_limit", sa.Integer(), nullable=False, server_default="25"),
    )
    op.add_column("companies", sa.Column("byok_provider", sa.String(length=32), nullable=True))
    op.add_column("companies", sa.Column("byok_model", sa.String(length=128), nullable=True))
    op.add_column("companies", sa.Column("byok_api_key_encrypted", sa.Text(), nullable=True))
    op.add_column("companies", sa.Column("byok_api_key_last4", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("companies", "byok_api_key_last4")
    op.drop_column("companies", "byok_api_key_encrypted")
    op.drop_column("companies", "byok_model")
    op.drop_column("companies", "byok_provider")
    op.drop_column("companies", "monthly_candidate_limit")
    op.drop_column("companies", "subscription_current_period_end")
    op.drop_column("companies", "stripe_subscription_id")
    op.drop_column("companies", "stripe_customer_id")
    op.drop_column("companies", "subscription_status")
    op.drop_column("companies", "subscription_tier")
    op.drop_column("companies", "ai_access_mode")
