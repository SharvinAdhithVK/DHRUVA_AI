"""Initial DHRUVA AI PostgreSQL-authoritative release & trust schema.

Revision ID: 0001_initial_dhruva
Revises:
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial_dhruva"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "source_scope",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope_version", sa.String(64), nullable=False, unique=True),
        sa.Column("authorization_source", sa.String(255), nullable=False),
        sa.Column("allowed_hosts_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("exclusions_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "url_inventory",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope_version", sa.String(64), nullable=False),
        sa.Column("canonical_url", sa.String(1024), nullable=False, unique=True),
        sa.Column("is_approved", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("exclusion_reason", sa.String(255), nullable=True),
        sa.Column("etag", sa.String(255), nullable=True),
        sa.Column("last_status", sa.Integer(), nullable=True),
        sa.Column("last_successful_check", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_url_inventory_scope_version", "url_inventory", ["scope_version"])

    op.create_table(
        "document_version",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.String(128), nullable=False, unique=True),
        sa.Column("canonical_url", sa.String(1024), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("raw_artifact_uri", sa.String(1024), nullable=False, server_default=""),
        sa.Column("parser_version", sa.String(32), nullable=False, server_default="v1"),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("is_synthetic_test", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_document_version_source_id", "document_version", ["source_id"], unique=True)
    op.create_index("ix_document_version_content_hash", "document_version", ["content_hash"])

    op.create_table(
        "chunk",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chunk_id", sa.String(128), nullable=False, unique=True),
        sa.Column("source_id", sa.String(128), sa.ForeignKey("document_version.source_id", ondelete="CASCADE")),
        sa.Column("section_or_page", sa.String(255), nullable=False, server_default="main"),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("product_tag", sa.String(128), nullable=True),
        sa.Column("chunker_version", sa.String(32), nullable=False, server_default="v1"),
    )
    op.create_index("ix_chunk_chunk_id", "chunk", ["chunk_id"], unique=True)
    op.create_index("ix_chunk_source_id", "chunk", ["source_id"])

    op.create_table(
        "banking_fact",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("evidence_id", sa.String(128), nullable=False, unique=True),
        sa.Column("source_id", sa.String(128), sa.ForeignKey("document_version.source_id", ondelete="CASCADE")),
        sa.Column("product_variant", sa.String(255), nullable=False),
        sa.Column("field_name", sa.String(128), nullable=False),
        sa.Column("normalized_value", sa.String(255), nullable=False),
        sa.Column("unit", sa.String(64), nullable=False, server_default=""),
        sa.Column("periodicity", sa.String(64), nullable=False, server_default=""),
        sa.Column("conditions", sa.Text(), nullable=False, server_default=""),
        sa.Column("exact_excerpt", sa.Text(), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_verdict", sa.String(32), nullable=False, server_default="pending"),
    )
    op.create_index("ix_banking_fact_evidence_id", "banking_fact", ["evidence_id"], unique=True)
    op.create_index("ix_banking_fact_product_variant", "banking_fact", ["product_variant"])

    op.create_table(
        "conflict",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_variant", sa.String(255), nullable=False),
        sa.Column("field_name", sa.String(128), nullable=False),
        sa.Column("evidence_id_a", sa.String(128), nullable=False),
        sa.Column("evidence_id_b", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="open"),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "release",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("release_id", sa.String(64), nullable=False, unique=True),
        sa.Column("manifest_hash", sa.String(64), nullable=False),
        sa.Column("embedding_model", sa.String(128), nullable=False),
        sa.Column("rerank_model", sa.String(128), nullable=False),
        sa.Column("chunker_version", sa.String(32), nullable=False, server_default="v1"),
        sa.Column("state", sa.String(32), nullable=False, server_default="candidate"),
        sa.Column("is_synthetic_test", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_release_release_id", "release", ["release_id"], unique=True)

    op.create_table(
        "release_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("release_id", sa.String(64), sa.ForeignKey("release.release_id", ondelete="CASCADE")),
        sa.Column("source_id", sa.String(128), sa.ForeignKey("document_version.source_id", ondelete="CASCADE")),
        sa.UniqueConstraint("release_id", "source_id", name="uq_release_source"),
    )

    op.create_table(
        "active_release",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("release_id", sa.String(64), sa.ForeignKey("release.release_id"), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("activated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "revocation",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("reason", sa.String(512), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_revocation_target_id", "revocation", ["target_id"])

    op.create_table(
        "refresh_job",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.String(64), nullable=False, unique=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("scope_version", sa.String(64), nullable=False),
        sa.Column("state", sa.String(32), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("last_full_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "audit_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("release_id", sa.String(64), nullable=True),
        sa.Column("reason", sa.String(512), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "admin_user",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(120), nullable=False, unique=True),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, server_default="viewer"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "public_session",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_token", sa.String(128), nullable=False, unique=True),
        sa.Column("language", sa.String(16), nullable=False, server_default="en"),
        sa.Column("last_product", sa.String(128), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_public_session_token", "public_session", ["session_token"], unique=True)

    op.create_table(
        "gap_aggregate",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bucket_date", sa.String(16), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="1"),
    )

    op.create_table(
        "eval_run",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.String(64), nullable=False, unique=True),
        sa.Column("dataset_version", sa.String(64), nullable=False),
        sa.Column("release_id", sa.String(64), nullable=False),
        sa.Column("code_version", sa.String(64), nullable=False),
        sa.Column("artifact_path", sa.String(512), nullable=False),
        sa.Column("latency_p95_ms", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    for tbl in (
        "eval_run",
        "gap_aggregate",
        "public_session",
        "admin_user",
        "audit_event",
        "refresh_job",
        "revocation",
        "active_release",
        "release_members",
        "release",
        "conflict",
        "banking_fact",
        "chunk",
        "document_version",
        "url_inventory",
        "source_scope",
    ):
        op.drop_table(tbl)
