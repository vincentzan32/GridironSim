"""weekly depth charts

Revision ID: e1b7d3a5c402
Revises: c4a8d2f19e60
Create Date: 2026-12-26 19:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1b7d3a5c402"
down_revision: str | Sequence[str] | None = "c4a8d2f19e60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "depth_charts",
        sa.Column("player_id", sa.String(), primary_key=True),
        sa.Column("season", sa.Integer(), primary_key=True),
        sa.Column("week", sa.Integer(), primary_key=True),
        sa.Column("team", sa.String(4), primary_key=True),
        sa.Column("depth", sa.Integer(), nullable=False),
    )
    op.create_index("ix_depth_charts_season", "depth_charts", ["season"])


def downgrade() -> None:
    op.drop_index("ix_depth_charts_season", "depth_charts")
    op.drop_table("depth_charts")
