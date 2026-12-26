"""other sites' projections, backtest projections and the draft board

Revision ID: c4a8d2f19e60
Revises: b3f1c7e2d845
Create Date: 2026-12-26 07:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4a8d2f19e60"
down_revision: str | Sequence[str] | None = "b3f1c7e2d845"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "market_projections",
        sa.Column("player_id", sa.String(), primary_key=True),
        sa.Column("season", sa.Integer(), primary_key=True),
        sa.Column("week", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(8), primary_key=True),
        sa.Column("points", sa.Float(), nullable=False),
        sa.Column("receptions", sa.Float(), nullable=True),
    )
    op.create_index("ix_market_projections_season", "market_projections", ["season", "week"])
    op.create_table(
        "backtest_projections",
        sa.Column("player_id", sa.String(), primary_key=True),
        sa.Column("season", sa.Integer(), primary_key=True),
        sa.Column("week", sa.Integer(), primary_key=True),
        sa.Column("scoring", sa.String(8), primary_key=True),
        sa.Column("mean", sa.Float(), nullable=False),
        sa.Column("q10", sa.Float(), nullable=False),
        sa.Column("q90", sa.Float(), nullable=False),
    )
    op.create_table(
        "draft_board",
        sa.Column("player_id", sa.String(), primary_key=True),
        sa.Column("season", sa.Integer(), primary_key=True),
        sa.Column("scoring", sa.String(8), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("position", sa.String(4), nullable=False),
        sa.Column("team", sa.String(4), nullable=True),
        sa.Column("age", sa.Float(), nullable=True),
        sa.Column("adp", sa.Float(), nullable=True),
        sa.Column("points", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("last_points", sa.Float(), nullable=True),
        sa.Column("last_games", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("draft_board")
    op.drop_table("backtest_projections")
    op.drop_index("ix_market_projections_season", "market_projections")
    op.drop_table("market_projections")
