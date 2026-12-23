"""Allow invoices to have a calendar due date. Existing invoices remain undated."""

import sqlalchemy as sa
from alembic import op

revision = "0003_due_date"
down_revision = "0002_invoices"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("invoices_records", sa.Column("due_date", sa.Date(), nullable=True))


def downgrade():
    raise RuntimeError("Restore a verified backup for destructive schema reversal")
