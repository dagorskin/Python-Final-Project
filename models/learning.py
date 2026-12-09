from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    PrimaryKeyConstraint,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .content import AnswerOption, Course, Lesson, Quiz
from .users import User


class Enrollment(Base):
    __tablename__ = "enrollments"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True
    )
    enrolled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[User] = relationship()
    course: Mapped[Course] = relationship()
    completions: Mapped[list[LessonCompletion]] = relationship(
        back_populates="enrollment", cascade="all, delete-orphan", passive_deletes=True
    )


class LessonCompletion(Base):
    __tablename__ = "lesson_completions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "course_id"],
            ["enrollments.user_id", "enrollments.course_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["course_id", "lesson_id"],
            ["lessons.course_id", "lessons.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(title_at_completion IS NULL) = (content_at_completion IS NULL)",
            name="complete_material_snapshot",
        ),
    )

    user_id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(primary_key=True)
    lesson_id: Mapped[int] = mapped_column(primary_key=True)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Both fields are unknown for completions recorded before migration 0004.
    title_at_completion: Mapped[str | None] = mapped_column(String(255))
    content_at_completion: Mapped[str | None] = mapped_column(Text)

    enrollment: Mapped[Enrollment] = relationship(back_populates="completions")
    lesson: Mapped[Lesson] = relationship(viewonly=True)


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"
    __table_args__ = (
        PrimaryKeyConstraint("quiz_id", "id"),
        CheckConstraint("question_count > 0", name="positive_question_count"),
        CheckConstraint(
            "correct_count BETWEEN 0 AND question_count", name="valid_correct_count"
        ),
        Index("ix_quiz_attempts_user_id_quiz_id", "user_id", "quiz_id"),
    )

    quiz_id: Mapped[int] = mapped_column(
        ForeignKey("quizzes.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Keep the grade earned at submission even if an administrator edits the quiz.
    question_count: Mapped[int]
    correct_count: Mapped[int]

    quiz: Mapped[Quiz] = relationship()
    user: Mapped[User] = relationship()
    answers: Mapped[list[AttemptAnswer]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def passed(self) -> bool:
        return (
            self.question_count > 0
            and self.correct_count * 100 >= self.question_count * 70
        )

    @property
    def score_percent(self) -> float:
        return round(self.correct_count * 100 / self.question_count, 2)


class AttemptAnswer(Base):
    __tablename__ = "attempt_answers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["quiz_id", "attempt_id"],
            ["quiz_attempts.quiz_id", "quiz_attempts.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["quiz_id", "question_number", "option_number"],
            [
                "answer_options.quiz_id",
                "answer_options.question_number",
                "answer_options.number",
            ],
        ),
    )

    quiz_id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(primary_key=True)
    question_number: Mapped[int] = mapped_column(primary_key=True)
    option_number: Mapped[int]

    attempt: Mapped[QuizAttempt] = relationship(back_populates="answers")
    selected_option: Mapped[AnswerOption] = relationship(viewonly=True)
