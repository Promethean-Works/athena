"""Cloudflare subdomains Athena made for apps

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "public_hostnames",
        sa.Column("hostname", sa.String(length=253), primary_key=True),
        sa.Column("app_name", sa.String(length=63), nullable=False),
        sa.Column("protected", sa.Boolean(), nullable=False),
        sa.Column("record_id", sa.String(length=64), nullable=True),
        sa.Column("access_id", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("public_hostnames")
