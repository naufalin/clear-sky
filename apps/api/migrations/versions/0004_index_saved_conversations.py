"""Add titles and activity dates to saved conversations.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("title", sa.String(100)))
    op.add_column(
        "conversations",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.execute("""
        UPDATE conversations AS conversation
        SET title = COALESCE((
            SELECT NULLIF(left(btrim(regexp_replace(split_part(message.content, chr(10), 1), '[[:space:]]+', ' ', 'g')), 100), '')
            FROM messages AS message
            WHERE message.conversation_id = conversation.id AND message.role = 'user'
            ORDER BY message.id
            LIMIT 1
        ), 'New conversation'),
        updated_at = COALESCE((
            SELECT max(run.started_at)
            FROM model_runs AS run
            WHERE run.conversation_id = conversation.id
        ), conversation.created_at)
    """)
    op.alter_column("conversations", "title", nullable=False)
    op.alter_column("conversations", "updated_at", nullable=False)
    op.create_index("ix_conversations_updated_at", "conversations", ["updated_at"])


def downgrade() -> None:
    op.drop_index("ix_conversations_updated_at", table_name="conversations")
    op.drop_column("conversations", "updated_at")
    op.drop_column("conversations", "title")
