"""GET /api/workshops/{id}/attendees: staff and admin see who is attending."""

from datetime import datetime, timedelta, timezone

import pytest

from tests.helpers import cancel, register


pytestmark = pytest.mark.anyio


async def attendees(api, workshop_id: str, headers: dict):
    return await api.get(f"/api/workshops/{workshop_id}/attend", headers=headers)


@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_staff_and_admin_see_attendees_with_names(
    api, make_user, make_workshop, role
):
    viewer = await make_user(role)
    workshop = await make_workshop(capacity=5)

    alice = await make_user()
    bob = await make_user()
    await register(api, workshop["id"], alice)
    await register(api, workshop["id"], bob)

    response = await attendees(api, workshop["id"], viewer["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["workshop_title"] == workshop["title"]
    assert body["total_capacity"] == 5
    assert body["total_attendees"] == 2
    assert [(a["name"], a["email"]) for a in body["attendees"]] == [
        (alice["name"], alice["email"]),
        (bob["name"], bob["email"]),
    ]


async def test_only_confirmed_seats_are_listed(api, make_user, make_workshop):
    staff = await make_user("staff")
    workshop = await make_workshop(capacity=1)

    seated = await make_user()
    waiting = await make_user()
    leaving = await make_user()

    await register(api, workshop["id"], leaving)
    await cancel(api, workshop["id"], leaving)      # cancelled: not listed
    await register(api, workshop["id"], seated)     # takes the seat
    await register(api, workshop["id"], waiting)    # waiting list: not listed

    body = (await attendees(api, workshop["id"], staff["headers"])).json()

    assert [a["email"] for a in body["attendees"]] == [seated["email"]]
    assert body["total_attendees"] == 1


async def test_empty_workshop_has_no_attendees(api, make_user, make_workshop):
    staff = await make_user("staff")
    workshop = await make_workshop()

    body = (await attendees(api, workshop["id"], staff["headers"])).json()

    assert body["attendees"] == []
    assert body["total_attendees"] == 0


@pytest.mark.parametrize("role", ["user", "public"])
async def test_users_and_public_cannot_see_attendees(
    api, make_user, make_workshop, role
):
    workshop = await make_workshop()
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await attendees(api, workshop["id"], headers)

    assert response.status_code in (401, 403)


async def test_attendees_of_missing_workshop(api, make_user):
    staff = await make_user("staff")

    missing = await attendees(api, "000000000000000000000000", staff["headers"])
    invalid = await attendees(api, "not-an-id", staff["headers"])

    assert missing.status_code == 404
    assert invalid.status_code == 400


# ==================================
# Waiting list and cancelled seats
# ==================================

async def waiting_list(api, workshop_id: str, headers: dict):
    return await api.get(
        f"/api/workshops/{workshop_id}/waiting-list", headers=headers
    )


async def cancelled_list(api, workshop_id: str, headers: dict):
    return await api.get(f"/api/workshops/{workshop_id}/cancelled", headers=headers)


@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_waiting_list_in_queue_order(api, make_user, make_workshop, role):
    viewer = await make_user(role)
    workshop = await make_workshop(capacity=1)

    await register(api, workshop["id"], await make_user())   # takes the seat
    first = await make_user()
    second = await make_user()
    await register(api, workshop["id"], first)
    await register(api, workshop["id"], second)

    response = await waiting_list(api, workshop["id"], viewer["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["workshop_title"] == workshop["title"]
    assert body["total_waiting"] == 2
    assert [(w["name"], w["email"], w["position"]) for w in body["waiting_list"]] == [
        (first["name"], first["email"], 1),
        (second["name"], second["email"], 2),
    ]


async def test_waiting_list_updates_after_promotion(api, make_user, make_workshop):
    staff = await make_user("staff")
    workshop = await make_workshop(capacity=1)

    seated = await make_user()
    first = await make_user()
    second = await make_user()
    for user in (seated, first, second):
        await register(api, workshop["id"], user)

    await cancel(api, workshop["id"], seated)   # first gets the seat

    body = (await waiting_list(api, workshop["id"], staff["headers"])).json()
    assert [(w["email"], w["position"]) for w in body["waiting_list"]] == [
        (second["email"], 1)
    ]


@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_cancelled_list_shows_who_cancelled(
    api, make_user, make_workshop, role
):
    viewer = await make_user(role)
    workshop = await make_workshop(capacity=5)

    stays = await make_user()
    early = await make_user()
    late = await make_user()
    for user in (stays, early, late):
        await register(api, workshop["id"], user)
    await cancel(api, workshop["id"], early)
    await cancel(api, workshop["id"], late)

    response = await cancelled_list(api, workshop["id"], viewer["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_cancelled"] == 2
    # Most recent cancellation first
    assert [(c["name"], c["email"]) for c in body["cancelled"]] == [
        (late["name"], late["email"]),
        (early["name"], early["email"]),
    ]
    assert all(c["cancelled_at"] for c in body["cancelled"])


async def test_rebooking_removes_student_from_cancelled_list(
    api, make_user, make_workshop
):
    staff = await make_user("staff")
    workshop = await make_workshop(capacity=5)
    user = await make_user()

    await register(api, workshop["id"], user)
    await cancel(api, workshop["id"], user)
    await register(api, workshop["id"], user)

    cancelled = (await cancelled_list(api, workshop["id"], staff["headers"])).json()
    attending = (await attendees(api, workshop["id"], staff["headers"])).json()

    assert cancelled["cancelled"] == []
    assert [a["email"] for a in attending["attendees"]] == [user["email"]]


@pytest.mark.parametrize("path", ["waiting-list", "cancelled"])
@pytest.mark.parametrize("role", ["user", "public"])
async def test_users_and_public_cannot_see_lists(
    api, make_user, make_workshop, path, role
):
    workshop = await make_workshop()
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await api.get(
        f"/api/workshops/{workshop['id']}/{path}", headers=headers
    )

    assert response.status_code in (401, 403)


@pytest.mark.parametrize("path", ["waiting-list", "cancelled"])
async def test_lists_of_missing_workshop(api, make_user, path):
    staff = await make_user("staff")

    missing = await api.get(
        f"/api/workshops/000000000000000000000000/{path}", headers=staff["headers"]
    )
    invalid = await api.get(f"/api/workshops/not-an-id/{path}", headers=staff["headers"])

    assert missing.status_code == 404
    assert invalid.status_code == 400


# ==================================
# All workshops: /api/registrations/waiting-list and /cancelled
# ==================================

@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_all_waiting_lists_across_workshops(
    api, make_user, make_workshop, role
):
    viewer = await make_user(role)
    first_ws = await make_workshop(capacity=1)
    second_ws = await make_workshop(capacity=1)

    a, b, c = await make_user(), await make_user(), await make_user()
    await register(api, first_ws["id"], await make_user())    # fills first_ws
    await register(api, second_ws["id"], await make_user())   # fills second_ws
    await register(api, first_ws["id"], a)                     # first_ws #1
    await register(api, first_ws["id"], b)                     # first_ws #2
    await register(api, second_ws["id"], c)                    # second_ws #1

    response = await api.get(
        "/api/registrations/waiting-list", headers=viewer["headers"]
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_waiting"] == 3

    rows = {(w["email"], w["workshop_title"], w["position"]) for w in body["waiting_list"]}
    assert rows == {
        (a["email"], first_ws["title"], 1),
        (b["email"], first_ws["title"], 2),
        (c["email"], second_ws["title"], 1),
    }
    assert all(w["name"] for w in body["waiting_list"])


@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_all_cancellations_across_workshops(
    api, make_user, make_workshop, role
):
    viewer = await make_user(role)
    first_ws = await make_workshop(capacity=5)
    second_ws = await make_workshop(capacity=5)

    a, b = await make_user(), await make_user()
    await register(api, first_ws["id"], a)
    await register(api, second_ws["id"], b)
    await cancel(api, first_ws["id"], a)
    await cancel(api, second_ws["id"], b)

    response = await api.get(
        "/api/registrations/cancelled", headers=viewer["headers"]
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_cancelled"] == 2
    # Most recent first
    assert [(r["email"], r["workshop_title"]) for r in body["cancelled"]] == [
        (b["email"], second_ws["title"]),
        (a["email"], first_ws["title"]),
    ]


@pytest.mark.parametrize("path", ["waiting-list", "cancelled"])
@pytest.mark.parametrize("role", ["user", "public"])
async def test_users_and_public_cannot_see_all_lists(api, make_user, path, role):
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await api.get(f"/api/registrations/{path}", headers=headers)

    assert response.status_code in (401, 403)


async def test_my_registrations_still_works(api, make_user, make_workshop):
    """The new /registrations/... routes must not break /registrations/me."""
    user = await make_user()
    workshop = await make_workshop()
    await register(api, workshop["id"], user)

    mine = await api.get("/api/registrations/me", headers=user["headers"])

    assert mine.status_code == 200
    assert [r["workshop_id"] for r in mine.json()] == [workshop["id"]]


# ==================================
# GET /api/users/total
# ==================================

@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_user_totals(api, make_user, role):
    viewer = await make_user(role)
    for _ in range(3):
        await make_user()
    await make_user("staff")

    response = await api.get("/api/users/total", headers=viewer["headers"])

    assert response.status_code == 200, response.text
    expected_staff = 2 if role == "staff" else 1
    assert response.json() == {"total_staff": expected_staff, "total_users": 3}


@pytest.mark.parametrize("role", ["user", "public"])
async def test_users_and_public_cannot_see_totals(api, make_user, role):
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await api.get("/api/users/total", headers=headers)

    assert response.status_code in (401, 403)


# ==================================
# GET /api/users/staff and /api/users/students
# ==================================

@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_staff_list_with_details(api, make_user, make_workshop, role):
    viewer = await make_user(role)
    busy = await make_user("staff")
    await make_workshop(staff=busy)
    await make_workshop(staff=busy)
    await make_user()   # a student: not in the staff list

    response = await api.get("/api/users/staff", headers=viewer["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    by_email = {s["email"]: s for s in body["staff"]}

    expected = {busy["email"]} | ({viewer["email"]} if role == "staff" else set())
    assert set(by_email) == expected
    assert body["total_staff"] == len(expected)
    assert by_email[busy["email"]]["name"] == busy["name"]
    assert by_email[busy["email"]]["workshops_created"] == 2
    assert by_email[busy["email"]]["is_active"] is True
    assert all("password" not in s for s in body["staff"])


@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_student_list_with_details(api, make_user, make_workshop, role):
    viewer = await make_user(role)
    soon = datetime.now(timezone.utc) + timedelta(days=1)
    open_ws = await make_workshop(capacity=5, start=soon)
    # Different day, so booking both is not an overlap
    full_ws = await make_workshop(capacity=1, start=soon + timedelta(days=2))

    keen = await make_user()
    quiet = await make_user()
    await register(api, full_ws["id"], await make_user())   # fills full_ws
    await register(api, open_ws["id"], keen)                # seat
    waiting = await register(api, full_ws["id"], keen)      # waiting
    assert waiting.json()["status"] == "waitlisted", waiting.text

    response = await api.get("/api/users/students", headers=viewer["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    by_email = {u["email"]: u for u in body["users"]}

    assert body["total_users"] == 3
    assert viewer["email"] not in by_email
    assert by_email[keen["email"]]["name"] == keen["name"]
    assert by_email[keen["email"]]["seats_booked"] == 1
    assert by_email[keen["email"]]["waiting_lists"] == 1
    assert by_email[quiet["email"]]["seats_booked"] == 0
    assert by_email[quiet["email"]]["waiting_lists"] == 0
    assert all("password" not in u for u in body["users"])


@pytest.mark.parametrize("path", ["staff", "students"])
@pytest.mark.parametrize("role", ["user", "public"])
async def test_users_and_public_cannot_see_people_lists(api, make_user, path, role):
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await api.get(f"/api/users/{path}", headers=headers)

    assert response.status_code in (401, 403)


# ==================================
# GET /api/users/students/{user_id}
# ==================================

@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_one_student_workshops(api, make_user, make_workshop, role):
    viewer = await make_user(role)
    soon = datetime.now(timezone.utc) + timedelta(days=1)
    joined_a = await make_workshop(capacity=5, start=soon)
    joined_b = await make_workshop(capacity=5, start=soon + timedelta(days=1))
    full = await make_workshop(capacity=1, start=soon + timedelta(days=2))
    dropped = await make_workshop(capacity=5, start=soon + timedelta(days=3))

    student = await make_user()
    await register(api, full["id"], await make_user())   # fills `full`
    await register(api, joined_a["id"], student)
    await register(api, joined_b["id"], student)
    await register(api, full["id"], student)             # waiting
    await register(api, dropped["id"], student)
    await cancel(api, dropped["id"], student)

    response = await api.get(
        f"/api/users/students/{student['id']}", headers=viewer["headers"]
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == student["name"]
    assert body["email"] == student["email"]
    assert body["total_joined"] == 2
    assert body["total_waiting"] == 1
    assert body["total_cancelled"] == 1

    by_workshop = {w["workshop_id"]: w["status"] for w in body["workshops"]}
    assert by_workshop == {
        joined_a["id"]: "confirmed",
        joined_b["id"]: "confirmed",
        full["id"]: "waitlisted",
        dropped["id"]: "cancelled",
    }


async def test_student_with_no_workshops(api, make_user):
    staff = await make_user("staff")
    student = await make_user()

    body = (await api.get(
        f"/api/users/students/{student['id']}", headers=staff["headers"]
    )).json()

    assert (body["total_joined"], body["total_waiting"], body["total_cancelled"]) == (0, 0, 0)
    assert body["workshops"] == []


async def test_student_lookup_errors(api, make_user):
    staff = await make_user("staff")
    other_staff = await make_user("staff")

    missing = await api.get(
        "/api/users/students/000000000000000000000000", headers=staff["headers"]
    )
    invalid = await api.get("/api/users/students/not-an-id", headers=staff["headers"])
    not_student = await api.get(
        f"/api/users/students/{other_staff['id']}", headers=staff["headers"]
    )

    assert missing.status_code == 404
    assert invalid.status_code == 400
    assert not_student.status_code == 404


@pytest.mark.parametrize("role", ["user", "public"])
async def test_users_and_public_cannot_look_up_a_student(api, make_user, role):
    student = await make_user()
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await api.get(f"/api/users/students/{student['id']}", headers=headers)

    assert response.status_code in (401, 403)


# ==================================
# PUT /api/users/{user_id}/active (admin only)
# ==================================

async def set_active(api, user_id: str, value, headers: dict):
    return await api.put(
        f"/api/users/{user_id}/active", json={"is_active": value}, headers=headers
    )


@pytest.mark.parametrize("target_role", ["user", "staff"])
async def test_admin_deactivates_and_reactivates(api, make_user, target_role):
    from tests.conftest import PASSWORD

    admin = await make_user("admin")
    target = await make_user(target_role)

    off = await set_active(api, target["id"], False, admin["headers"])
    assert off.status_code == 200, off.text
    assert off.json()["is_active"] is False

    # Their existing token stops working, and they cannot log in
    assert (await api.get("/api/auth/me", headers=target["headers"])).status_code == 401
    login = await api.post("/api/auth/login", json={
        "email": target["email"], "password": PASSWORD
    })
    assert login.status_code == 403

    on = await set_active(api, target["id"], True, admin["headers"])
    assert on.json()["is_active"] is True

    login = await api.post("/api/auth/login", json={
        "email": target["email"], "password": PASSWORD
    })
    assert login.status_code == 200


async def test_deactivated_shows_in_lists(api, make_user):
    admin = await make_user("admin")
    student = await make_user()

    await set_active(api, student["id"], False, admin["headers"])

    students = (await api.get("/api/users/students", headers=admin["headers"])).json()
    assert {u["email"]: u["is_active"] for u in students["users"]} == {
        student["email"]: False
    }


async def test_admin_accounts_cannot_be_changed(api, make_user):
    admin = await make_user("admin")
    other_admin = await make_user("admin")

    own = await set_active(api, admin["id"], False, admin["headers"])
    other = await set_active(api, other_admin["id"], False, admin["headers"])

    assert own.status_code == 403
    assert other.status_code == 403
    assert (await api.get("/api/auth/me", headers=admin["headers"])).status_code == 200


@pytest.mark.parametrize("role", ["staff", "user", "public"])
async def test_only_admin_can_change_active(api, make_user, role):
    student = await make_user()
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await set_active(api, student["id"], False, headers)

    assert response.status_code in (401, 403)
    assert (await api.get("/api/auth/me", headers=student["headers"])).status_code == 200


async def test_change_active_errors(api, make_user):
    admin = await make_user("admin")
    student = await make_user()

    missing = await set_active(api, "000000000000000000000000", False, admin["headers"])
    invalid = await set_active(api, "not-an-id", False, admin["headers"])
    bad_value = await set_active(api, student["id"], "maybe", admin["headers"])
    extra = await api.put(
        f"/api/users/{student['id']}/active",
        json={"is_active": False, "role": "staff"},
        headers=admin["headers"]
    )

    assert missing.status_code == 404
    assert invalid.status_code == 400
    assert bad_value.status_code == 422
    assert extra.status_code == 422


# ==================================
# GET /api/workshops/{id}/attend/download (CSV spreadsheet)
# ==================================

import csv as _csv
import io as _io


async def download(api, workshop_id: str, headers: dict):
    return await api.get(
        f"/api/workshops/{workshop_id}/attend/download", headers=headers
    )


def read_csv(response) -> list[list[str]]:
    text = response.content.decode("utf-8-sig")   # strips the Excel BOM
    return list(_csv.reader(_io.StringIO(text)))


@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_download_attendees_as_spreadsheet(api, make_user, make_workshop, role):
    viewer = await make_user(role)
    workshop = await make_workshop(capacity=1)

    seated = await make_user()
    await register(api, workshop["id"], seated)
    await register(api, workshop["id"], await make_user())   # waiting: not in file

    response = await download(api, workshop["id"], viewer["headers"])

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "attendees_Workshop_" in disposition
    assert response.content.startswith("﻿".encode("utf-8"))

    rows = read_csv(response)
    assert rows[0] == ["No.", "Name", "Email", "Booked At (IST)"]
    assert [r[:3] for r in rows[1:]] == [["1", seated["name"], seated["email"]]]
    assert rows[1][3]   # booking time filled in


async def test_download_empty_workshop_has_only_header(api, make_user, make_workshop):
    staff = await make_user("staff")
    workshop = await make_workshop()

    rows = read_csv(await download(api, workshop["id"], staff["headers"]))

    assert rows == [["No.", "Name", "Email", "Booked At (IST)"]]


async def test_download_blocks_spreadsheet_formulas(api, make_user, make_workshop):
    from tests.conftest import PASSWORD

    staff = await make_user("staff")
    workshop = await make_workshop()

    await api.post("/api/auth/register", json={
        "name": "=HYPERLINK(\"http://evil\")",
        "email": "formula@gmail.com",
        "password": PASSWORD
    })
    login = await api.post("/api/auth/login", json={
        "email": "formula@gmail.com", "password": PASSWORD
    })
    sneaky = {"headers": {"Authorization": f"Bearer {login.json()['access_token']}"}}
    await register(api, workshop["id"], sneaky)

    rows = read_csv(await download(api, workshop["id"], staff["headers"]))

    assert rows[1][1] == "'=HYPERLINK(\"http://evil\")"


@pytest.mark.parametrize("role", ["user", "public"])
async def test_users_and_public_cannot_download(api, make_user, make_workshop, role):
    workshop = await make_workshop()
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await download(api, workshop["id"], headers)

    assert response.status_code in (401, 403)


async def test_download_missing_workshop(api, make_user):
    staff = await make_user("staff")

    missing = await download(api, "000000000000000000000000", staff["headers"])
    invalid = await download(api, "not-an-id", staff["headers"])

    assert missing.status_code == 404
    assert invalid.status_code == 400


# ==================================
# Download upcoming / current / ended workshop lists
# ==================================

WORKSHOP_HEADER = [
    "No.", "Title", "Start (IST)", "End (IST)", "Registration Deadline (IST)",
    "Total Capacity", "Seats Taken", "Available Seats", "Status"
]

LIST_DOWNLOADS = {
    "upcoming": "/api/workshops/Upcoming_Workshops/download",
    "current": "/api/workshops/current_Workshops/download",
    "ended": "/api/workshops/ended_Workshops/download",
}


@pytest.mark.parametrize("role", ["staff", "admin"])
async def test_download_each_workshop_list(api, make_user, make_workshop, role):
    from tests.helpers import set_workshop_fields

    viewer = await make_user(role)
    upcoming = await make_workshop(capacity=4)
    running = await make_workshop(capacity=3)
    finished = await make_workshop()

    # `running` needs a booking to become current (empty ones go to ended)
    await register(api, running["id"], await make_user())

    now = datetime.now(timezone.utc)
    await set_workshop_fields(
        running["id"], start_time=now - timedelta(minutes=30),
        end_time=now + timedelta(minutes=30)
    )
    await set_workshop_fields(
        finished["id"], start_time=now - timedelta(hours=3),
        end_time=now - timedelta(hours=1)
    )

    expected = {"upcoming": upcoming, "current": running, "ended": finished}

    for name, path in LIST_DOWNLOADS.items():
        response = await api.get(path, headers=viewer["headers"])

        assert response.status_code == 200, (name, response.text)
        assert response.headers["content-type"].startswith("text/csv")
        assert f'filename="{name}_workshops.csv"' in response.headers["content-disposition"]

        rows = read_csv(response)
        assert rows[0] == WORKSHOP_HEADER
        assert [(r[0], r[1], r[8]) for r in rows[1:]] == [
            ("1", expected[name]["title"], name)
        ], name

    current_row = read_csv(
        await api.get(LIST_DOWNLOADS["current"], headers=viewer["headers"])
    )[1]
    assert current_row[5:8] == ["3", "1", "2"]   # capacity, taken, available


@pytest.mark.parametrize("path", list(LIST_DOWNLOADS.values()))
async def test_empty_workshop_list_download(api, make_user, path):
    staff = await make_user("staff")

    rows = read_csv(await api.get(path, headers=staff["headers"]))

    assert rows == [WORKSHOP_HEADER]


@pytest.mark.parametrize("path", list(LIST_DOWNLOADS.values()))
@pytest.mark.parametrize("role", ["user", "public"])
async def test_anyone_can_download_workshop_lists(
    api, make_user, make_workshop, path, role
):
    """Workshop lists have no personal data, so no login is needed."""
    await make_workshop()
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await api.get(path, headers=headers)

    assert response.status_code == 200, response.text
    assert read_csv(response)[0] == WORKSHOP_HEADER


@pytest.mark.parametrize("role", ["user", "public"])
async def test_attendee_download_still_needs_staff_or_admin(
    api, make_user, make_workshop, role
):
    """Attendee files have names and emails: still staff and admin only."""
    workshop = await make_workshop()
    headers = {} if role == "public" else (await make_user(role))["headers"]

    response = await download(api, workshop["id"], headers)

    assert response.status_code in (401, 403)
