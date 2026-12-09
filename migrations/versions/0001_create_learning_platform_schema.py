"""Create learning platform schema

Revision ID: 0001
Create Date: 2026-12-07 18:09:17.355563
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "courses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_courses")),
    )
    op.create_table(
        "quizzes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quizzes")),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("login", sa.String(length=100), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "role", sa.String(length=16), server_default="student", nullable=False
        ),
        sa.CheckConstraint("role IN ('student', 'admin')", name=op.f("ck_users_role")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("login", name=op.f("uq_users_login")),
    )
    op.create_table(
        "enrollments",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column(
            "enrolled_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_enrollments_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_enrollments_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "course_id", name=op.f("pk_enrollments")),
    )
    op.create_table(
        "lessons",
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column(
            "id",
            sa.Integer(),
            sa.Identity(always=False),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("quiz_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("position > 0", name=op.f("ck_lessons_positive_position")),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_lessons_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["quiz_id"],
            ["quizzes.id"],
            name=op.f("fk_lessons_quiz_id_quizzes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("course_id", "id", name=op.f("pk_lessons")),
        sa.UniqueConstraint(
            "course_id", "position", name=op.f("uq_lessons_course_id_position")
        ),
        sa.UniqueConstraint("quiz_id", name=op.f("uq_lessons_quiz_id")),
    )
    op.create_table(
        "questions",
        sa.Column("quiz_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.CheckConstraint("number > 0", name=op.f("ck_questions_positive_number")),
        sa.ForeignKeyConstraint(
            ["quiz_id"],
            ["quizzes.id"],
            name=op.f("fk_questions_quiz_id_quizzes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("quiz_id", "number", name=op.f("pk_questions")),
    )
    op.create_table(
        "quiz_attempts",
        sa.Column("quiz_id", sa.Integer(), nullable=False),
        sa.Column(
            "id",
            sa.Integer(),
            sa.Identity(always=False),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("question_count", sa.Integer(), nullable=False),
        sa.Column("correct_count", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "correct_count BETWEEN 0 AND question_count",
            name=op.f("ck_quiz_attempts_valid_correct_count"),
        ),
        sa.CheckConstraint(
            "question_count > 0", name=op.f("ck_quiz_attempts_positive_question_count")
        ),
        sa.ForeignKeyConstraint(
            ["quiz_id"],
            ["quizzes.id"],
            name=op.f("fk_quiz_attempts_quiz_id_quizzes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_quiz_attempts_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("quiz_id", "id", name=op.f("pk_quiz_attempts")),
    )
    op.create_index(
        "ix_quiz_attempts_user_id_quiz_id",
        "quiz_attempts",
        ["user_id", "quiz_id"],
        unique=False,
    )
    op.create_table(
        "answer_options",
        sa.Column("quiz_id", sa.Integer(), nullable=False),
        sa.Column("question_number", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("answer_text", sa.Text(), nullable=False),
        sa.Column(
            "is_correct", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.CheckConstraint(
            "number > 0", name=op.f("ck_answer_options_positive_number")
        ),
        sa.ForeignKeyConstraint(
            ["quiz_id", "question_number"],
            ["questions.quiz_id", "questions.number"],
            name=op.f("fk_answer_options_quiz_id_question_number_questions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "quiz_id", "question_number", "number", name=op.f("pk_answer_options")
        ),
    )
    op.create_index(
        "uq_answer_options_correct_per_question",
        "answer_options",
        ["quiz_id", "question_number"],
        unique=True,
        postgresql_where=sa.text("is_correct"),
    )
    op.create_table(
        "lesson_completions",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["course_id", "lesson_id"],
            ["lessons.course_id", "lessons.id"],
            name=op.f("fk_lesson_completions_course_id_lesson_id_lessons"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "course_id"],
            ["enrollments.user_id", "enrollments.course_id"],
            name=op.f("fk_lesson_completions_user_id_course_id_enrollments"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id", "course_id", "lesson_id", name=op.f("pk_lesson_completions")
        ),
    )
    op.create_table(
        "attempt_answers",
        sa.Column("quiz_id", sa.Integer(), nullable=False),
        sa.Column("attempt_id", sa.Integer(), nullable=False),
        sa.Column("question_number", sa.Integer(), nullable=False),
        sa.Column("option_number", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["quiz_id", "attempt_id"],
            ["quiz_attempts.quiz_id", "quiz_attempts.id"],
            name=op.f("fk_attempt_answers_quiz_id_attempt_id_quiz_attempts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["quiz_id", "question_number", "option_number"],
            [
                "answer_options.quiz_id",
                "answer_options.question_number",
                "answer_options.number",
            ],
            name=op.f(
                "fk_attempt_answers_quiz_id_question_number_option_number_answer_options"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "quiz_id", "attempt_id", "question_number", name=op.f("pk_attempt_answers")
        ),
    )


def downgrade() -> None:
    op.drop_table("attempt_answers")
    op.drop_table("lesson_completions")
    op.drop_index(
        "uq_answer_options_correct_per_question",
        table_name="answer_options",
        postgresql_where=sa.text("is_correct"),
    )
    op.drop_table("answer_options")
    op.drop_index("ix_quiz_attempts_user_id_quiz_id", table_name="quiz_attempts")
    op.drop_table("quiz_attempts")
    op.drop_table("questions")
    op.drop_table("lessons")
    op.drop_table("enrollments")
    op.drop_table("users")
    op.drop_table("quizzes")
    op.drop_table("courses")
