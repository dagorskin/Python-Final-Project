import asyncio
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete

import database
from auth.make_admin import make_admin
from main import app
from models import User


@pytest.fixture
def db():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run against a migrated test database")
    engine = create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(database, "get_database_url", lambda: db.url)
    with TestClient(app) as http:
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
