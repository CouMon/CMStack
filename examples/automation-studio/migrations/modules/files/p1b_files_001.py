"""File metadata; blob durability is managed by the local storage adapter."""

import sqlalchemy as sa
from alembic import op

revision = "p1b_files_001"
down_revision = "0001_auth"
branch_labels = ("files",)
depends_on = None


def upgrade():
    op.create_table(
        "automation_files",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("auth_users.id"), nullable=False),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_files_owner_created", "automation_files", ["owner_id", "created_at", "id"])
    op.create_index("ix_files_digest", "automation_files", ["sha256"])


def downgrade():
    raise RuntimeError("Disable retains file metadata. Restore a verified backup for rollback.")
