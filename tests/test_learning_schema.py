import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import (
    AnswerOption,
    AttemptAnswer,
    Course,
    Enrollment,
    Lesson,
    LessonCompletion,
    Question,
    Quiz,
    QuizAttempt,
    User,
)


@pytest.mark.parametrize(
    ("correct", "total", "expected"),
    [(7, 10, True), (16, 23, False), (5, 7, True), (0, 0, False)],
)
def test_passing_score_uses_unrounded_percentage(correct, total, expected):
    attempt = QuizAttempt(correct_count=correct, question_count=total)
    assert attempt.passed is expected


@pytest.fixture
def session() -> Iterator[Session]:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run against a migrated test database")
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            yield db
    finally:
        engine.dispose()


@pytest.fixture
def student(session: Session) -> User:
    user = User(
        login=uuid4().hex, first_name="Test", last_name="Student", password_hash="test"
    )
    session.add(user)
    session.flush()
    return user


def test_lesson_completion_is_unique_and_belongs_to_enrolled_course(session, student):
    course = Course(title="Enrolled course", description="")
    other_course = Course(title="Other course", description="")
    lesson = Lesson(
        course=course, position=1, title="First", description="", content="Text"
    )
    other_lesson = Lesson(
        course=other_course, position=1, title="Other", description="", content="Text"
    )
    session.add_all([lesson, other_lesson, Enrollment(user=student, course=course)])
    session.flush()

    completion = insert(LessonCompletion).values(
        user_id=student.id, course_id=course.id
    )
    session.execute(completion.values(lesson_id=lesson.id))
    with pytest.raises(IntegrityError) as duplicate, session.begin_nested():
        session.execute(completion.values(lesson_id=lesson.id))
    assert duplicate.value.orig.sqlstate == "23505"  # unique_violation

    with pytest.raises(IntegrityError) as wrong_course, session.begin_nested():
        session.execute(completion.values(lesson_id=other_lesson.id))
    assert wrong_course.value.orig.sqlstate == "23503"  # foreign_key_violation


def test_attempt_answer_requires_an_option_from_its_question_and_quiz(session, student):
    first = Question(
        number=1, prompt="First?", options=[AnswerOption(number=1, answer_text="A")]
    )
    second = Question(
        number=2, prompt="Second?", options=[AnswerOption(number=2, answer_text="B")]
    )
    quiz = Quiz(title="Quiz", questions=[first, second])
    foreign_question = Question(
        number=1,
        prompt="Other quiz?",
        options=[AnswerOption(number=3, answer_text="C")],
    )
    attempt = QuizAttempt(quiz=quiz, user=student, question_count=2, correct_count=0)
    session.add_all([attempt, Quiz(title="Other quiz", questions=[foreign_question])])
    session.flush()

    answer = insert(AttemptAnswer).values(
        quiz_id=quiz.id, attempt_id=attempt.id, question_number=1
    )
    for foreign_option in (2, 3):
        with pytest.raises(IntegrityError) as wrong_option, session.begin_nested():
            session.execute(answer.values(option_number=foreign_option))
        assert wrong_option.value.orig.sqlstate == "23503"
    session.execute(answer.values(option_number=1))


def test_lower_scoring_retake_preserves_attempt_history_and_completion(
    session, student
):
    course = Course(title="Course", description="")
    quiz = Quiz(title="Lesson quiz")
    lesson = Lesson(
        course=course,
        position=1,
        title="Lesson",
        description="",
        content="Text",
        quiz=quiz,
    )
    session.add_all([lesson, Enrollment(user=student, course=course)])
    session.flush()

    first = QuizAttempt(quiz=quiz, user=student, question_count=10, correct_count=7)
    session.add_all(
        [
            first,
            LessonCompletion(
                user_id=student.id, course_id=course.id, lesson_id=lesson.id
            ),
        ]
    )
    session.flush()
    second = QuizAttempt(quiz=quiz, user=student, question_count=10, correct_count=6)
    session.add(second)
    session.flush()

    scores = session.scalars(
        select(QuizAttempt.correct_count)
        .where(QuizAttempt.user_id == student.id, QuizAttempt.quiz_id == quiz.id)
        .order_by(QuizAttempt.id)
    ).all()
    assert scores == [7, 6]
    assert session.get(LessonCompletion, (student.id, course.id, lesson.id)) is not None
