"""The staff account from .env is created/updated on startup."""

import pytest

from app.config import settings
from app.database import database
from app.services.auth_service import ensure_staff_account


pytestmark = pytest.mark.anyio

EMAIL = "admin@gmail.com"
PASSWORD = "Admin@12345"


@pytest.fixture
def staff_settings(monkeypatch):
    monkeypatch.setattr(settings, "STAFF_EMAIL", EMAIL)
    monkeypatch.setattr(settings, "STAFF_PASSWORD", PASSWORD)
    monkeypatch.setattr(settings, "STAFF_NAME", "Admin")


async def login(api, password=PASSWORD):
    return await api.post("/api/auth/login", json={"email": EMAIL, "password": password})


async def test_creates_staff_account(api, staff_settings):
    await ensure_staff_account()

    response = await login(api)
    assert response.status_code == 200

    me = await api.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {response.json()['access_token']}"}
    )
    assert me.json()["role"] == "staff"


async def test_running_twice_does_not_duplicate(api, staff_settings):
    await ensure_staff_account()
    await ensure_staff_account()

    assert await database.users.count_documents({"email": EMAIL}) == 1


async def test_existing_user_becomes_staff_with_env_password(api, staff_settings):
    await api.post("/api/auth/register", json={
        "name": "Someone", "email": EMAIL, "password": "other-password"
    })

    await ensure_staff_account()

    user = await database.users.find_one({"email": EMAIL})
    assert user["role"] == "staff"
    assert (await login(api)).status_code == 200
    assert (await login(api, "other-password")).status_code == 401


async def test_skipped_when_not_configured(api, monkeypatch):
    monkeypatch.setattr(settings, "STAFF_EMAIL", None)
    monkeypatch.setattr(settings, "STAFF_PASSWORD", None)

    await ensure_staff_account()

    assert await database.users.count_documents({}) == 0


# ==================================
# Staff cannot sign up; only users can
# ==================================

async def test_signup_always_creates_normal_user(api):
    response = await api.post("/api/auth/register", json={
        "name": "New Person", "email": "new@gmail.com", "password": "password123"
    })

    assert response.status_code == 201
    assert response.json()["role"] == "user"


async def test_signup_cannot_ask_for_staff_role(api):
    response = await api.post("/api/auth/register", json={
        "name": "Sneaky", "email": "sneaky@gmail.com",
        "password": "password123", "role": "staff"
    })

    assert response.status_code == 422
    assert await database.users.count_documents({"email": "sneaky@gmail.com"}) == 0


async def test_signup_with_staff_email_is_refused(api, staff_settings):
    response = await api.post("/api/auth/register", json={
        "name": "Fake Admin", "email": "ADMIN@gmail.com", "password": "password123"
    })

    assert response.status_code == 403
    assert "reserved" in response.json()["detail"]
    assert await database.users.count_documents({}) == 0
