from uuid import uuid4

import httpx2


def register(client, role):
    credentials = {"login": f"{role}-{uuid4().hex}", "password": "Learning Python!"}
    profile = {"first_name": "Анна", "last_name": "Петрова"}
    response = client.post("/auth/register", json=credentials | profile)
    assert response.status_code == 201, response.text
    return credentials


def login(client, credentials):
    response = client.post("/auth/login", json=credentials)
    assert response.status_code == 200, response.text
    client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"


def create(client, path, data):
    response = client.post(path, json=data)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_student_completes_course_through_compose(compose_stack):
    with (
        httpx2.Client(base_url=compose_stack.base_url, trust_env=False) as admin,
        httpx2.Client(base_url=compose_stack.base_url, trust_env=False) as student,
    ):
        account = register(admin, "admin")
        compose_stack.make_admin(account["login"])
        login(admin, account)
        login(student, register(student, "student"))

        course = {"title": "Списки Python", "description": "Работа со списками"}
        course_id = create(admin, "/admin/courses", course)
        question = {
            "prompt": "Какой метод добавляет один элемент в конец списка?",
            "options": [
                {"answer_text": "pop", "is_correct": False},
                {"answer_text": "append", "is_correct": True},
            ],
        }
        quiz_id = create(
            admin, "/admin/quizzes", {"title": "Списки", "questions": [question]}
        )
        lessons_url = f"/admin/courses/{course_id}/lessons"
        theory = {
            "position": 1,
            "title": "Теория",
            "description": "Методы списков",
            "content": "Метод append добавляет один элемент в конец списка.",
        }
        first_id = create(admin, lessons_url, theory)
        last_id = create(
            admin,
            lessons_url,
            {
                "position": 2,
                "title": "Практика",
                "description": "Проверка знаний",
                "content": "Ответьте на вопрос о списках.",
                "quiz_id": quiz_id,
            },
        )

        response = student.get("/courses")
        assert response.status_code == 200, response.text
        assert course | {"id": course_id} in response.json()
        base = f"/courses/{course_id}"
        response = student.get(base)
        assert response.status_code == 200, response.text
        assert [lesson["id"] for lesson in response.json()["lessons"]] == [
            first_id,
            last_id,
        ]
        first, last = f"{base}/lessons/{first_id}", f"{base}/lessons/{last_id}"
        response = student.post(f"{base}/enroll")
        assert response.status_code == 201, response.text
        assert student.get(f"{last}/quiz").status_code == 403
        response = student.get(first)
        assert response.status_code == 200, response.text
        assert response.json()["content"] == theory["content"]
        response = student.post(f"{first}/complete")
        assert response.status_code == 204, response.text

        response = student.get(f"{last}/quiz")
        assert response.status_code == 200, response.text
        (preview,) = response.json()["questions"]
        (choice,) = [o for o in preview["options"] if o["answer_text"] == "append"]
        answers = [
            {"question_number": preview["number"], "option_number": choice["number"]}
        ]
        response = student.post(f"{last}/quiz/attempts", json={"answers": answers})
        assert response.status_code == 201, response.text
        attempt = response.json()
        assert attempt["passed"] and attempt["score_percent"] == 100

        response = student.get("/me/courses")
        assert response.status_code == 200, response.text
        (progress,) = response.json()
        assert progress["course_id"] == course_id
        assert progress["completed_lessons"] == progress["total_lessons"] == 2
        assert progress["progress_percent"] == 100
        assert progress["next_lesson_id"] is None
        (grade,) = progress["grades"]
        assert grade["quiz_id"] == quiz_id and grade["attempt_count"] == 1
        assert grade["best_score_percent"] == attempt["score_percent"]
