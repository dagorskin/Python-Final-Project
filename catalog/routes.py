from collections.abc import Sequence

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from auth.routes import CurrentUser
from database import Db
from models import Course, Enrollment, Lesson, Quiz

from .access import available_lesson, lock_course_for_study, mark_completed
from .admin_quizzes import load_quiz
from .quiz_schemas import QuizPreview
from .schemas import CourseOutline, CourseView, EnrollmentView, EntityId, LessonView

router = APIRouter(prefix="/courses")


@router.get("", response_model=list[CourseView], tags=["catalog"])
async def list_courses(db: Db) -> Sequence[Course]:
    return (await db.scalars(select(Course).order_by(Course.id))).all()


@router.get("/{course_id}", response_model=CourseOutline, tags=["catalog"])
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


@router.post(
    "/{course_id}/enroll",
    tags=["student"],
    response_model=EnrollmentView,
    status_code=201,
    responses={200: {"model": EnrollmentView, "description": "Already enrolled"}},
)
async def enroll(
    course_id: EntityId, db: Db, user: CurrentUser, response: Response
) -> EnrollmentView:
    await lock_course_for_study(db, course_id)
    created = await db.scalar(
        insert(Enrollment)
        .values(user_id=user.id, course_id=course_id)
        .on_conflict_do_nothing(index_elements=["user_id", "course_id"])
        .returning(Enrollment.course_id)
    )
    await db.commit()
    if created is None:
        response.status_code = 200
    return EnrollmentView(course_id=course_id)


@router.get(
    "/{course_id}/lessons/{lesson_id}", response_model=LessonView, tags=["student"]
)
async def get_lesson(
    course_id: EntityId, lesson_id: EntityId, db: Db, user: CurrentUser
) -> Lesson:
    return await available_lesson(db, user.id, course_id, lesson_id)


@router.post(
    "/{course_id}/lessons/{lesson_id}/complete", status_code=204, tags=["student"]
)
async def complete_lesson(
    course_id: EntityId, lesson_id: EntityId, db: Db, user: CurrentUser
) -> Response:
    lesson = await available_lesson(db, user.id, course_id, lesson_id, for_write=True)
    if lesson.quiz_id is not None:
        raise HTTPException(
            status_code=409, detail="Pass the quiz to complete this lesson"
        )
    await mark_completed(db, user.id, lesson)
    await db.commit()
    return Response(status_code=204)


@router.get(
    "/{course_id}/lessons/{lesson_id}/quiz",
    response_model=QuizPreview,
    tags=["student"],
)
async def get_lesson_quiz(
    course_id: EntityId,
    lesson_id: EntityId,
    db: Db,
    user: CurrentUser,
) -> Quiz:
    lesson = await available_lesson(db, user.id, course_id, lesson_id)
    if lesson.quiz_id is None:
        raise HTTPException(status_code=404, detail="This lesson has no quiz")
    return await load_quiz(db, lesson.quiz_id)
