import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select, update

from auth.make_admin import make_admin
from models import AuthSession, User


def login(client, account):
    response = client.post(
        "/auth/login", json={"login": account["login"], "password": account["password"]}
    )
    assert response.status_code == 200
    tokens = response.json()
    assert tokens["token_type"] == "bearer"
    return tokens


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def profile(client, token):
    return client.get("/auth/me", headers=bearer(token))


def refresh(client, token):
    return client.post("/auth/refresh", json={"refresh_token": token})


def test_registration_and_login(client, account, db):
    for invalid in ({"role": "admin"}, {"password": "short"}):
        response = client.post("/auth/register", json=account | invalid)
        assert response.status_code == 422
        assert all("input" not in error for error in response.json()["detail"])

    response = client.post("/auth/register", json=account)
    assert response.status_code == 201
    registered = response.json()
    assert registered == {
        "id": registered["id"],
        "login": account["login"],
        "first_name": account["first_name"],
        "last_name": account["last_name"],
        "role": "student",
    }
    assert client.post("/auth/register", json=account).status_code == 409
    for username in (account["login"], uuid4().hex):
        credentials = {"login": username, "password": "Incorrect password!"}
        assert client.post("/auth/login", json=credentials).status_code == 401

    tokens = login(client, account)
    assert client.get("/auth/me").status_code == 401
    me = profile(client, tokens["access_token"])
    assert me.status_code == 200
    assert me.json() == registered
    with db.connect() as connection:
        password_hash = connection.scalar(
            select(User.password_hash).where(User.id == registered["id"])
        )
        session = connection.execute(
            select(AuthSession.access_token_hash, AuthSession.refresh_token_hash).where(
                AuthSession.user_id == registered["id"]
            )
        ).one()
    assert password_hash.startswith("$argon2id$")
    assert session.access_token_hash != tokens["access_token"]
    assert session.refresh_token_hash != tokens["refresh_token"]


def test_admin_route_requires_elevated_role_and_new_login(client, student, account):
    headers = bearer(login(client, account)["access_token"])
    url = f"/admin/users/{student['id']}"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=headers).status_code == 403
    asyncio.run(make_admin(f"  {account['login']}  "))
    assert client.get(url, headers=headers).status_code == 401
    headers = bearer(login(client, account)["access_token"])
    response = client.get(url, headers=headers)
    assert response.status_code == 200
    assert response.json() == student | {"role": "admin"}
    assert client.get(f"{url}.0", headers=headers).status_code == 422


def test_refresh_rotates_both_tokens_once(client, student, account):
    original = login(client, account)
    assert profile(client, original["refresh_token"]).status_code == 401
    assert refresh(client, original["access_token"]).status_code == 401

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [
            pool.submit(refresh, client, original["refresh_token"]) for _ in range(2)
        ]
        responses = [request.result() for request in requests]
    assert sorted(response.status_code for response in responses) == [200, 401]
    rotated = next(
        response.json() for response in responses if response.status_code == 200
    )
    assert rotated["access_token"] != original["access_token"]
    assert rotated["refresh_token"] != original["refresh_token"]
    assert refresh(client, original["refresh_token"]).status_code == 401
    assert profile(client, original["access_token"]).status_code == 401
    assert profile(client, rotated["access_token"]).status_code == 200


def test_expired_tokens(client, db, student, account):
    tokens = login(client, account)
    yesterday = datetime.now(UTC) - timedelta(days=1)
    with db.begin() as connection:
        connection.execute(
            update(AuthSession)
            .where(AuthSession.user_id == student["id"])
            .values(access_expires_at=yesterday, refresh_expires_at=yesterday)
        )
    assert profile(client, tokens["access_token"]).status_code == 401
    assert refresh(client, tokens["refresh_token"]).status_code == 401


def test_password_change_revokes_all_sessions(client, student, account):
    first = login(client, account)
    second = login(client, account)
    headers = bearer(first["access_token"])
    new_password = "New course password!"
    change = {"current_password": account["password"], "new_password": new_password}
    assert client.post("/auth/change-password", json=change).status_code == 401
    wrong = change | {"current_password": "Wrong current password!"}
    assert (
        client.post("/auth/change-password", json=wrong, headers=headers).status_code
        == 401
    )
    assert (
        client.post("/auth/change-password", json=change, headers=headers).status_code
        == 204
    )

    for session in (first, second):
        assert profile(client, session["access_token"]).status_code == 401
        assert refresh(client, session["refresh_token"]).status_code == 401
    old_credentials = {"login": account["login"], "password": account["password"]}
    assert client.post("/auth/login", json=old_credentials).status_code == 401
    login(client, account | {"password": new_password})
