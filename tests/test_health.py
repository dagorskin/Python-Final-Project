from contextlib import closing
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from main import app


@pytest.fixture
def offline_client(api_app):
    # These requests do not need the database engine created by the app lifespan.
    with closing(TestClient(api_app)) as http:
        yield http


def test_root(offline_client):
    response = offline_client.get("/")
    assert response.status_code == 200
    assert response.json() == {
        "message": "FastAPI is running",
        "catalog": "/courses",
        "docs": "/docs",
    }


def test_browser_opens_course_catalog(client, admin_create):
    course = admin_create(
        "/admin/courses", {"title": "Python", "description": "Основы языка"}
    )
    response = client.get(
        "/", headers={"Sec-Fetch-Mode": "navigate"}, follow_redirects=True
    )
    (redirect,) = response.history
    assert redirect.status_code == 307
    assert redirect.headers["location"] == "/courses"
    assert response.status_code == 200
    assert course in response.json()


def test_database_health(client):
    response = client.get("/health/db")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("error", [SQLAlchemyError, TimeoutError])
def test_database_unavailable(offline_client, monkeypatch, error):
    session = AsyncMock(spec=AsyncSession)
    session.execute.side_effect = error("Internal connection details")
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)

    response = offline_client.get("/health/db")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
