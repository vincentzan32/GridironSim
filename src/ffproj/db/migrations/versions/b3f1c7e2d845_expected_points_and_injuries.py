"""expected points and injury reports

Expected fantasy points per player-game (usage features) and weekly injury reports (role and
injury features, and hiding ruled-out players).

Revision ID: b3f1c7e2d845
Revises: 7d2e4b1c9a30
Create Date: 2026-12-24 11:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3f1c7e2d845"
down_revision: str | Sequence[str] | None = "7d2e4b1c9a30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EXPECTED = ["x_points", "x_rec_points", "x_rush_points", "x_pass_points", "x_tds",
            "x_receptions"]


def upgrade() -> None:
    for col in EXPECTED:
        op.add_column("player_weeks", sa.Column(col, sa.Float(), nullable=True))
    op.create_table(
        "injury_reports",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("player_id", sa.String(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("week", sa.Integer(), nullable=False),
        sa.Column("injury_report", sa.Integer(), nullable=False),
        sa.Column("practice_report", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("player_id", "season", "week"),
    )
    op.create_index("ix_injury_reports_player_id", "injury_reports", ["player_id"])
    op.create_index("ix_injury_reports_season", "injury_reports", ["season"])


def downgrade() -> None:
    op.drop_table("injury_reports")
    for col in reversed(EXPECTED):
        op.drop_column("player_weeks", col)
