from collections.abc import Sequence

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from auth.routes import require_admin
from database import Db
from models import Course, Enrollment, Lesson, LessonCompletion, Quiz, QuizAttempt

from .schemas import CourseInput, CourseView, EntityId, LessonInput, LessonView

router = APIRouter(
    prefix="/admin/courses", tags=["admin"], dependencies=[Depends(require_admin)]
)


async def course_or_404(
    db: AsyncSession, course_id: int, *, lock: bool = False
) -> Course:
    course = await db.get(Course, course_id, with_for_update=lock)
    if course is None:
        raise HTTPException(404, "Course not found")
    return course


async def lesson_or_404(
    db: AsyncSession, course_id: int, lesson_id: int, *, lock: bool = False
) -> Lesson:
    lesson = await db.get(Lesson, (course_id, lesson_id), with_for_update=lock)
    if lesson is None:
        raise HTTPException(404, "Lesson not found")
    return lesson


async def lesson_for_edit(
    db: AsyncSession, course_id: int, lesson_id: int, new_quiz_id: int | None = None
) -> Lesson:
    await course_or_404(db, course_id, lock=True)
    old_quiz_id = (
        select(Lesson.quiz_id)
        .where(Lesson.course_id == course_id, Lesson.id == lesson_id)
        .scalar_subquery()
    )
    # Lock quizzes before the lesson, in the same order as quiz deletion.
    quiz_ids = await db.scalars(
        select(Quiz.id)
        .where(
            Quiz.owner_id.is_(None), or_(Quiz.id == old_quiz_id, Quiz.id == new_quiz_id)
        )
        .order_by(Quiz.id)
        .with_for_update()
    )
    if new_quiz_id is not None and new_quiz_id not in quiz_ids:
        raise HTTPException(404, "Quiz not found")
    return await lesson_or_404(db, course_id, lesson_id, lock=True)


async def protect_lesson_history(db: AsyncSession, lesson: Lesson) -> None:
    completed = exists().where(
        LessonCompletion.course_id == lesson.course_id,
        LessonCompletion.lesson_id == lesson.id,
    )
    attempted = exists().where(QuizAttempt.quiz_id == lesson.quiz_id)
    if await db.scalar(select(or_(completed, attempted))):
        raise HTTPException(409, "This lesson already has student activity")


async def save_lesson(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        constraint = exc.orig.diag.constraint_name
        if constraint == "uq_lessons_course_id_position":
            raise HTTPException(
                409, "Lesson position is already used in this course"
            ) from exc
        if constraint == "uq_lessons_quiz_id":
            raise HTTPException(
                409, "Quiz is already assigned to another lesson"
            ) from exc
        if constraint == "fk_lessons_quiz_id_quizzes":
            raise HTTPException(404, "Quiz not found") from exc
        raise


@router.get("", response_model=list[CourseView])
async def list_courses(db: Db) -> Sequence[Course]:
    return (await db.scalars(select(Course).order_by(Course.id))).all()


@router.post("", response_model=CourseView, status_code=201)
async def create_course(data: CourseInput, db: Db) -> Course:
    course = Course(**data.model_dump())
    db.add(course)
    await db.commit()
    return course


@router.get("/{course_id}", response_model=CourseView)
async def read_course(course_id: EntityId, db: Db) -> Course:
    return await course_or_404(db, course_id)


@router.put("/{course_id}", response_model=CourseView)
async def replace_course(course_id: EntityId, data: CourseInput, db: Db) -> Course:
    course = await course_or_404(db, course_id, lock=True)
    course.title, course.description = data.title, data.description
    await db.commit()
    return course


@router.delete("/{course_id}", status_code=204)
async def delete_course(course_id: EntityId, db: Db) -> Response:
    course = await course_or_404(db, course_id, lock=True)
    if await db.scalar(select(exists().where(Enrollment.course_id == course.id))):
        raise HTTPException(409, "This course already has enrolled students")
    await db.delete(course)
    await db.commit()
    return Response(status_code=204)


@router.get("/{course_id}/lessons", response_model=list[LessonView])
async def list_lessons(course_id: EntityId, db: Db) -> Sequence[Lesson]:
    await course_or_404(db, course_id)
    query = (
        select(Lesson).where(Lesson.course_id == course_id).order_by(Lesson.position)
    )
    return (await db.scalars(query)).all()


@router.post("/{course_id}/lessons", response_model=LessonView, status_code=201)
async def create_lesson(course_id: EntityId, data: LessonInput, db: Db) -> Lesson:
    await course_or_404(db, course_id, lock=True)
    if data.quiz_id is not None:
        quiz_id = await db.scalar(
            select(Quiz.id)
            .where(Quiz.id == data.quiz_id, Quiz.owner_id.is_(None))
            .with_for_update(read=True)
        )
        if quiz_id is None:
            raise HTTPException(404, "Quiz not found")
    lesson = Lesson(course_id=course_id, **data.model_dump())
    db.add(lesson)
    await save_lesson(db)
    return lesson


@router.get("/{course_id}/lessons/{lesson_id}", response_model=LessonView)
async def read_lesson(course_id: EntityId, lesson_id: EntityId, db: Db) -> Lesson:
    return await lesson_or_404(db, course_id, lesson_id)


@router.put("/{course_id}/lessons/{lesson_id}", response_model=LessonView)
async def replace_lesson(
    course_id: EntityId, lesson_id: EntityId, data: LessonInput, db: Db
) -> Lesson:
    lesson = await lesson_for_edit(db, course_id, lesson_id, data.quiz_id)
    if lesson.quiz_id != data.quiz_id:
        await protect_lesson_history(db, lesson)
    for field, value in data.model_dump().items():
        setattr(lesson, field, value)
    await save_lesson(db)
    return lesson


@router.delete("/{course_id}/lessons/{lesson_id}", status_code=204)
async def delete_lesson(course_id: EntityId, lesson_id: EntityId, db: Db) -> Response:
    lesson = await lesson_for_edit(db, course_id, lesson_id)
    await protect_lesson_history(db, lesson)
    await db.delete(lesson)
    await db.commit()
    return Response(status_code=204)
