"""Initial schema owned by the invoices module."""

import sqlalchemy as sa
from alembic import op

revision = "0002_invoices"
down_revision = "0001_auth"
branch_labels = ("invoices",)
depends_on = None


def upgrade():
    op.create_table(
        "invoices_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column('number', sa.String(32), nullable=False),
        sa.Column('customer', sa.String(96), nullable=False),
        sa.Column('amount_cents', sa.Integer(), nullable=False),
        sa.Column('paid', sa.Boolean(), nullable=False),
        sa.Column('memo', sa.String(240), nullable=True),
    )
    op.create_index("ix_invoices_records_owner_id", "invoices_records", ["owner_id"])


def downgrade():
    raise RuntimeError("Restore a verified backup for destructive schema reversal")
