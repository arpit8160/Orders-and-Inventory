from datetime import datetime, timedelta, timezone

import pytest

from tests.helpers import register


pytestmark = pytest.mark.anyio


def workshop_body():
    start = datetime.now(timezone.utc) + timedelta(days=1)
    return {
        "title": "Permission test",
        "start_time": start.isoformat(),
        "end_time": (start + timedelta(hours=1)).isoformat(),
        "Total_capacity_of_student": 5
    }


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/auth/me"),
    ("POST", "/api/workshops/create"),
    ("POST", "/api/workshops/000000000000000000000000/register"),
    ("PUT", "/api/workshops/000000000000000000000000/register"),
    ("GET", "/api/registrations/me"),
])
async def test_protected_routes_require_token(api, method, path):
    response = await api.request(method, path, json=workshop_body())

    assert response.status_code in (401, 403)


async def test_invalid_token_rejected(api):
    response = await api.get(
        "/api/auth/me", headers={"Authorization": "Bearer not-a-real-token"}
    )

    assert response.status_code == 401


async def test_user_cannot_create_workshop(api, make_user):
    user = await make_user()

    response = await api.post(
        "/api/workshops/create", json=workshop_body(), headers=user["headers"]
    )

    assert response.status_code == 403


async def test_staff_cannot_register_for_workshop(api, make_user, make_workshop):
    staff = await make_user("staff")
    workshop = await make_workshop(staff=staff)

    response = await register(api, workshop["id"], staff)

    assert response.status_code == 403


async def test_inactive_user_rejected(api, make_user):
    from app.database import database

    user = await make_user()
    await database.users.update_one(
        {"email": user["email"]}, {"$set": {"is_active": False}}
    )

    response = await api.get("/api/auth/me", headers=user["headers"])

    assert response.status_code == 401


async def test_public_workshop_routes_need_no_token(api, make_workshop):
    workshop = await make_workshop()

    assert (await api.get("/api/workshops/Upcoming_Workshops")).status_code == 200
    assert (await api.get(f"/api/workshops/{workshop['id']}")).status_code == 200


# ==================================
# Permission matrix
#   Action                    User  Staff  Public
#   Register account          Yes   Yes    Yes
#   Login                     Yes   Yes    Yes
#   View workshops            Yes   Yes    Yes
#   Create workshop           No    Yes    No
#   Book workshop             Yes   No     No
#   Cancel own registration   Yes   No     No
#   View own registrations    Yes   No     No
# ==================================

ALLOWED = {
    "view_workshops":    {"user", "staff", "public"},
    "view_current":      {"user", "staff", "public"},
    "view_ended":        {"user", "staff", "public"},
    "create_workshop":   {"staff"},
    "book_workshop":     {"user"},
    "cancel_own":        {"user"},
    "view_own":          {"user"},
}


@pytest.mark.parametrize("role", ["user", "staff", "public"])
@pytest.mark.parametrize("action", list(ALLOWED))
async def test_permission_matrix(api, make_user, make_workshop, role, action):
    workshop = await make_workshop(capacity=5)
    wid = workshop["id"]

    headers = {}
    if role != "public":
        actor = await make_user(role)
        headers = actor["headers"]
        if action == "cancel_own" and role == "user":
            await register(api, wid, actor)

    requests = {
        "view_workshops":   ("GET", "/api/workshops/Upcoming_Workshops", None),
        "view_current":     ("GET", "/api/workshops/current_Workshops", None),
        "view_ended":       ("GET", "/api/workshops/ended_Workshops", None),
        "create_workshop":  ("POST", "/api/workshops/create", workshop_body()),
        "book_workshop":    ("POST", f"/api/workshops/{wid}/register", None),
        "cancel_own":       ("PUT", f"/api/workshops/{wid}/register", None),
        "view_own":         ("GET", "/api/registrations/me", None),
    }
    method, path, body = requests[action]

    response = await api.request(method, path, json=body, headers=headers)

    if role in ALLOWED[action]:
        assert response.status_code in (200, 201), response.text
    else:
        assert response.status_code in (401, 403), response.text


@pytest.mark.parametrize("role", ["user", "staff"])
async def test_anyone_can_register_and_login(make_user, role):
    # make_user registers and logs in, asserting 201 / 200
    user = await make_user(role)
    assert user["headers"]["Authorization"].startswith("Bearer ")
