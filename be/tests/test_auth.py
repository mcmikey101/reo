from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update

from app.db import get_db
from app.main import create_app
from app.models import AuthSession, Organization, User

LOGIN = {"email": "User@example.org", "password": " пароль123 "}
REGISTER = {**LOGIN, "name": " Анна ", "organization_name": " Кафе "}


@pytest.fixture
def api(env, review_db):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: review_db
    with TestClient(app) as client:
        yield client


def test_registration_and_session(api, review_db):
    assert api.get("/points").status_code == 401
    result = api.post("/auth/register", json=REGISTER)
    assert result.status_code == 201
    account = result.json()
    assert account == {"id": account["id"], "name": "Анна", "email": "user@example.org"}
    user = review_db.scalar(select(User).where(User.email == account["email"]))
    assert user.password_hash.startswith("$argon2id$")
    assert user.organization.name == "Кафе"
    duplicate = api.post("/auth/register", json={**REGISTER, "email": account["email"]})
    assert duplicate.status_code == 409
    assert (
        review_db.scalar(
            select(func.count()).select_from(Organization).where(Organization.name == "Кафе")
        )
        == 1
    )
    assert api.get("/auth/me").status_code == 401
    login = api.post("/auth/login", json=LOGIN)
    assert login.json() == account
    assert "HttpOnly" in login.headers["set-cookie"]
    assert api.get("/auth/me").json() == account
    assert api.get("/points").json()["total"] == 0
    cookie = api.cookies["reo_session"]
    assert api.post("/auth/logout").status_code == 204
    assert "reo_session" not in api.cookies
    api.cookies.set("reo_session", cookie)
    assert api.get("/dashboard").status_code == 401
    assert api.post("/auth/logout").status_code == 204


def test_credentials_and_expiry(api, review_db):
    assert api.post("/auth/register", json=REGISTER).status_code == 201
    wrong = api.post("/auth/login", json={**LOGIN, "password": "пароль123"})
    unknown = api.post("/auth/login", json={**LOGIN, "email": "unknown@example.org"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert api.post("/auth/login", json=LOGIN).status_code == 200
    review_db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(days=1)))
    assert api.get("/auth/me").status_code == 401


@pytest.mark.parametrize(
    "fields",
    [
        {"password": "12345678"},
        {"password": "abcdefgh"},
        {"password": "abc1"},
        {"name": " "},
        {"email": "bad"},
        {"organization_id": "fake"},
    ],
)
def test_bad_registration(api, fields):
    assert api.post("/auth/register", json=REGISTER | fields).status_code == 422


def test_foreign_origin(api):
    assert (
        api.post(
            "/auth/register", json=REGISTER, headers={"Origin": "https://other.example"}
        ).status_code
        == 403
    )


def test_concurrent_registration(env, database_url, review_engine):
    env(DATABASE_URL=database_url)
    name = str(uuid4())
    data = REGISTER | {"organization_name": name, "email": f"{name}@example.org"}

    def register(email):
        with TestClient(create_app()) as client:
            return client.post("/auth/register", json=data | {"email": email}).status_code

    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            statuses = list(workers.map(register, [data["email"], data["email"].upper()]))
        assert sorted(statuses) == [201, 409]
        with review_engine.connect() as conn:
            assert (
                conn.scalar(
                    select(func.count()).select_from(Organization).where(Organization.name == name)
                )
                == 1
            )
    finally:
        with review_engine.begin() as conn:
            conn.execute(delete(Organization).where(Organization.name == name))


def test_two_accounts_isolate_dashboard(api):
    assert api.post("/auth/register", json=REGISTER).status_code == 201
    assert api.post("/auth/login", json=LOGIN).status_code == 200
    point = api.post("/points", json={"name": "Кафе", "address": "Арбат"}).json()["id"]
    report = api.post(
        "/imports/csv",
        data={"point_id": point},
        files={"file": ("a.csv", "date,text,rating\n2026-12-01,Кофе,5\n")},
    ).json()
    period = {"date_from": "2026-12-01", "date_to": "2026-12-02"}
    assert api.get("/dashboard", params=period).json()["kpis"]["reviews_count"] == 1
    assert api.post("/auth/logout").status_code == 204
    second = LOGIN | {"email": "another@example.org"}
    assert api.post("/auth/register", json=REGISTER | second).status_code == 201
    assert api.post("/auth/login", json=second).status_code == 200
    assert api.get("/dashboard", params=period).json()["kpis"]["reviews_count"] == 0
    assert api.get("/reviews", params=period).json()["total"] == 0
    assert api.get(f"/points/{point}").status_code == 404
    assert api.get(f"/sources/{report['source_id']}").status_code == 404
    assert api.get(f"/imports/{report['import_id']}/analysis").status_code == 404
