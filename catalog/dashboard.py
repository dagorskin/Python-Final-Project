from fastapi import APIRouter
from pydantic import BaseModel, Field, computed_field
from sqlalchemy import Numeric, and_, cast, func, select
from sqlalchemy.orm import aliased
from sqlalchemy.sql import Subquery

from auth.routes import CurrentUser, Db
from models import Course, Enrollment, Lesson, LessonCompletion, QuizAttempt

router = APIRouter(tags=["student"])


class QuizGrade(BaseModel):
    lesson_id: int
    quiz_id: int
    attempt_count: int = 0
    best_score_percent: float | None = None
    best_correct_count: int | None = None
    best_question_count: int | None = None
    passed: bool = False


class CourseProgress(BaseModel):
    course_id: int
    title: str
    total_lessons: int = 0
    completed_lessons: int = 0
    next_lesson_id: int | None = None
    grades: list[QuizGrade] = Field(default_factory=list)

    @computed_field
    @property
    def progress_percent(self) -> float:
        if self.total_lessons == 0:
            return 0.0
        return round(100 * self.completed_lessons / self.total_lessons, 2)


def ranked_attempts(user_id: int) -> Subquery:
    # 24 decimal places distinguish ratios of any two PostgreSQL integer counts.
    score = (
        cast(QuizAttempt.correct_count, Numeric(38, 24)) / QuizAttempt.question_count
    )
    return (
        select(
            QuizAttempt,
            func.count().over(partition_by=QuizAttempt.quiz_id).label("attempt_count"),
            func.row_number()
            .over(
                partition_by=QuizAttempt.quiz_id,
                order_by=(score.desc(), QuizAttempt.id),
            )
            .label("rank"),
        )
        .where(QuizAttempt.user_id == user_id)
        .subquery()
    )


@router.get("/me/courses", response_model=list[CourseProgress])
async def my_courses(db: Db, user: CurrentUser) -> list[CourseProgress]:
    ranked = ranked_attempts(user.id)
    best = aliased(QuizAttempt, ranked)
    completed = (
        select(LessonCompletion.lesson_id)
        .where(
            LessonCompletion.course_id == Lesson.course_id,
            LessonCompletion.lesson_id == Lesson.id,
            LessonCompletion.user_id == user.id,
        )
        .exists()
    )
    statement = (
        select(
            Course.id,
            Course.title,
            Lesson.id,
            Lesson.quiz_id,
            completed,
            best,
            ranked.c.attempt_count,
        )
        .select_from(Enrollment)
        .join(Enrollment.course)
        .outerjoin(Course.lessons)
        .outerjoin(ranked, and_(ranked.c.quiz_id == Lesson.quiz_id, ranked.c.rank == 1))
        .where(Enrollment.user_id == user.id)
        .order_by(Course.id, Lesson.position)
    )
    courses: dict[int, CourseProgress] = {}
    rows = await db.execute(statement)
    for course_id, title, lesson_id, quiz_id, done, attempt, count in rows:
        if course_id not in courses:
            courses[course_id] = CourseProgress(course_id=course_id, title=title)
        course = courses[course_id]
        if lesson_id is None:  # An enrolled course may still have no lessons.
            continue
        course.total_lessons += 1
        if done:
            course.completed_lessons += 1
        elif course.next_lesson_id is None:
            course.next_lesson_id = lesson_id
        if quiz_id is not None:
            grade = QuizGrade(lesson_id=lesson_id, quiz_id=quiz_id)
            if attempt is not None:
                grade.attempt_count = count
                grade.best_score_percent = attempt.score_percent
                grade.best_correct_count = attempt.correct_count
                grade.best_question_count = attempt.question_count
                grade.passed = attempt.passed
            course.grades.append(grade)
    return list(courses.values())
