"""Record model run details.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLE = "model_runs"
STATUS_CHECK = "ck_model_run_status"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("system_prompt", sa.Text()))
    op.add_column(TABLE, sa.Column("input_messages", JSONB()))
    op.add_column(TABLE, sa.Column("settings", JSONB()))
    op.add_column(TABLE, sa.Column("resolved_model", sa.String(128)))
    op.add_column(TABLE, sa.Column("first_text_ms", sa.Integer()))
    op.add_column(TABLE, sa.Column("total_latency_ms", sa.Integer()))
    op.add_column(TABLE, sa.Column("usage", JSONB()))
    op.add_column(TABLE, sa.Column("cost", JSONB()))
    op.drop_constraint(STATUS_CHECK, TABLE, type_="check")
    op.create_check_constraint(
        STATUS_CHECK,
        TABLE,
        "status IN ('running', 'completed', 'failed', 'cancelled', 'interrupted')",
    )


def downgrade() -> None:
    op.execute("UPDATE model_runs SET status = 'interrupted' WHERE status = 'cancelled'")
    op.drop_constraint(STATUS_CHECK, TABLE, type_="check")
    op.create_check_constraint(
        STATUS_CHECK, TABLE, "status IN ('running', 'completed', 'failed', 'interrupted')"
    )
    for column in (
        "cost",
        "usage",
        "total_latency_ms",
        "first_text_ms",
        "resolved_model",
        "settings",
        "input_messages",
        "system_prompt",
    ):
        op.drop_column(TABLE, column)
