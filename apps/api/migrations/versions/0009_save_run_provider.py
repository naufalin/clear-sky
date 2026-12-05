import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("model_runs", sa.Column("provider", sa.String(length=16), nullable=True))
    op.create_check_constraint(
        "ck_model_run_provider",
        "model_runs",
        "provider IN ('deterministic', 'openai', 'openrouter')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_model_run_provider", "model_runs", type_="check")
    op.drop_column("model_runs", "provider")
