"""Initial schema owned by the {{MODULE_ID}} module."""

import sqlalchemy as sa
from alembic import op

revision = "0002_{{MODULE_ID}}"
down_revision = "0001_auth"
branch_labels = ("{{MODULE_ID}}",)
depends_on = None


def upgrade():
    op.create_table(
        "{{TABLE}}",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
{{MIGRATION_FIELDS}}
    )
    op.create_index("ix_{{TABLE}}_owner_id", "{{TABLE}}", ["owner_id"])


def downgrade():
    raise RuntimeError("Restore a verified backup for destructive schema reversal")
