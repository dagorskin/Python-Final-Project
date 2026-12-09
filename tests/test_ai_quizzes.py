from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select, update

from catalog.quiz_schemas import QuizInput
from models import Course, LessonCompletion, Quiz, QuizAttempt


@pytest.fixture
def create_course(client, admin_headers, db):
    ids = []

    def create(*titles):
        response = client.post(
            "/admin/courses",
            headers=admin_headers,
            json={"title": "Python", "description": "Практический курс"},
        )
        assert response.status_code == 201, response.text
        course_id = response.json()["id"]
        ids.append(course_id)
        lessons = []
        for position, title in enumerate(titles, 1):
            response = client.post(
                f"/admin/courses/{course_id}/lessons",
                headers=admin_headers,
                json={
                    "title": title,
                    "content": f"Материал: {title}",
                    "description": "Аннотация",
                    "position": position,
                },
            )
            assert response.status_code == 201, response.text
            lessons.append(response.json())
        return course_id, lessons

    yield create
    with db.begin() as conn:
        conn.execute(delete(Course).where(Course.id.in_(ids)))


@pytest.fixture
def new_student(client, account_factory):
    def register():
        account = account_factory()
        assert client.post("/auth/register", json=account).status_code == 201
        credentials = {key: account[key] for key in ("login", "password")}
        response = client.post("/auth/login", json=credentials)
        assert response.status_code == 200
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return register


def complete(client, headers, course_id, lessons):
    base = f"/courses/{course_id}"
    assert client.post(f"{base}/enroll", headers=headers).status_code == 201
    for lesson in lessons:
        path = f"{base}/lessons/{lesson['id']}/complete"
        assert client.post(path, headers=headers).status_code == 204


@pytest.fixture
def studied_course(client, new_student, create_course):
    headers = new_student()
    course_id, lessons = create_course("Списки", "Словари")
    complete(client, headers, course_id, lessons[:1])
    return headers, course_id, lessons


@pytest.fixture
def generator(monkeypatch):
    def output(materials, question_count):
        options = [
            {"answer_text": "Да", "is_correct": True},
            {"answer_text": "Нет", "is_correct": False},
        ]
        return QuizInput.model_validate(
            {
                "title": "Повторение",
                "questions": [
                    {"prompt": f"Вопрос {number}", "options": options}
                    for number in range(1, question_count + 1)
                ],
            }
        )

    mock = AsyncMock(spec=output, side_effect=output)
    monkeypatch.setattr("catalog.ai_quizzes.generate_quiz", mock)
    return mock


def test_generation_requires_enrollment_and_completion(
    client, create_course, new_student, generator
):
    course_id, _ = create_course("Циклы")
    path = f"/courses/{course_id}/ai-quizzes"
    headers = new_student()
    assert client.post(path, json={}).status_code == 401
    assert client.post(path, headers=headers, json={}).status_code == 403
    assert (
        client.post(
            "/courses/2147483647/ai-quizzes", headers=headers, json={}
        ).status_code
        == 404
    )
    complete(client, headers, course_id, [])
    assert client.post(path, headers=headers, json={}).status_code == 409
    for count in (0, 11):
        assert (
            client.post(
                path, headers=headers, json={"question_count": count}
            ).status_code
            == 422
        )
    generator.assert_not_awaited()


