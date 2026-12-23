"""Index bounded dictionary pagination; preserve existing data and schema history."""

from alembic import op

revision = "p1a_dictionaries_002"
down_revision = "p1a_dictionaries_001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_sys_dictionary_entries_order_id", "sys_dictionary_entries", ["order", "id"])
    op.create_index(
        "ix_sys_dictionary_entries_category_order_id",
        "sys_dictionary_entries",
        ["category", "order", "id"],
    )


def downgrade():
    op.drop_index("ix_sys_dictionary_entries_category_order_id", table_name="sys_dictionary_entries")
    op.drop_index("ix_sys_dictionary_entries_order_id", table_name="sys_dictionary_entries")
