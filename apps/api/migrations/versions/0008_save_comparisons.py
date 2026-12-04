"""Save agent pairs and link runs from each shared turn.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "comparisons",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "left_id", sa.Uuid(), sa.ForeignKey("conversations.id"), unique=True, nullable=False
        ),
        sa.Column(
            "right_id", sa.Uuid(), sa.ForeignKey("conversations.id"), unique=True, nullable=False
        ),
        sa.CheckConstraint("left_id <> right_id", name="ck_comparison_distinct_lanes"),
    )
    op.create_index("ix_comparisons_updated_at", "comparisons", ["updated_at"])
    op.add_column("model_runs", sa.Column("comparison_turn_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("model_runs", "comparison_turn_id")
    op.drop_table("comparisons")
