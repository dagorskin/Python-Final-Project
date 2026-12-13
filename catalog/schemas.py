from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from models.identifiers import EntityId


def require_text(value: str) -> str:
    if not value.strip():
        raise ValueError("Text cannot be blank")
    return value


Title = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]+$"
    ),
]
NonEmptyText = Annotated[
    str, StringConstraints(pattern=r"^[^\x00]+$"), AfterValidator(require_text)
]


class CourseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    description: NonEmptyText


class CourseView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str


class LessonInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: Title
    description: NonEmptyText
    position: EntityId
    content: NonEmptyText
    quiz_id: EntityId | None = None


class LessonSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    position: int


class LessonView(LessonSummary):
    course_id: int
    content: str
    quiz_id: int | None


class CourseOutline(CourseView):
    lessons: list[LessonSummary]


class EnrollmentView(BaseModel):
    course_id: int
