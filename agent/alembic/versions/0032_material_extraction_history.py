"""Retain content-addressed extraction versions until their material is deleted."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0032_extraction_history"
down_revision: str | None = "0031_chunk_structure"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("materials", sa.Column(
        "extraction_history", postgresql.JSONB(), nullable=False,
        server_default=sa.text("'[]'::jsonb"),
    ))
    op.execute("""
        UPDATE materials SET extraction_history = jsonb_build_array(jsonb_build_object(
            'storage_key', extraction_key, 'sha256', extraction_sha256,
            'parser_version', parser_version)) WHERE extraction_key IS NOT NULL
    """)
    op.create_check_constraint(
        "ck_material_extraction_history_array", "materials",
        "jsonb_typeof(extraction_history) = 'array'",
    )


def downgrade() -> None:
    # Current keys remain in pre-existing columns; historical keys would be orphaned.
    has_history = op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM materials m,
            LATERAL jsonb_array_elements(m.extraction_history) entry
            WHERE entry->>'storage_key' IS DISTINCT FROM m.extraction_key)
    """))
    if has_history:
        raise RuntimeError("Archive or explicitly purge historical extractions before downgrading 0032")
    op.drop_constraint("ck_material_extraction_history_array", "materials", type_="check")
    op.drop_column("materials", "extraction_history")
