"""Store diagnostic task input independently of GitHub."""
from alembic import op
import sqlalchemy as sa

revision = "a81e00000001"
down_revision = "dcc5a1d32cc5"
branch_labels = depends_on = None


def upgrade():
    op.add_column("analysis_tasks", sa.Column("diagnostic_input", sa.JSON(), nullable=True))
    for column in ("input_url", "owner", "repository_name", "issue_number"):
        op.alter_column("analysis_tasks", column, nullable=True)


def downgrade():
    for column in ("input_url", "owner", "repository_name", "issue_number"):
        op.alter_column("analysis_tasks", column, nullable=False)
    op.drop_column("analysis_tasks", "diagnostic_input")
