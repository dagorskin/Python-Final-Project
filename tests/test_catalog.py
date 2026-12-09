import pytest
from sqlalchemy import delete, insert, select

from models import (
    AttemptAnswer,
    Course,
    Enrollment,
    LessonCompletion,
    Quiz,
    QuizAttempt,
)

COURSES = "/admin/courses"
QUIZZES = "/admin/quizzes"
COURSE = {"title": "Python", "description": "Введение в Python"}
LESSON = {
    "title": "Типы",
    "description": "Описание",
    "content": "Текст урока",
    "position": 1,
}


def quiz_data(correct=(True, False, False), title="Проверка"):
    options = [
        {"answer_text": f"Вариант {i}", "is_correct": key}
        for i, key in enumerate(correct, start=1)
    ]
    return {
        "title": title,
        "questions": [{"prompt": "Выберите ответ", "options": options}],
    }


@pytest.fixture
def create(client, admin_headers, db):
    # Only delete resources created by this test, including on assertion failure.
    courses, quizzes = [], []

    def post(path, data, expected=201):
        response = client.post(path, headers=admin_headers, json=data)
        if response.status_code == 201:
            if path == COURSES:
                courses.append(response.json()["id"])
            elif path == QUIZZES:
                quizzes.append(response.json()["id"])
        assert response.status_code == expected, response.text
        return response.json()

    yield post

    with db.begin() as conn:
        conn.execute(delete(Course).where(Course.id.in_(courses)))
        conn.execute(delete(QuizAttempt).where(QuizAttempt.quiz_id.in_(quizzes)))
        conn.execute(delete(Quiz).where(Quiz.id.in_(quizzes)))


@pytest.fixture
def student_headers(client, account, student):
    response = client.post(
        "/auth/login", json={"login": account["login"], "password": account["password"]}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", COURSES, None),
        ("PUT", f"{COURSES}/2147483647", COURSE),
        ("POST", f"{COURSES}/2147483647/lessons", LESSON),
        ("GET", QUIZZES, None),
        ("DELETE", f"{QUIZZES}/2147483647", None),
    ],
)
def test_admin_access(client, student_headers, method, path, body):
    assert client.request(method, path, json=body).status_code == 401
    assert (
        client.request(method, path, json=body, headers=student_headers).status_code
        == 403
    )


def test_course_and_lesson_crud(client, create, admin_headers):
    course = create(COURSES, COURSE)
    course_url = f"{COURSES}/{course['id']}"
    lessons_url = f"{course_url}/lessons"
    assert course in client.get(COURSES, headers=admin_headers).json()
    assert client.get(course_url, headers=admin_headers).json() == course
    edited = COURSE | {"title": "Основы Python"}
    assert (
        client.put(course_url, headers=admin_headers, json=edited).json()
        == course | edited
    )

    quiz = create(QUIZZES, quiz_data())
    lesson_input = LESSON | {"quiz_id": quiz["id"]}
    lesson = create(lessons_url, lesson_input)
    lesson_url = f"{lessons_url}/{lesson['id']}"
    assert client.get(lessons_url, headers=admin_headers).json() == [lesson]
    assert client.get(lesson_url, headers=admin_headers).json() == lesson
    missing_quiz = lesson_input | {"position": 2, "quiz_id": 2_147_483_647}
    assert (
        client.post(lessons_url, headers=admin_headers, json=missing_quiz).status_code
        == 404
    )
    assert (
        client.post(lessons_url, headers=admin_headers, json=LESSON).status_code == 409
    )
    duplicate_quiz = lesson_input | {"position": 2}
    assert (
        client.post(lessons_url, headers=admin_headers, json=duplicate_quiz).status_code
        == 409
    )

    edited_lesson = lesson_input | {"position": 3, "content": "Новый текст"}
    assert (
        client.put(lesson_url, headers=admin_headers, json=edited_lesson).json()
        == lesson | edited_lesson
    )
    other = create(COURSES, COURSE | {"title": "Другой курс"})
    wrong_course_url = f"{COURSES}/{other['id']}/lessons/{lesson['id']}"
    assert client.get(wrong_course_url, headers=admin_headers).status_code == 404
    assert client.delete(lesson_url, headers=admin_headers).status_code == 204
    assert client.get(lesson_url, headers=admin_headers).status_code == 404
    assert (
        client.get(f"{QUIZZES}/{quiz['id']}", headers=admin_headers).status_code == 200
    )
    assert client.delete(course_url, headers=admin_headers).status_code == 204
    assert client.get(course_url, headers=admin_headers).status_code == 404


@pytest.mark.parametrize("invalid", [True, "2", 2.0, 0, 2_147_483_648])
def test_lesson_rejects_invalid_integers(client, create, admin_headers, invalid):
    course = create(COURSES, COURSE)
    lessons_url = f"{COURSES}/{course['id']}/lessons"
    lesson = create(lessons_url, LESSON | {"quiz_id": None})
    lesson_url = f"{lessons_url}/{lesson['id']}"
    body = LESSON | {"title": "Новый урок", "position": invalid, "quiz_id": invalid}

    for method, path in (("POST", lessons_url), ("PUT", lesson_url)):
        response = client.request(method, path, headers=admin_headers, json=body)
        assert response.status_code == 422, response.text
        locations = {tuple(error["loc"]) for error in response.json()["detail"]}
        assert locations == {("body", "position"), ("body", "quiz_id")}
    assert client.get(lessons_url, headers=admin_headers).json() == [lesson]


