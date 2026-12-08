"""Состояние сбора отзывов и уникальность площадки точки (REO-43).

Revision ID: cd32c0ef4e43
Revises: c4cba5dd6e6b
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "cd32c0ef4e43"
down_revision: str | Sequence[str] | None = "c4cba5dd6e6b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("collection_run_id", sa.Uuid()))
    op.add_column("sources", sa.Column("collection_lease_until", sa.DateTime(timezone=True)))
    op.create_index(
        "uq_sources_parser_point_platform",
        "sources",
        ["point_id", "platform"],
        unique=True,
        postgresql_where=sa.text("kind = 'parser'"),
    )


def downgrade() -> None:
    op.drop_index("uq_sources_parser_point_platform", table_name="sources")
    op.drop_column("sources", "collection_lease_until")
    op.drop_column("sources", "collection_run_id")
