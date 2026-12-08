import pytest
from sqlalchemy import delete

from models import Course, Quiz, QuizAttempt


@pytest.fixture
def admin_create(client, admin_headers, db):
    courses, quizzes = [], []

    def create(path, data):
        response = client.post(path, headers=admin_headers, json=data)
        assert response.status_code == 201, response.text
        item = response.json()
        if path == "/admin/courses":
            courses.append(item["id"])
        elif path == "/admin/quizzes":
            quizzes.append(item["id"])
        return item

    yield create
    with db.begin() as conn:
        conn.execute(delete(Course).where(Course.id.in_(courses)))
        conn.execute(delete(QuizAttempt).where(QuizAttempt.quiz_id.in_(quizzes)))
        conn.execute(delete(Quiz).where(Quiz.id.in_(quizzes)))


@pytest.fixture
def course(admin_create):
    return admin_create("/admin/courses", {"title": "Python", "description": "Основы"})


def quiz_data(question_count):
    options = [
        {"answer_text": "Да", "is_correct": True},
        {"answer_text": "Нет", "is_correct": False},
    ]
    questions = [
        {"prompt": f"Вопрос {n}", "options": options if n % 2 else options[::-1]}
        for n in range(1, question_count + 1)
    ]
    questions[0]["options"] = [*options, {"answer_text": "Иногда", "is_correct": False}]
    return {"title": "Проверка", "questions": questions}


@pytest.fixture
def lessons(course, admin_create):
    quiz = admin_create("/admin/quizzes", quiz_data(10))
    path = f"/admin/courses/{course['id']}/lessons"
    data = {"description": "Основы Python", "content": "Материал урока"}
    last = admin_create(
        path, data | {"position": 8, "title": "Практика", "quiz_id": quiz["id"]}
    )
    first = admin_create(path, data | {"position": 3, "title": "Теория"})
    return first, last


def login(client, account):
    credentials = {"login": account["login"], "password": account["password"]}
    response = client.post("/auth/login", json=credentials)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def headers(client, student, account):
    return login(client, account)


