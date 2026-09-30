"""Store versioned full-length material extraction artifacts.

Revision ID: 0030_material_extraction_artifact
Revises: 0029_external_source_review
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0030_material_extraction_artifact"
down_revision: str | None = "0029_external_source_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("materials", sa.Column("extraction_key", sa.String(1000)))
    op.add_column("materials", sa.Column("extraction_sha256", sa.String(64)))
    op.add_column("materials", sa.Column("parser_version", sa.String(50)))


def downgrade() -> None:
    op.drop_column("materials", "parser_version")
    op.drop_column("materials", "extraction_sha256")
    op.drop_column("materials", "extraction_key")
