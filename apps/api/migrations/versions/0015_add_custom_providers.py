import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "custom_provider_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("base_url", sa.String(512), nullable=False),
        sa.Column("encrypted_key", sa.LargeBinary(), nullable=False),
        sa.Column("models", JSONB(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
    )
    op.drop_constraint("ck_model_run_provider", "model_runs", type_="check")
    op.alter_column("model_runs", "provider", type_=sa.String(39))
    op.create_check_constraint(
        "ck_model_run_provider",
        "model_runs",
        "provider IN ('deterministic', 'openai', 'openrouter', 'subq') "
        "OR provider ~ '^custom-[a-f0-9]{32}$'",
    )


def downgrade() -> None:
    op.drop_constraint("ck_model_run_provider", "model_runs", type_="check")
    op.create_check_constraint(
        "ck_model_run_provider",
        "model_runs",
        "provider IN ('deterministic', 'openai', 'openrouter')",
    )
    op.alter_column("model_runs", "provider", type_=sa.String(16))
    op.drop_table("custom_provider_connections")
