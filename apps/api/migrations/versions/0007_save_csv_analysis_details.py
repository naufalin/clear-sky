"""Save Python code and computed JSON with each run.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("model_runs", sa.Column("csv_analysis", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("model_runs", "csv_analysis")
