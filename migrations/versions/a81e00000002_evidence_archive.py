"""Keep superseded citation anchors outside active search indexes."""
from alembic import op
import sqlalchemy as sa

revision = "a81e00000002"
down_revision = "a81e00000001"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "archived_chunks",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("repository_id", sa.Integer, sa.ForeignKey("repositories.id"), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_url", sa.String(1000), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("commit_sha", sa.String(100)),
        sa.Column("file_path", sa.String(1000)),
        sa.Column("raw_metadata", sa.JSON),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM archived_chunks)")):
        raise RuntimeError("Archive contains evidence. Keep the table when reverting application code.")
    op.drop_table("archived_chunks")
