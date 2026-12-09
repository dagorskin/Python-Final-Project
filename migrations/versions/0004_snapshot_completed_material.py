"""Keep the lesson material confirmed by each student."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Older completions have no recorded revision. A later confirmation can fill them.
    op.add_column(
        "lesson_completions", sa.Column("title_at_completion", sa.String(255))
    )
    op.add_column("lesson_completions", sa.Column("content_at_completion", sa.Text()))
    op.create_check_constraint(
        "complete_material_snapshot",
        "lesson_completions",
        "(title_at_completion IS NULL) = (content_at_completion IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "complete_material_snapshot", "lesson_completions", type_="check"
    )
    op.drop_column("lesson_completions", "content_at_completion")
    op.drop_column("lesson_completions", "title_at_completion")
