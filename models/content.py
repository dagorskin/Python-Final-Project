from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)

    lessons: Mapped[list[Lesson]] = relationship(
        back_populates="course",
        order_by="Lesson.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Lesson(Base):
    __tablename__ = "lessons"
    __table_args__ = (
        PrimaryKeyConstraint("course_id", "id"),
        UniqueConstraint("course_id", "position"),
        CheckConstraint("position > 0", name="positive_position"),
    )

    # The stable course-scoped key keeps completions valid when lessons are reordered.
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True, autoincrement=True)
    position: Mapped[int]
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    quiz_id: Mapped[int | None] = mapped_column(
        ForeignKey("quizzes.id", ondelete="SET NULL"), unique=True
    )

    course: Mapped[Course] = relationship(back_populates="lessons")
    quiz: Mapped[Quiz | None] = relationship()


class Quiz(Base):
    __tablename__ = "quizzes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_id", "course_id"],
            ["enrollments.user_id", "enrollments.course_id"],
            match="FULL",
            ondelete="CASCADE",
        ),
        Index("ix_quizzes_owner_id_course_id", "owner_id", "course_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    # Both fields are NULL for quizzes in the administrator's catalog.
    owner_id: Mapped[int | None]
    course_id: Mapped[int | None]

    questions: Mapped[list[Question]] = relationship(
        back_populates="quiz",
        order_by="Question.number",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (CheckConstraint("number > 0", name="positive_number"),)

    quiz_id: Mapped[int] = mapped_column(
        ForeignKey("quizzes.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(primary_key=True)
    prompt: Mapped[str] = mapped_column(Text)

    quiz: Mapped[Quiz] = relationship(back_populates="questions")
    options: Mapped[list[AnswerOption]] = relationship(
        back_populates="question",
        order_by="AnswerOption.number",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AnswerOption(Base):
    __tablename__ = "answer_options"
    __table_args__ = (
        ForeignKeyConstraint(
            ["quiz_id", "question_number"],
            ["questions.quiz_id", "questions.number"],
            ondelete="CASCADE",
        ),
        CheckConstraint("number > 0", name="positive_number"),
        Index(
            "uq_answer_options_correct_per_question",
            "quiz_id",
            "question_number",
            unique=True,
            postgresql_where=text("is_correct"),
        ),
    )

    quiz_id: Mapped[int] = mapped_column(primary_key=True)
    question_number: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    answer_text: Mapped[str] = mapped_column(Text)
    is_correct: Mapped[bool] = mapped_column(server_default=false())

    question: Mapped[Question] = relationship(back_populates="options")
