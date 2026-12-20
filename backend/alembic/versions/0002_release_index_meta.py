"""Add embedding_dim and index_dir to release table.

Revision ID: 0002_release_index_meta
Revises: 0001_initial_dhruva
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_release_index_meta"
down_revision: str | Sequence[str] | None = "0001_initial_dhruva"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "release",
        sa.Column("embedding_dim", sa.Integer(), nullable=False, server_default="384"),
    )
    op.add_column(
        "release",
        sa.Column("index_dir", sa.String(512), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("release", "index_dir")
    op.drop_column("release", "embedding_dim")