def test_quiz_crud_and_validation(client, create, admin_headers):
    for invalid in (
        quiz_data((False, False)),
        quiz_data((True, True)),
        quiz_data((True,)),
        {"title": "Пусто", "questions": []},
    ):
        create(QUIZZES, invalid, expected=422)
    quiz = create(QUIZZES, quiz_data())
    url = f"{QUIZZES}/{quiz['id']}"
    assert any(
        item["id"] == quiz["id"]
        for item in client.get(QUIZZES, headers=admin_headers).json()
    )
    assert client.get(url, headers=admin_headers).json() == quiz
    edited = quiz_data((False, True), title="Два варианта")
    response = client.put(url, headers=admin_headers, json=edited)
    assert response.status_code == 200
    question = response.json()["questions"][0]
    assert question["number"] == 1
    assert [(item["number"], item["is_correct"]) for item in question["options"]] == [
        (1, False),
        (2, True),
    ]
    assert client.get(url, headers=admin_headers).json() == response.json()
    assert client.delete(url, headers=admin_headers).status_code == 204
    assert client.get(url, headers=admin_headers).status_code == 404


def test_catalog_and_quiz_for_enrolled_student(
    client, create, student_headers, student, admin_headers, db
):
    course = create(COURSES, COURSE)
    quiz = create(QUIZZES, quiz_data())
    lessons_url = f"{COURSES}/{course['id']}/lessons"
    last = create(lessons_url, LESSON | {"position": 8, "quiz_id": quiz["id"]})
    first = create(lessons_url, LESSON | {"position": 3})
    assert course in client.get("/courses").json()
    detail = client.get(f"/courses/{course['id']}").json()
    assert detail["lessons"] == [
        {field: lesson[field] for field in ("id", "position", "title", "description")}
        for lesson in (first, last)
    ]

    quiz_url = f"/courses/{course['id']}/lessons/{last['id']}/quiz"
    assert client.get(quiz_url).status_code == 401
    assert client.get(quiz_url, headers=student_headers).status_code == 403
    enrollment = {"course_id": course["id"], "user_id": student["id"]}
    with db.begin() as conn:
        conn.execute(insert(Enrollment).values(**enrollment))
    assert client.get(quiz_url, headers=student_headers).status_code == 403
    with db.begin() as conn:
        conn.execute(
            insert(LessonCompletion).values(**enrollment, lesson_id=first["id"])
        )
    response = client.get(quiz_url, headers=student_headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": quiz["id"],
        "title": quiz["title"],
        "questions": [
            {
                "number": 1,
                "prompt": "Выберите ответ",
                "options": [
                    {"number": i, "answer_text": f"Вариант {i}"} for i in range(1, 4)
                ],
            }
        ],
    }
    with db.begin() as conn:
        conn.execute(
            insert(LessonCompletion).values(**enrollment, lesson_id=last["id"])
        )
    create(lessons_url, LESSON | {"position": 5, "title": "Добавленный урок"})
    assert client.get(quiz_url, headers=student_headers).status_code == 200
    replaced_quiz = LESSON | {"position": last["position"], "quiz_id": None}
    assert (
        client.put(
            f"{lessons_url}/{last['id']}", headers=admin_headers, json=replaced_quiz
        ).status_code
        == 409
    )
    assert (
        client.delete(f"{COURSES}/{course['id']}", headers=admin_headers).status_code
        == 409
    )
    assert (
        client.delete(f"{lessons_url}/{first['id']}", headers=admin_headers).status_code
        == 409
    )


def test_quiz_edit_preserves_recorded_answers(
    client, create, admin_headers, student, db
):
    quiz = create(QUIZZES, quiz_data())
    url = f"{QUIZZES}/{quiz['id']}"
    with db.begin() as conn:
        attempt_id = conn.scalar(
            insert(QuizAttempt)
            .values(
                quiz_id=quiz["id"],
                user_id=student["id"],
                question_count=1,
                correct_count=0,
            )
            .returning(QuizAttempt.id)
        )
        conn.execute(
            insert(AttemptAnswer).values(
                quiz_id=quiz["id"],
                attempt_id=attempt_id,
                question_number=1,
                option_number=3,
            )
        )

    assert client.delete(url, headers=admin_headers).status_code == 409
    remove_used_option = quiz_data((True, False), title="Неудавшееся редактирование")
    assert (
        client.put(url, headers=admin_headers, json=remove_used_option).status_code
        == 409
    )
    assert client.get(url, headers=admin_headers).json() == quiz
    keep_options = quiz_data((False, False, True), title="Обновление ключа")
    assert client.put(url, headers=admin_headers, json=keep_options).status_code == 200
    with db.connect() as conn:
        score = conn.scalar(
            select(QuizAttempt.correct_count).where(
                QuizAttempt.quiz_id == quiz["id"], QuizAttempt.id == attempt_id
            )
        )
    assert score == 0
