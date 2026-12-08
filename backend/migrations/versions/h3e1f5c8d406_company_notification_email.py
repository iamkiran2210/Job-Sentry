"""Add per-company notification sender email and SMTP configuration columns.

Revision ID: h3e1f5c8d406
Revises: g2d9e4b7c305
"""

from alembic import op
import sqlalchemy as sa

revision = "h3e1f5c8d406"
down_revision = "g2d9e4b7c305"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("notification_email", sa.String(length=255), nullable=True))
    op.add_column("companies", sa.Column("notification_sender_name", sa.String(length=255), nullable=True))
    op.add_column(
        "companies",
        sa.Column("notification_provider", sa.String(length=32), nullable=False, server_default="auto"),
    )
    op.add_column("companies", sa.Column("smtp_host", sa.String(length=255), nullable=True))
    op.add_column(
        "companies",
        sa.Column("smtp_port", sa.Integer(), nullable=True, server_default="587"),
    )
    op.add_column("companies", sa.Column("smtp_username", sa.String(length=255), nullable=True))
    op.add_column("companies", sa.Column("smtp_password_encrypted", sa.Text(), nullable=True))
    op.add_column(
        "companies",
        sa.Column("smtp_use_tls", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )


def downgrade() -> None:
    op.drop_column("companies", "smtp_use_tls")
    op.drop_column("companies", "smtp_password_encrypted")
    op.drop_column("companies", "smtp_username")
    op.drop_column("companies", "smtp_port")
    op.drop_column("companies", "smtp_host")
    op.drop_column("companies", "notification_provider")
    op.drop_column("companies", "notification_sender_name")
    op.drop_column("companies", "notification_email")