def test_only_personal_completed_material_is_used_and_graded(
    client, studied_course, new_student, create_course, generator
):
    headers, course_id, lessons = studied_course
    other = new_student()
    complete(client, other, course_id, lessons)
    other_course, extra = create_course("Декораторы")
    complete(client, headers, other_course, extra)
    before = client.get("/me/courses", headers=headers).json()

    response = client.post(
        f"/courses/{course_id}/ai-quizzes", headers=headers, json={"question_count": 2}
    )
    assert response.status_code == 201, response.text
    generator.assert_awaited_once_with(
        [{"title": lessons[0]["title"], "content": lessons[0]["content"]}], 2
    )
    quiz = response.json()
    assert len(quiz["questions"]) == 2
    assert all(
        set(option) == {"number", "answer_text"}
        for question in quiz["questions"]
        for option in question["options"]
    )
    path = f"/me/ai-quizzes/{quiz['id']}"
    assert client.get(path, headers=headers).json() == quiz
    assert client.get(path).status_code == 401
    assert client.get(path, headers=other).status_code == 404
    answers = {"answers": [{"question_number": n, "option_number": 1} for n in (1, 2)]}
    assert (
        client.post(f"{path}/attempts", headers=other, json=answers).status_code == 404
    )
    assert (
        client.post(
            f"{path}/attempts", headers=headers, json={"answers": []}
        ).status_code
        == 422
    )
    attempt = client.post(f"{path}/attempts", headers=headers, json=answers)
    assert attempt.status_code == 201, attempt.text
    result = attempt.json()
    assert result["quiz_id"] == quiz["id"] and result["passed"]
    assert (
        result["correct_count"],
        result["question_count"],
        result["score_percent"],
    ) == (2, 2, 100)
    assert client.get("/me/courses", headers=headers).json() == before


def test_personal_quiz_is_separate_from_admin_material(
    client, studied_course, generator, admin_headers
):
    headers, course_id, lessons = studied_course
    response = client.post(f"/courses/{course_id}/ai-quizzes", headers=headers, json={})
    assert response.status_code == 201, response.text
    quiz = response.json()
    assert len(quiz["questions"]) == 5
    quiz_id = quiz["id"]
    catalog = client.get("/admin/quizzes", headers=admin_headers).json()
    assert all(q["id"] != quiz_id for q in catalog)
    assert (
        client.get(f"/admin/quizzes/{quiz_id}", headers=admin_headers).status_code
        == 404
    )
    assert (
        client.delete(f"/admin/quizzes/{quiz_id}", headers=admin_headers).status_code
        == 404
    )
    lesson = {
        "title": "Новый урок",
        "description": "Описание",
        "content": "Текст",
        "position": 3,
        "quiz_id": quiz_id,
    }
    path = f"/admin/courses/{course_id}/lessons"
    assert client.post(path, headers=admin_headers, json=lesson).status_code == 404
    assert (
        client.put(
            f"{path}/{lessons[1]['id']}", headers=admin_headers, json=lesson
        ).status_code
        == 404
    )


def test_provider_failure_creates_no_quiz(client, studied_course, generator, db):
    headers, course_id, _ = studied_course
    generator.side_effect = HTTPException(502, "Invalid AI provider response")
    response = client.post(f"/courses/{course_id}/ai-quizzes", headers=headers, json={})
    assert response.status_code == 502
    generator.assert_awaited_once()
    with db.connect() as conn:
        assert conn.scalar(select(Quiz.id).where(Quiz.course_id == course_id)) is None


def edit_lesson(client, admin_headers, course_id, lesson, **changes):
    data = {
        key: lesson[key]
        for key in ("title", "description", "content", "position", "quiz_id")
    }
    path = f"/admin/courses/{course_id}/lessons/{lesson['id']}"
    response = client.put(path, headers=admin_headers, json=data | changes)
    assert response.status_code == 200, response.text
    return response.json()


def assert_quiz_uses_lesson(client, headers, course_id, generator, lesson):
    response = client.post(
        f"/courses/{course_id}/ai-quizzes", headers=headers, json={"question_count": 1}
    )
    assert response.status_code == 201, response.text
    generator.assert_awaited_with(
        [{"title": lesson["title"], "content": lesson["content"]}], 1
    )


def test_repeated_completion_keeps_each_students_lesson_text(
    client, admin_headers, studied_course, new_student, generator
):
    first_student, course_id, lessons = studied_course
    original = lessons[0]
    revised = edit_lesson(
        client,
        admin_headers,
        course_id,
        original,
        title="Кортежи",
        content="Кортежи неизменяемы.",
    )
    path = f"/courses/{course_id}/lessons/{original['id']}/complete"
    assert client.post(path, headers=first_student).status_code == 204
    second_student = new_student()
    complete(client, second_student, course_id, [revised])

    assert_quiz_uses_lesson(client, first_student, course_id, generator, original)
    assert_quiz_uses_lesson(client, second_student, course_id, generator, revised)


