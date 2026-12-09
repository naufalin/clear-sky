import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mcp_servers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("endpoint", sa.String(512), nullable=False),
        sa.Column("encrypted_token", sa.LargeBinary()),
        sa.Column("tools", JSONB(), nullable=False),
    )
    op.create_index("ix_mcp_servers_owner_id", "mcp_servers", ["owner_id"])


def downgrade() -> None:
    op.drop_table("mcp_servers")
