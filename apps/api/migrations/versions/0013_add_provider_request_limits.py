import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("daily_request_limit", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_account_daily_request_limit", "accounts", "daily_request_limit >= 0"
    )
    op.create_table(
        "daily_provider_usage",
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.CheckConstraint("requests >= 0", name="ck_daily_provider_usage_requests"),
    )
    op.create_table(
        "provider_request_reservations",
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("model_runs.id"), primary_key=True),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(
            ("account_id", "day"),
            ("daily_provider_usage.account_id", "daily_provider_usage.day"),
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("provider_request_reservations")
    op.drop_table("daily_provider_usage")
    op.drop_constraint("ck_account_daily_request_limit", "accounts", type_="check")
    op.drop_column("accounts", "daily_request_limit")
