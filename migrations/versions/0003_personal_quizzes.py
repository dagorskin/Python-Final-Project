"""Associate personal quizzes with a student's course enrollment."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("quizzes", sa.Column("owner_id", sa.Integer(), nullable=True))
    op.add_column("quizzes", sa.Column("course_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_quizzes_owner_id_course_id_enrollments"),
        "quizzes",
        "enrollments",
        ["owner_id", "course_id"],
        ["user_id", "course_id"],
        match="FULL",
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_quizzes_owner_id_course_id", "quizzes", ["owner_id", "course_id"]
    )


def downgrade() -> None:
    # A downgrade would expose personal quizzes as catalog quizzes. This guard
    # is dropped with owner_id and aborts the transaction if any such quiz exists.
    op.create_check_constraint(
        "no_personal_quizzes_on_downgrade", "quizzes", "owner_id IS NULL"
    )
    op.drop_index("ix_quizzes_owner_id_course_id", table_name="quizzes")
    op.drop_constraint(
        op.f("fk_quizzes_owner_id_course_id_enrollments"), "quizzes", type_="foreignkey"
    )
    op.drop_column("quizzes", "course_id")
    op.drop_column("quizzes", "owner_id")
