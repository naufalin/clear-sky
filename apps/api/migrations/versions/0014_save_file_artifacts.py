import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("artifact_versions", sa.Column("filename", sa.String(120)))
    op.add_column("artifact_versions", sa.Column("file_content", sa.LargeBinary()))
    op.alter_column("artifact_versions", "html", nullable=True)
    op.create_check_constraint(
        "ck_artifact_version_content",
        "artifact_versions",
        "(html IS NOT NULL AND filename IS NULL AND file_content IS NULL) OR "
        "(html IS NULL AND filename IS NOT NULL AND file_content IS NOT NULL)",
    )


def downgrade() -> None:
    # PostgreSQL rejects the downgrade if it would discard saved file artifacts.
    op.alter_column("artifact_versions", "html", nullable=False)
    op.drop_constraint("ck_artifact_version_content", "artifact_versions", type_="check")
    op.drop_column("artifact_versions", "file_content")
    op.drop_column("artifact_versions", "filename")
