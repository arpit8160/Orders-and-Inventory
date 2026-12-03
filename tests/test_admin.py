"""Admin account from .env, and POST /api/auth/register_staff (admin only)."""

import pytest

from app.config import settings
from app.database import database
from app.services.auth_service import ensure_admin_account


pytestmark = pytest.mark.anyio


def new_account(email: str, **extra) -> dict:
    return {"name": "New Staff", "email": email, "password": "password123", **extra}


async def register_staff(api, body: dict, headers: dict | None = None):
    return await api.post(
        "/api/auth/register_staff", json=body, headers=headers or {}
    )


# ==================================
# Admin account from .env
# ==================================

@pytest.fixture
def admin_settings(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_EMAIL", "boss@gmail.com")
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "boss-password-1")
    monkeypatch.setattr(settings, "ADMIN_NAME", "Boss")


async def test_admin_account_created_from_env(api, admin_settings):
    await ensure_admin_account()
    await ensure_admin_account()

    assert await database.users.count_documents({"email": "boss@gmail.com"}) == 1

    login = await api.post("/api/auth/login", json={
        "email": "boss@gmail.com", "password": "boss-password-1"
    })
    assert login.status_code == 200

    me = await api.get("/api/auth/me", headers={
        "Authorization": f"Bearer {login.json()['access_token']}"
    })
    assert me.json()["role"] == "admin"


async def test_signup_with_admin_email_is_refused(api, admin_settings):
    response = await api.post(
        "/api/auth/register", json=new_account("BOSS@gmail.com")
    )

    assert response.status_code == 403
    assert "reserved" in response.json()["detail"]


async def test_admin_not_created_when_same_email_as_staff(api, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_EMAIL", "same@gmail.com")
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "boss-password-1")
    monkeypatch.setattr(settings, "STAFF_EMAIL", "same@gmail.com")

    await ensure_admin_account()

    assert await database.users.count_documents({"role": "admin"}) == 0


# ==================================
# POST /api/auth/register_staff
# ==================================

async def test_admin_creates_staff(api, make_user):
    admin = await make_user("admin")

    response = await register_staff(
        api, new_account("newstaff@gmail.com"), admin["headers"]
    )

    assert response.status_code == 201, response.text
    assert response.json()["role"] == "staff"

    stored = await database.users.find_one({"email": "newstaff@gmail.com"})
    assert stored["role"] == "staff"
    assert str(stored["created_by"]) == admin["id"]

    # The new staff can log in and create workshops
    login = await api.post("/api/auth/login", json={
        "email": "newstaff@gmail.com", "password": "password123"
    })
    assert login.status_code == 200


@pytest.mark.parametrize("role", ["user", "staff", "public"])
async def test_only_admin_can_register_staff(api, make_user, role):
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await register_staff(
        api, new_account("blocked@gmail.com"), headers
    )

    assert response.status_code in (401, 403)
    assert await database.users.count_documents({"email": "blocked@gmail.com"}) == 0


@pytest.mark.parametrize("role", ["admin", "user", "staff"])
async def test_register_staff_does_not_take_a_role(api, make_user, role):
    admin = await make_user("admin")

    response = await register_staff(
        api, new_account("withrole@gmail.com", role=role), admin["headers"]
    )

    assert response.status_code == 422
    assert await database.users.count_documents({"email": "withrole@gmail.com"}) == 0


async def test_register_staff_email_must_be_unique(api, make_user):
    admin = await make_user("admin")
    body = new_account("twice@gmail.com")

    first = await register_staff(api, body, admin["headers"])
    second = await register_staff(api, body, admin["headers"])

    assert first.status_code == 201
    assert second.status_code == 400


async def test_register_staff_refuses_reserved_email(api, make_user, admin_settings):
    admin = await make_user("admin")

    response = await register_staff(
        api, new_account("boss@gmail.com"), admin["headers"]
    )

    assert response.status_code == 403


async def test_admin_cannot_book_workshops(api, make_user, make_workshop):
    admin = await make_user("admin")
    workshop = await make_workshop()

    response = await api.post(
        f"/api/workshops/{workshop['id']}/register", headers=admin["headers"]
    )

    assert response.status_code == 403
