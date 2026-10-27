"""Project-private web evidence snapshots.

Revision ID: 0033_web_snapshots
Revises: 0032_extraction_history
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0033_web_snapshots"
down_revision = "0032_extraction_history"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("web_evidence_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_key", sa.String(80), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "source_key", "version"))
    op.create_index("ix_web_evidence_snapshots_project_id", "web_evidence_snapshots", ["project_id"])


def downgrade():
    op.drop_table("web_evidence_snapshots")
