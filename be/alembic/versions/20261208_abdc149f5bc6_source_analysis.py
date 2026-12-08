"""Состояние фонового анализа отзывов площадки (REO-44).

Revision ID: abdc149f5bc6
Revises: cd32c0ef4e43
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "abdc149f5bc6"
down_revision: str | Sequence[str] | None = "cd32c0ef4e43"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("analysis_run_id", sa.Uuid()))
    op.add_column("sources", sa.Column("analysis_lease_until", sa.DateTime(timezone=True)))
    op.add_column(
        "sources",
        sa.Column("analysis_failed", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("sources", "analysis_failed")
    op.drop_column("sources", "analysis_lease_until")
    op.drop_column("sources", "analysis_run_id")
