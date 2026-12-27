"""injury status next to a projection

Revision ID: a7c1e9f4d820
Revises: e1b7d3a5c402
Create Date: 2026-12-26 20:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c1e9f4d820"
down_revision: str | Sequence[str] | None = "e1b7d3a5c402"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projections", sa.Column("injury", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("projections", "injury")
