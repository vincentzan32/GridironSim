"""stadium and wind forecast per game

Revision ID: f4a9c2e7b160
Revises: a7c1e9f4d820
Create Date: 2026-12-27 03:50:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f4a9c2e7b160"
down_revision: str | Sequence[str] | None = "a7c1e9f4d820"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("games", sa.Column("stadium_id", sa.String(8), nullable=True))
    op.add_column("games", sa.Column("wind", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("games", "wind")
    op.drop_column("games", "stadium_id")
