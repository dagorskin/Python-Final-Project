from typing import Annotated

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from auth.routes import CurrentUser
from database import Db
from models import Course, Enrollment, LessonCompletion, Quiz

from .admin_quizzes import load_quiz, set_content
from .ai_provider import generate_quiz
from .attempts import AttemptInput, AttemptResult, grade_attempt
from .quiz_schemas import QuizPreview
from .schemas import EntityId

router = APIRouter(tags=["student"])


class GenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_count: int = Field(default=5, ge=1, le=10, strict=True)


@router.post(
    "/courses/{course_id}/ai-quizzes", status_code=201, response_model=QuizPreview
)
async def create_personal_quiz(
    course_id: EntityId,
    db: Db,
    user: CurrentUser,
    data: Annotated[GenerationRequest, Body(default_factory=GenerationRequest)],
) -> Quiz:
    user_id = user.id
    if await db.get(Course, course_id) is None:
        raise HTTPException(404, "Course not found")
    if await db.get(Enrollment, (user_id, course_id)) is None:
        raise HTTPException(403, "Course enrollment required")

    lessons = await db.execute(
        select(
            LessonCompletion.title_at_completion,
            func.left(LessonCompletion.content_at_completion, 4000),
        )
        .where(
            LessonCompletion.user_id == user_id,
            LessonCompletion.course_id == course_id,
            LessonCompletion.content_at_completion.is_not(None),
        )
        .order_by(
            LessonCompletion.completed_at.desc(), LessonCompletion.lesson_id.desc()
        )
        .limit(10)
    )
    materials = [{"title": title, "content": content} for title, content in lessons]
    if not materials:
        raise HTTPException(
            409, "Complete or reconfirm a lesson before generating a personal quiz"
        )
    # Release the database connection while the model is generating questions.
    await db.commit()
    generated = await generate_quiz(materials, data.question_count)

    enrollment = await db.get(
        Enrollment, (user_id, course_id), with_for_update={"read": True}
    )
    if enrollment is None:
        raise HTTPException(403, "Course enrollment required")
    quiz = Quiz(owner_id=user_id, course_id=course_id)
    set_content(quiz, generated)
    db.add(quiz)
    await db.commit()
    return quiz


@router.get("/me/ai-quizzes/{quiz_id}", response_model=QuizPreview)
async def get_personal_quiz(quiz_id: EntityId, db: Db, user: CurrentUser) -> Quiz:
    return await load_quiz(db, quiz_id, owner_id=user.id)


@router.post("/me/ai-quizzes/{quiz_id}/attempts", status_code=201)
async def submit_personal_quiz(
    quiz_id: EntityId, data: AttemptInput, db: Db, user: CurrentUser
) -> AttemptResult:
    quiz = await load_quiz(db, quiz_id, owner_id=user.id, lock="share")
    attempt = grade_attempt(quiz, data, user.id)
    db.add(attempt)
    await db.commit()
    return AttemptResult.from_attempt(attempt)
