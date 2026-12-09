from typing import Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from .schemas import NonEmptyText, Title


class QuizInputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OptionInput(QuizInputModel):
    answer_text: NonEmptyText
    is_correct: StrictBool


class QuestionInput(QuizInputModel):
    prompt: NonEmptyText
    options: list[OptionInput] = Field(min_length=2)

    @model_validator(mode="after")
    def validate_options(self) -> Self:
        if sum(option.is_correct for option in self.options) != 1:
            raise ValueError("Each question must have exactly one correct option")
        texts = {option.answer_text.strip() for option in self.options}
        if len(texts) != len(self.options):
            raise ValueError("Answer options within a question must have distinct text")
        return self


class QuizInput(QuizInputModel):
    title: Title
    questions: list[QuestionInput] = Field(min_length=1)


class OptionPreview(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    number: int
    answer_text: str


class OptionView(OptionPreview):
    is_correct: bool


class QuestionPreview(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    number: int
    prompt: str
    options: list[OptionPreview]


class QuestionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    number: int
    prompt: str
    options: list[OptionView]


class QuizSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str


class QuizPreview(QuizSummary):
    questions: list[QuestionPreview]


class QuizView(QuizSummary):
    questions: list[QuestionView]
