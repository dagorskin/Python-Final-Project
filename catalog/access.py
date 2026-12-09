from fastapi import HTTPException
from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import Course, Enrollment, Lesson, LessonCompletion


async def lock_course_for_study(db: AsyncSession, course_id: int) -> None:
    # Allow concurrent students; keep the lesson order stable until commit.
    course = await db.scalar(
        select(Course.id).where(Course.id == course_id).with_for_update(read=True)
    )
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")


async def available_lesson(
    db: AsyncSession,
    user_id: int,
    course_id: int,
    lesson_id: int,
    *,
    for_write: bool = False,
) -> Lesson:
    if for_write:
        await lock_course_for_study(db, course_id)
    lesson = await db.get(Lesson, (course_id, lesson_id))
    if lesson is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    if await db.get(Enrollment, (user_id, course_id)) is None:
        raise HTTPException(status_code=403, detail="Course enrollment required")

    # A completed lesson stays available even if its position later changes.
    completed = exists().where(
        LessonCompletion.user_id == user_id,
        LessonCompletion.course_id == course_id,
    )
    if await db.scalar(
        select(completed.where(LessonCompletion.lesson_id == lesson_id))
    ):
        return lesson
    earlier_lesson = await db.scalar(
        select(Lesson.id)
        .where(
            Lesson.course_id == course_id,
            Lesson.position < lesson.position,
            ~completed.where(LessonCompletion.lesson_id == Lesson.id),
        )
        .limit(1)
    )
    if earlier_lesson is not None:
        raise HTTPException(
            status_code=403, detail="Complete the previous lessons first"
        )
    return lesson


async def mark_completed(db: AsyncSession, user_id: int, lesson: Lesson) -> None:
    completion = insert(LessonCompletion).values(
        user_id=user_id,
        course_id=lesson.course_id,
        lesson_id=lesson.id,
        title_at_completion=lesson.title,
        content_at_completion=lesson.content,
    )
    # Only a legacy completion can acquire a snapshot on a subsequent confirmation.
    await db.execute(
        completion.on_conflict_do_update(
            index_elements=["user_id", "course_id", "lesson_id"],
            set_={
                "title_at_completion": completion.excluded.title_at_completion,
                "content_at_completion": completion.excluded.content_at_completion,
            },
            where=LessonCompletion.content_at_completion.is_(None),
        )
    )
