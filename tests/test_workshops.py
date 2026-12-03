import pytest
from datetime import datetime, timedelta, timezone

from tests.helpers import register, set_workshop_fields


pytestmark = pytest.mark.anyio


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


async def test_create_workshop(make_workshop):
    workshop = await make_workshop(capacity=10)

    assert workshop["Total_capacity_of_student"] == 10
    assert workshop["seats_taken"] == 0
    assert workshop["available_seats"] == 10
    # Deadline defaults to the start time
    assert parse(workshop["registration_deadline"]) == parse(workshop["start_time"])


async def test_create_workshop_with_deadline(make_workshop):
    start = datetime.now(timezone.utc) + timedelta(days=3)
    deadline = start - timedelta(days=1)

    workshop = await make_workshop(start=start, registration_deadline=deadline)

    assert parse(workshop["registration_deadline"]) == deadline


async def test_invalid_workshops_rejected(api, make_user):
    staff = await make_user("staff")
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=1)

    bad_bodies = [
        # start in the past
        {"start_time": now - timedelta(hours=1), "end_time": now + timedelta(hours=1), "Total_capacity_of_student": 5},
        # end before start
        {"start_time": start, "end_time": start - timedelta(hours=1), "Total_capacity_of_student": 5},
        # zero capacity
        {"start_time": start, "end_time": start + timedelta(hours=1), "Total_capacity_of_student": 0},
        # deadline after start
        {"start_time": start, "end_time": start + timedelta(hours=1), "Total_capacity_of_student": 5,
         "registration_deadline": start + timedelta(minutes=30)},
    ]

    for body in bad_bodies:
        json_body = {"title": "Bad workshop", **{
            k: v.isoformat() if isinstance(v, datetime) else v
            for k, v in body.items()
        }}
        response = await api.post(
            "/api/workshops/create", json=json_body, headers=staff["headers"]
        )
        assert response.status_code == 422, body


async def test_list_shows_only_upcoming_sorted(api, make_workshop):
    now = datetime.now(timezone.utc)
    later = await make_workshop(start=now + timedelta(days=5))
    sooner = await make_workshop(start=now + timedelta(days=2))
    past = await make_workshop(start=now + timedelta(days=1))
    await set_workshop_fields(
        past["id"],
        start_time=now - timedelta(days=1),
        end_time=now - timedelta(days=1) + timedelta(hours=2)
    )

    response = await api.get("/api/workshops/Upcoming_Workshops")

    ids = [w["id"] for w in response.json()]
    assert ids == [sooner["id"], later["id"]]


async def test_workshop_details(api, make_workshop):
    workshop = await make_workshop()

    response = await api.get(f"/api/workshops/{workshop['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == workshop["id"]


async def test_workshop_details_bad_ids(api):
    assert (await api.get("/api/workshops/not-an-id")).status_code == 400
    assert (await api.get("/api/workshops/000000000000000000000000")).status_code == 404


async def test_current_and_upcoming_are_separate(api, make_user, make_workshop):
    now = datetime.now(timezone.utc)
    running = await make_workshop()
    # A workshop only runs if at least 1 seat is booked
    await register(api, running["id"], await make_user())
    await set_workshop_fields(
        running["id"],
        start_time=now - timedelta(minutes=30),
        end_time=now + timedelta(minutes=30)
    )
    finished = await make_workshop()
    await set_workshop_fields(
        finished["id"],
        start_time=now - timedelta(hours=3),
        end_time=now - timedelta(hours=1)
    )
    upcoming = await make_workshop()

    current_ids = [w["id"] for w in (await api.get("/api/workshops/current_Workshops")).json()]
    upcoming_ids = [w["id"] for w in (await api.get("/api/workshops/Upcoming_Workshops")).json()]

    assert current_ids == [running["id"]]
    assert upcoming_ids == [upcoming["id"]]


# ==================================
# Easy date/time input
# ==================================

@pytest.mark.parametrize("start, end", [
    ("{d:%Y-%m-%d} 10:00", "{d:%Y-%m-%d} 12:00"),
    ("{d:%d-%m-%Y} 10:00", "{d:%d-%m-%Y} 12:00"),
    ("{d:%d/%m/%Y} 10:00 AM", "{d:%d/%m/%Y} 12:00 PM"),
    ("{d:%Y-%m-%d}T10:00:00+05:30", "{d:%Y-%m-%d}T12:00:00+05:30"),
])
async def test_easy_time_formats_are_read_as_ist(api, make_user, start, end):
    staff = await make_user("staff")
    day = datetime.now(timezone.utc) + timedelta(days=3)

    response = await api.post("/api/workshops/create", headers=staff["headers"], json={
        "title": "Easy times",
        "start_time": start.format(d=day),
        "end_time": end.format(d=day),
        "Total_capacity_of_student": 5
    })

    assert response.status_code == 201, response.text
    body = response.json()
    # Shown back in IST, exactly as typed
    assert body["start_time"] == f"{day:%Y-%m-%d}T10:00:00+05:30"
    assert body["end_time"] == f"{day:%Y-%m-%d}T12:00:00+05:30"
    # Stored correctly: 10:00 IST == 04:30 UTC
    assert parse(body["start_time"]).astimezone(timezone.utc).hour == 4


async def test_bad_time_format_explains_what_to_type(api, make_user):
    staff = await make_user("staff")

    response = await api.post("/api/workshops/create", headers=staff["headers"], json={
        "title": "Bad time",
        "start_time": "next friday",
        "end_time": "2030-01-01 12:00",
        "Total_capacity_of_student": 5
    })

    assert response.status_code == 422
    assert "2026-11-20 10:00" in response.text


async def test_list_shows_times_in_ist(api, make_workshop):
    await make_workshop()

    workshops = (await api.get("/api/workshops/Upcoming_Workshops")).json()

    assert workshops[0]["start_time"].endswith("+05:30")