def test_legacy_completion_keeps_progress_and_waits_for_confirmation(
    client, admin_headers, studied_course, generator, db
):
    student, course_id, lessons = studied_course
    lesson = lessons[0]
    # Reproduce a completion created before the snapshot columns existed.
    with db.begin() as conn:
        original_date = conn.scalar(
            update(LessonCompletion)
            .where(LessonCompletion.course_id == course_id)
            .values(title_at_completion=None, content_at_completion=None)
            .returning(LessonCompletion.completed_at)
        )
    revised = edit_lesson(
        client, admin_headers, course_id, lesson, title="Кортежи", content="Новая тема"
    )
    base = f"/courses/{course_id}"
    progress = client.get("/me/courses", headers=student).json()
    assert progress[0]["completed_lessons"] == 1
    assert (
        client.post(f"{base}/ai-quizzes", headers=student, json={}).status_code == 409
    )
    generator.assert_not_awaited()

    path = f"{base}/lessons/{lesson['id']}/complete"
    assert client.post(path, headers=student).status_code == 204
    assert_quiz_uses_lesson(client, student, course_id, generator, revised)
    assert client.get("/me/courses", headers=student).json() == progress
    with db.connect() as conn:
        assert (
            conn.scalar(
                select(LessonCompletion.completed_at).where(
                    LessonCompletion.course_id == course_id
                )
            )
            == original_date
        )


@pytest.fixture
def lesson_quiz(client, admin_headers, db):
    options = [
        {"answer_text": "int", "is_correct": True},
        {"answer_text": "str", "is_correct": False},
    ]
    data = {
        "title": "Типы",
        "questions": [{"prompt": "Какой тип у 1?", "options": options}],
    }
    response = client.post("/admin/quizzes", headers=admin_headers, json=data)
    assert response.status_code == 201, response.text
    quiz_id = response.json()["id"]
    yield quiz_id
    with db.begin() as conn:
        conn.execute(delete(QuizAttempt).where(QuizAttempt.quiz_id == quiz_id))
        conn.execute(delete(Quiz).where(Quiz.id == quiz_id))


def test_quiz_lesson_material_is_saved_on_first_passing_attempt(
    client, admin_headers, create_course, new_student, lesson_quiz, generator
):
    course_id, (lesson,) = create_course("Типы")
    lesson = edit_lesson(client, admin_headers, course_id, lesson, quiz_id=lesson_quiz)
    student = new_student()
    complete(client, student, course_id, [])
    base = f"/courses/{course_id}"
    attempts = f"{base}/lessons/{lesson['id']}/quiz/attempts"
    wrong = {"answers": [{"question_number": 1, "option_number": 2}]}
    correct = {"answers": [{"question_number": 1, "option_number": 1}]}

    response = client.post(attempts, headers=student, json=wrong)
    assert response.status_code == 201 and response.json()["passed"] is False
    assert (
        client.post(f"{base}/ai-quizzes", headers=student, json={}).status_code == 409
    )
    generator.assert_not_awaited()

    passed_version = edit_lesson(
        client,
        admin_headers,
        course_id,
        lesson,
        title="Целые числа",
        content="У числа 1 тип int.",
    )
    response = client.post(attempts, headers=student, json=correct)
    assert response.status_code == 201 and response.json()["passed"] is True
    revised = edit_lesson(
        client,
        admin_headers,
        course_id,
        passed_version,
        title="Строки",
        content="У текста тип str.",
    )
    second_student = new_student()
    complete(client, second_student, course_id, [])
    for headers in (student, second_student):
        response = client.post(attempts, headers=headers, json=correct)
        assert response.status_code == 201 and response.json()["passed"] is True

    assert_quiz_uses_lesson(client, student, course_id, generator, passed_version)
    assert_quiz_uses_lesson(client, second_student, course_id, generator, revised)