def dashboard(client, headers):
    response = client.get("/me/courses", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def answers(correct_count, question_count=10):
    submission = []
    for n in range(1, question_count + 1):
        correct_option, wrong_option = (1, 2) if n % 2 else (2, 1)
        option = correct_option if n <= correct_count else wrong_option
        submission.append({"question_number": n, "option_number": option})
    return submission


def test_enrollment_and_lesson_order(client, headers, course, lessons):
    first, last = lessons
    base = f"/courses/{course['id']}"
    theory = f"{base}/lessons/{first['id']}"
    practice = f"{base}/lessons/{last['id']}"

    assert client.get("/me/courses").status_code == 401
    assert dashboard(client, headers) == []
    assert client.get(theory, headers=headers).status_code == 403
    assert client.post(f"{base}/enroll").status_code == 401
    assert client.post(f"{base}/enroll", headers=headers).status_code == 201
    assert client.post(f"{base}/enroll", headers=headers).status_code == 200
    (initial,) = dashboard(client, headers)
    assert initial["next_lesson_id"] == first["id"]
    assert initial["progress_percent"] == 0
    assert client.get(theory, headers=headers).json()["content"] == first["content"]
    assert client.get(practice, headers=headers).status_code == 403
    assert client.get(f"{practice}/quiz", headers=headers).status_code == 403
    blocked = client.post(
        f"{practice}/quiz/attempts", headers=headers, json={"answers": answers(10)}
    )
    assert blocked.status_code == 403

    for _ in range(2):
        assert client.post(f"{theory}/complete", headers=headers).status_code == 204
    assert client.post(f"{practice}/complete", headers=headers).status_code == 409
    (progress,) = dashboard(client, headers)
    assert progress["completed_lessons"] == 1
    assert progress["progress_percent"] == 50
    assert progress["next_lesson_id"] == last["id"]
    assert client.get(theory, headers=headers).status_code == 200
    assert client.get(practice, headers=headers).json()["content"] == last["content"]
    quiz = client.get(f"{practice}/quiz", headers=headers).json()
    assert quiz["id"] == last["quiz_id"]
    assert len(quiz["questions"]) == 10
    for question in quiz["questions"]:
        assert all("is_correct" not in option for option in question["options"])


@pytest.fixture
def unlocked_quiz(client, headers, course, lessons):
    first, last = lessons
    base = f"/courses/{course['id']}"
    assert client.post(f"{base}/enroll", headers=headers).status_code == 201
    complete = f"{base}/lessons/{first['id']}/complete"
    assert client.post(complete, headers=headers).status_code == 204
    return f"{base}/lessons/{last['id']}/quiz"


def test_invalid_answers_leave_no_attempt(client, headers, unlocked_quiz):
    valid = answers(10)
    invalid = [
        valid[:-1],
        [*valid[:-1], valid[0]],
        [*valid[:-1], {"question_number": 10, "option_number": 3}],
        [*valid[:-1], {"question_number": 11, "option_number": 1}],
    ]
    for submission in invalid:
        response = client.post(
            f"{unlocked_quiz}/attempts", headers=headers, json={"answers": submission}
        )
        assert response.status_code == 422, response.text
    (progress,) = dashboard(client, headers)
    (grade,) = progress["grades"]
    assert grade["attempt_count"] == 0
    assert grade["best_score_percent"] is None
    assert progress["completed_lessons"] == 1


def test_grades_after_retakes_are_personal(
    client, headers, unlocked_quiz, lessons, course, account_factory
):
    first, last = lessons
    attempt_ids = set()
    for count, correct in enumerate((6, 7, 4), start=1):
        response = client.post(
            f"{unlocked_quiz}/attempts",
            headers=headers,
            json={"answers": answers(correct)[::-1]},
        )
        assert response.status_code == 201, response.text
        result = response.json()
        attempt_ids.add(result["attempt_id"])
        assert result == {
            "attempt_id": result["attempt_id"],
            "quiz_id": last["quiz_id"],
            "correct_count": correct,
            "question_count": 10,
            "score_percent": correct * 10,
            "passed": correct >= 7,
        }
        passed = count >= 2
        best = 7 if passed else 6
        assert dashboard(client, headers) == [
            {
                "course_id": course["id"],
                "title": course["title"],
                "total_lessons": 2,
                "completed_lessons": 2 if passed else 1,
                "progress_percent": 100 if passed else 50,
                "next_lesson_id": None if passed else last["id"],
                "grades": [
                    {
                        "lesson_id": last["id"],
                        "quiz_id": last["quiz_id"],
                        "attempt_count": count,
                        "best_score_percent": best * 10,
                        "best_correct_count": best,
                        "best_question_count": 10,
                        "passed": passed,
                    }
                ],
            }
        ]
    assert len(attempt_ids) == 3

    other = account_factory()
    assert client.post("/auth/register", json=other).status_code == 201
    other_headers = login(client, other)
    assert dashboard(client, other_headers) == []
    enroll = f"/courses/{course['id']}/enroll"
    assert client.post(enroll, headers=other_headers).status_code == 201
    (progress,) = dashboard(client, other_headers)
    assert progress["progress_percent"] == 0
    assert progress["next_lesson_id"] == first["id"]
    (grade,) = progress["grades"]
    assert grade["attempt_count"] == 0
    assert grade["best_score_percent"] is None
    assert client.get(unlocked_quiz, headers=other_headers).status_code == 403


def test_best_grade_survives_quiz_expansion(
    client, headers, admin_headers, unlocked_quiz
):
    attempts = f"{unlocked_quiz}/attempts"
    first = client.post(attempts, headers=headers, json={"answers": answers(8)})
    assert first.status_code == 201, first.text
    assert first.json()["passed"] is True

    quiz = f"/admin/quizzes/{first.json()['quiz_id']}"
    edited = client.put(quiz, headers=admin_headers, json=quiz_data(15))
    assert edited.status_code == 200, edited.text
    retake = client.post(attempts, headers=headers, json={"answers": answers(9, 15)})
    assert retake.status_code == 201, retake.text
    assert retake.json()["correct_count"] == 9
    assert retake.json()["score_percent"] == 60

    (progress,) = dashboard(client, headers)
    (grade,) = progress["grades"]
    assert progress["progress_percent"] == 100
    assert grade["attempt_count"] == 2
    assert grade["best_score_percent"] == 80
    assert (grade["best_correct_count"], grade["best_question_count"]) == (8, 10)


def test_dashboard_for_empty_course(client, course, headers):
    enroll = f"/courses/{course['id']}/enroll"
    assert client.post(enroll, headers=headers).status_code == 201
    assert dashboard(client, headers) == [
        {
            "course_id": course["id"],
            "title": course["title"],
            "completed_lessons": 0,
            "total_lessons": 0,
            "progress_percent": 0,
            "next_lesson_id": None,
            "grades": [],
        }
    ]
