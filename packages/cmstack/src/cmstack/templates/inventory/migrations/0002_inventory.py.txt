"""Inventory owns only its tables. Disabling this module keeps this history installed."""
import sqlalchemy as sa
from alembic import op

revision = "0002_inventory"
down_revision = "0001_auth"
branch_labels = ("inventory",)
depends_on = None


def upgrade():
    op.create_table("inventory_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("auth_users.id"), nullable=False),
        sa.Column("sku", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("owner_id", "sku", name="uq_inventory_owner_sku"),
        sa.CheckConstraint("quantity >= 0", name="ck_inventory_quantity"))
    op.create_index("ix_inventory_owner_id_id", "inventory_items", ["owner_id", "id"])


def downgrade():
    raise RuntimeError("Restore a verified backup for destructive schema reversal")
