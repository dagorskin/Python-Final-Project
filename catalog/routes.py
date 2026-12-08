from collections.abc import Sequence

from fastapi import APIRouter, HTTPException
from sqlalchemy import exists, select
from sqlalchemy.orm import selectinload

from auth.routes import CurrentUser, Db
from models import Course, Enrollment, Lesson, LessonCompletion, Quiz

from .admin_quizzes import load_quiz
from .quiz_schemas import QuizPreview
from .schemas import CourseOutline, CourseView, EntityId

router = APIRouter(prefix="/courses", tags=["catalog"])


@router.get("", response_model=list[CourseView])
async def list_courses(db: Db) -> Sequence[Course]:
    return (await db.scalars(select(Course).order_by(Course.id))).all()


@router.get("/{course_id}", response_model=CourseOutline)
async def get_course(course_id: EntityId, db: Db) -> Course:
    course = await db.get(
        Course,
        course_id,
        options=[
            selectinload(Course.lessons).load_only(
                Lesson.id, Lesson.position, Lesson.title, Lesson.description
            )
        ],
    )
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return course


@router.get("/{course_id}/lessons/{lesson_id}/quiz", response_model=QuizPreview)
async def get_lesson_quiz(
    course_id: EntityId,
    lesson_id: EntityId,
    db: Db,
    user: CurrentUser,
) -> Quiz:
    lesson = await db.get(Lesson, (course_id, lesson_id))
    if lesson is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    if await db.get(Enrollment, (user.id, course_id)) is None:
        raise HTTPException(status_code=403, detail="Course enrollment required")

    # A completed lesson stays available if the course order changes later.
    if await db.get(LessonCompletion, (user.id, course_id, lesson_id)) is None:
        completed = exists().where(
            LessonCompletion.user_id == user.id,
            LessonCompletion.course_id == course_id,
            LessonCompletion.lesson_id == Lesson.id,
        )
        earlier_lesson = await db.scalar(
            select(Lesson.id)
            .where(
                Lesson.course_id == course_id,
                Lesson.position < lesson.position,
                ~completed,
            )
            .limit(1)
        )
        if earlier_lesson is not None:
            raise HTTPException(
                status_code=403, detail="Complete the previous lessons first"
            )

    if lesson.quiz_id is None:
        raise HTTPException(status_code=404, detail="This lesson has no quiz")
    return await load_quiz(db, lesson.quiz_id)
