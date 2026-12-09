from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from auth.routes import require_admin
from database import Db
from models import AnswerOption, Question, Quiz, QuizAttempt

from .quiz_schemas import QuizInput, QuizSummary, QuizView
from .schemas import EntityId

router = APIRouter(
    prefix="/admin/quizzes", tags=["admin"], dependencies=[Depends(require_admin)]
)


async def load_quiz(
    db: Db,
    quiz_id: int,
    *,
    owner_id: int | None = None,
    lock: Literal["share", "update"] | None = None,
) -> Quiz:
    query = (
        select(Quiz)
        .where(Quiz.id == quiz_id, Quiz.owner_id == owner_id)
        .options(selectinload(Quiz.questions).selectinload(Question.options))
    )
    if lock:
        query = query.with_for_update(read=lock == "share")
    quiz = await db.scalar(query)
    if quiz is None:
        raise HTTPException(404, "Quiz not found")
    return quiz


def set_content(quiz: Quiz, data: QuizInput) -> None:
    # Existing answers refer to questions and options by their numbers.
    existing_questions = {q.number: q for q in quiz.questions}
    questions = []
    for number, source in enumerate(data.questions, start=1):
        question = existing_questions.get(number) or Question(number=number)
        question.prompt = source.prompt
        existing_options = {o.number: o for o in question.options}
        options = []
        for option_number, item in enumerate(source.options, start=1):
            option = existing_options.get(option_number) or AnswerOption(
                number=option_number
            )
            option.answer_text = item.answer_text
            option.is_correct = item.is_correct
            options.append(option)
        question.options = options
        questions.append(question)
    quiz.title = data.title
    quiz.questions = questions


@router.get("", response_model=list[QuizSummary])
async def list_quizzes(db: Db) -> list[Quiz]:
    query = select(Quiz).where(Quiz.owner_id.is_(None)).order_by(Quiz.id)
    return list(await db.scalars(query))


@router.post("", response_model=QuizView, status_code=201)
async def create_quiz(data: QuizInput, db: Db) -> Quiz:
    quiz = Quiz()
    set_content(quiz, data)
    db.add(quiz)
    await db.commit()
    return quiz


@router.get("/{quiz_id}", response_model=QuizView)
async def get_quiz(quiz_id: EntityId, db: Db) -> Quiz:
    return await load_quiz(db, quiz_id)


@router.put("/{quiz_id}", response_model=QuizView)
async def update_quiz(quiz_id: EntityId, data: QuizInput, db: Db) -> Quiz:
    quiz = await load_quiz(db, quiz_id, lock="update")
    # Clear the previous key before a different option becomes correct.
    for question in quiz.questions:
        for option in question.options:
            option.is_correct = False
    await db.flush()
    set_content(quiz, data)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if exc.orig.sqlstate == "23503":
            raise HTTPException(
                409, "Cannot remove an option used in a submitted answer"
            ) from exc
        raise
    return quiz


@router.delete("/{quiz_id}", status_code=204)
async def delete_quiz(quiz_id: EntityId, db: Db) -> Response:
    quiz = await db.scalar(
        select(Quiz)
        .where(Quiz.id == quiz_id, Quiz.owner_id.is_(None))
        .with_for_update()
    )
    if quiz is None:
        raise HTTPException(404, "Quiz not found")
    has_attempts = select(QuizAttempt.id).where(QuizAttempt.quiz_id == quiz_id).exists()
    if await db.scalar(select(has_attempts)):
        raise HTTPException(409, "Cannot delete a quiz with submitted attempts")
    await db.delete(quiz)
    await db.commit()
    return Response(status_code=204)
