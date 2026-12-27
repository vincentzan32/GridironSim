"""the stat line behind each site's projection, for leagues with custom scoring

Revision ID: b8d3e6f1a294
Revises: f4a9c2e7b160
Create Date: 2026-12-27 04:45:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d3e6f1a294"
down_revision: str | Sequence[str] | None = "f4a9c2e7b160"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("market_projections", sa.Column("stats", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("market_projections", "stats")
