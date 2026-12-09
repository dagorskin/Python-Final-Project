import asyncio
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete

import database
from auth.make_admin import make_admin
from main import app
from models import Course, Quiz, QuizAttempt, User

pytest_plugins = ("tests.compose_stack",)

covered_operations = pytest.StashKey[set[tuple[str, str]]]()


def pytest_addoption(parser):
    parser.addoption(
        "--api-coverage",
        action="store_true",
        help="Require successful HTTP requests for at least 90% of OpenAPI operations",
    )


@pytest.fixture(scope="session")
def api_app(pytestconfig):
    if not pytestconfig.getoption("--api-coverage"):
        return app
    covered = pytestconfig.stash.setdefault(covered_operations, set())

    async def observed_app(scope, receive, send):
        async def record_response(message):
            if (
                message["type"] == "http.response.start"
                and 200 <= message["status"] < 300
            ):
                # Included routers can acquire a prefix when attached to the app.
                route = scope.get("fastapi", {}).get(
                    "effective_route_context"
                ) or scope.get("route")
                if path := getattr(route, "path_format", None):
                    covered.add((scope["method"], path))
            await send(message)

        await app(scope, receive, record_response)

    return observed_app


def pytest_sessionfinish(session, exitstatus):
    config = session.config
    if not config.getoption("--api-coverage") or config.option.collectonly:
        return
    methods = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
    operations = {
        (method.upper(), path)
        for path, path_item in app.openapi()["paths"].items()
        for method in methods.intersection(path_item)
    }
    missing = operations - config.stash.get(covered_operations, set())
    total = len(operations)
    hits = total - len(missing)
    percent = hits * 100 / total if total else 0
    terminal = config.pluginmanager.get_plugin("terminalreporter")
    if terminal:
        terminal.write_line("")
        terminal.write_sep(
            "=", f"API coverage: {hits}/{total} ({percent:.1f}%), required 90%"
        )
        for method, path in sorted(missing):
            terminal.write_line(f"Uncovered: {method} {path}")
    if percent < 90 and exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture
def db(request):
    if request.config.getoption("--compose-e2e"):
        url = request.getfixturevalue("compose_stack").database_url
    else:
        url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run against a migrated test database")
    engine = create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def client(db, monkeypatch, api_app):
    monkeypatch.setattr(database, "get_database_url", lambda: db.url)
    with TestClient(api_app) as http:
        yield http


@pytest.fixture
def account_factory(db):
    logins = []

    def new_account():
        login = f"test-{uuid4().hex}"
        logins.append(login)
        return {
            "login": login,
            "first_name": "Анна",
            "last_name": "Петрова",
            "password": "My course password!",
        }

    yield new_account
    with db.begin() as connection:
        connection.execute(delete(User).where(User.login.in_(logins)))


@pytest.fixture
def account(account_factory):
    return account_factory()


@pytest.fixture
def student(client, account):
    response = client.post("/auth/register", json=account)
    assert response.status_code == 201
    return response.json()


@pytest.fixture
def admin_headers(client, account_factory):
    admin = account_factory()
    assert client.post("/auth/register", json=admin).status_code == 201
    asyncio.run(make_admin(admin["login"]))
    credentials = {"login": admin["login"], "password": admin["password"]}
    response = client.post("/auth/login", json=credentials)
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def admin_create(client, admin_headers, db):
    course_ids: list[int] = []
    quiz_ids: list[int] = []

    def create(path, data, expected=201):
        response = client.post(path, headers=admin_headers, json=data)
        if response.status_code == 201:
            if path == "/admin/courses":
                course_ids.append(response.json()["id"])
            elif path == "/admin/quizzes":
                quiz_ids.append(response.json()["id"])
        assert response.status_code == expected, response.text
        return response.json()

    yield create

    with db.begin() as conn:
        conn.execute(delete(Course).where(Course.id.in_(course_ids)))
        conn.execute(delete(QuizAttempt).where(QuizAttempt.quiz_id.in_(quiz_ids)))
        conn.execute(delete(Quiz).where(Quiz.id.in_(quiz_ids)))
