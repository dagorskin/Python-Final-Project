from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from auth.routes import CurrentUser
from database import Db
from models import AttemptAnswer, Quiz, QuizAttempt

from .access import available_lesson, mark_completed
from .admin_quizzes import load_quiz
from .schemas import EntityId

router = APIRouter(prefix="/courses", tags=["student"])


class SubmittedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    question_number: EntityId
    option_number: EntityId


class AttemptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[SubmittedAnswer]


class AttemptResult(BaseModel):
    attempt_id: int
    quiz_id: int
    correct_count: int
    question_count: int
    score_percent: float
    passed: bool

    @classmethod
    def from_attempt(cls, attempt: QuizAttempt) -> AttemptResult:
        return cls(
            attempt_id=attempt.id,
            quiz_id=attempt.quiz_id,
            correct_count=attempt.correct_count,
            question_count=attempt.question_count,
            score_percent=attempt.score_percent,
            passed=attempt.passed,
        )


def grade_attempt(quiz: Quiz, data: AttemptInput, user_id: int) -> QuizAttempt:
    if not quiz.questions:
        raise HTTPException(409, "This quiz has no questions")

    choices = {answer.question_number: answer.option_number for answer in data.answers}
    if len(choices) != len(data.answers) or choices.keys() != {
        question.number for question in quiz.questions
    }:
        raise HTTPException(422, "Submit exactly one answer to each question")

    correct_count = 0
    answers = []
    for question in quiz.questions:
        options = {option.number: option for option in question.options}
        selected = options.get(choices[question.number])
        if selected is None:
            raise HTTPException(422, f"Unknown option for question {question.number}")
        correct_count += int(selected.is_correct)
        answers.append(
            AttemptAnswer(
                question_number=question.number, option_number=selected.number
            )
        )

    return QuizAttempt(
        quiz_id=quiz.id,
        user_id=user_id,
        correct_count=correct_count,
        question_count=len(quiz.questions),
        answers=answers,
    )


@router.post("/{course_id}/lessons/{lesson_id}/quiz/attempts", status_code=201)
async def submit_attempt(
    course_id: EntityId,
    lesson_id: EntityId,
    data: AttemptInput,
    db: Db,
    user: CurrentUser,
) -> AttemptResult:
    lesson = await available_lesson(db, user.id, course_id, lesson_id, for_write=True)
    if lesson.quiz_id is None:
        raise HTTPException(409, "This lesson has no quiz")
    try:
        quiz = await load_quiz(db, lesson.quiz_id, lock="share")
    except HTTPException as exc:
        # A concurrent quiz deletion also clears the lesson's foreign key.
        if exc.status_code == 404:
            raise HTTPException(409, "This lesson has no quiz") from exc
        raise

    attempt = grade_attempt(quiz, data, user.id)
    db.add(attempt)
    if attempt.passed:
        await mark_completed(db, user.id, lesson)
    await db.commit()
    return AttemptResult.from_attempt(attempt)
