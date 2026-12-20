"""Add worker_node and worker_job tables for Alternative B inference worker.

Revision ID: 0003_worker_queue_tables
Revises: 0002_release_index_meta
Create Date: 2026-12-19 20:05:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_worker_queue_tables"
down_revision: Union[str, None] = "0002_release_index_meta"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "worker_node",
        sa.Column("worker_id", sa.String(length=128), primary_key=True),
        sa.Column("hostname", sa.String(length=255), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="online"),
        sa.Column(
            "last_heartbeat_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "registered_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    op.create_table(
        "worker_job",
        sa.Column("job_id", sa.String(length=64), primary_key=True),
        sa.Column("job_type", sa.String(length=32), nullable=False),
        sa.Column("release_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("claimed_by", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_worker_job_job_type", "worker_job", ["job_type"])
    op.create_index("ix_worker_job_status", "worker_job", ["status"])
    op.create_index("ix_worker_job_claimed_by", "worker_job", ["claimed_by"])


def downgrade() -> None:
    op.drop_index("ix_worker_job_claimed_by", table_name="worker_job")
    op.drop_index("ix_worker_job_status", table_name="worker_job")
    op.drop_index("ix_worker_job_job_type", table_name="worker_job")
    op.drop_table("worker_job")
    op.drop_table("worker_node")
