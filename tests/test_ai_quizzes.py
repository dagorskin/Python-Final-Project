from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select

from catalog.quiz_schemas import QuizInput
from models import Course, Quiz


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
