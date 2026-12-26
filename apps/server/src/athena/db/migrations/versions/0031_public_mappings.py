"""Public names the admin points at a local address

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("public_hostnames", sa.Column("target", sa.String(length=300), nullable=True))


def downgrade() -> None:
    op.drop_column("public_hostnames", "target")
