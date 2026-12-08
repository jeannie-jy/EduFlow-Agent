"""Persist source-block roles and version-local parent relationships."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0031_chunk_structure"
down_revision: str | None = "0030_material_extraction"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("knowledge_chunks", sa.Column("content_kind", sa.String(24), nullable=False, server_default="legacy"))
    op.add_column("knowledge_chunks", sa.Column("parent_key", sa.String(64)))
    op.add_column("knowledge_chunks", sa.Column("block_id", sa.String(64)))
    op.add_column("knowledge_chunks", sa.Column("heading_path", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.create_check_constraint("ck_knowledge_chunk_kind", "knowledge_chunks", "content_kind IN ('legacy','paragraph','code','formula','table','caption')")
    op.create_check_constraint("ck_knowledge_chunk_parent", "knowledge_chunks", "parent_key IS NULL OR parent_key ~ '^[0-9a-f]{64}$'")
    op.create_check_constraint("ck_knowledge_chunk_block", "knowledge_chunks", "block_id IS NULL OR block_id ~ '^[0-9a-f]{64}$'")
    op.create_check_constraint("ck_knowledge_chunk_structure", "knowledge_chunks", "content_kind = 'legacy' OR (parent_key IS NOT NULL AND block_id IS NOT NULL)")
    op.create_index("ix_knowledge_chunks_parent", "knowledge_chunks", ["version_id", "parent_key"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_chunks_parent", table_name="knowledge_chunks")
    for name in ("ck_knowledge_chunk_structure", "ck_knowledge_chunk_block", "ck_knowledge_chunk_parent", "ck_knowledge_chunk_kind"):
        op.drop_constraint(name, "knowledge_chunks", type_="check")
    for name in ("heading_path", "block_id", "parent_key", "content_kind"):
        op.drop_column("knowledge_chunks", name)
