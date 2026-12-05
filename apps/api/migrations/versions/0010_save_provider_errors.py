import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("model_runs", sa.Column("provider_error", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("model_runs", "provider_error")
