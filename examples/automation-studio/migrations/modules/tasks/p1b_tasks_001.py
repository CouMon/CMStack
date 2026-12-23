"""Persistent queue, interval schedules and explicit worker control."""

import sqlalchemy as sa
from alembic import op

revision = "p1b_tasks_001"
down_revision = "0001_auth"
branch_labels = ("tasks",)
depends_on = None


def upgrade():
    op.create_table(
        "automation_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("auth_users.id"), nullable=False),
        sa.Column("handler", sa.String(100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("lease_until", sa.BigInteger(), nullable=True),
        sa.Column("lease_token", sa.String(36), nullable=True),
        sa.Column("worker_id", sa.String(36), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_jobs_owner_key"),
    )
    op.create_index("ix_jobs_ready", "automation_jobs", ["status", "available_at", "priority", "id"])
    op.create_index("ix_jobs_lease", "automation_jobs", ["status", "lease_until"])
    op.create_index("ix_jobs_owner_created", "automation_jobs", ["owner_id", "created_at", "id"])
    op.create_table(
        "automation_schedules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("auth_users.id"), nullable=False),
        sa.Column("handler", sa.String(100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column("next_run_at", sa.BigInteger(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_schedules_due", "automation_schedules", ["enabled", "next_run_at", "id"])
    op.create_table(
        "automation_workers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("heartbeat_at", sa.BigInteger(), nullable=False),
        sa.Column("stop_requested", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
    )


def downgrade():
    raise RuntimeError("Disable retains tasks and data. Restore a verified backup for rollback.")
