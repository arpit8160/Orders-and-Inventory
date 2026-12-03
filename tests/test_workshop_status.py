"""All workshops live in one collection; `status` changes as time passes."""

from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId

from app.database import database
from app.services import workshop_service
from tests.helpers import (
    cancel,
    register,
    seats_taken,
    set_workshop_fields,
    workshop_status
)


pytestmark = pytest.mark.anyio


async def book_one_seat(api, make_user, workshop_id: str):
    """A workshop only becomes current if at least 1 seat is booked."""
    response = await register(api, workshop_id, await make_user())
    assert response.status_code == 201, response.text


async def make_started(workshop_id: str, ended: bool = False):
    now = datetime.now(timezone.utc)
    if ended:
        start, end = now - timedelta(hours=3), now - timedelta(hours=1)
    else:
        start, end = now - timedelta(minutes=30), now + timedelta(minutes=30)
    await set_workshop_fields(workshop_id, start_time=start, end_time=end)


async def test_new_workshop_is_upcoming(make_workshop):
    workshop = await make_workshop()

    assert workshop["status"] == "upcoming"
    assert await workshop_status(workshop["id"]) == "upcoming"


async def test_all_workshops_share_one_collection(api, make_user, make_workshop):
    upcoming = await make_workshop()
    running = await make_workshop()
    finished = await make_workshop()
    await book_one_seat(api, make_user, running["id"])
    await make_started(running["id"])
    await make_started(finished["id"], ended=True)
    await workshop_service.sync_workshop_statuses()

    assert await database.workshops.count_documents({}) == 3
    statuses = {
        str(doc["_id"]): doc["status"]
        async for doc in database.workshops.find({}, {"status": 1})
    }
    assert statuses == {
        upcoming["id"]: "upcoming",
        running["id"]: "current",
        finished["id"]: "ended",
    }

    names = await database.list_collection_names()
    for old in ("upcoming_workshops", "current_workshops", "end_workshops"):
        assert old not in names


async def test_status_changes_upcoming_to_current(api, make_user, make_workshop):
    workshop = await make_workshop()
    await book_one_seat(api, make_user, workshop["id"])

    await make_started(workshop["id"])
    current = (await api.get("/api/workshops/current_Workshops")).json()

    assert await workshop_status(workshop["id"]) == "current"
    assert [w["id"] for w in current] == [workshop["id"]]
    assert current[0]["status"] == "current"


async def test_status_changes_current_to_ended(api, make_user, make_workshop):
    workshop = await make_workshop()
    await book_one_seat(api, make_user, workshop["id"])

    # running first...
    await make_started(workshop["id"])
    await api.get("/api/workshops/current_Workshops")
    assert await workshop_status(workshop["id"]) == "current"

    # ...then it ends
    await make_started(workshop["id"], ended=True)
    ended = (await api.get("/api/workshops/ended_Workshops")).json()
    current = (await api.get("/api/workshops/current_Workshops")).json()
    upcoming = (await api.get("/api/workshops/Upcoming_Workshops")).json()

    assert await workshop_status(workshop["id"]) == "ended"
    assert [w["id"] for w in ended] == [workshop["id"]]
    assert current == []
    assert upcoming == []

    # Still reachable by ID after it has ended
    response = await api.get(f"/api/workshops/{workshop['id']}")
    assert response.status_code == 200
    assert response.json()["status"] == "ended"


async def test_finished_workshop_skips_straight_to_ended(api, make_workshop):
    workshop = await make_workshop()

    await make_started(workshop["id"], ended=True)
    ended = (await api.get("/api/workshops/ended_Workshops")).json()

    assert await workshop_status(workshop["id"]) == "ended"
    assert [w["id"] for w in ended] == [workshop["id"]]


async def test_status_change_keeps_seats_and_registrations(
    api, make_user, make_workshop
):
    user = await make_user()
    workshop = await make_workshop(capacity=3)
    await register(api, workshop["id"], user)

    await make_started(workshop["id"])
    current = (await api.get("/api/workshops/current_Workshops")).json()

    assert [w["id"] for w in current] == [workshop["id"]]
    assert current[0]["seats_taken"] == 1
    assert await seats_taken(workshop["id"]) == 1

    mine = (await api.get("/api/registrations/me", headers=user["headers"])).json()
    assert mine[0]["workshop_id"] == workshop["id"]
    assert mine[0]["status"] == "confirmed"


async def test_started_workshop_takes_no_bookings(api, make_user, make_workshop):
    workshop = await make_workshop(capacity=3)

    # Status still says upcoming, but the time has passed: sync before
    # booking must stop the seat being taken
    await make_started(workshop["id"])
    started = await workshop_service.workshops.find_one(
        {"_id": ObjectId(workshop["id"])}
    )
    await set_workshop_fields(
        workshop["id"], registration_deadline=started["start_time"]
    )

    response = await register(api, workshop["id"], await make_user())

    assert response.status_code == 400
    assert await seats_taken(workshop["id"]) == 0


async def test_upcoming_current_and_ended_lists_are_separate(
    api, make_user, make_workshop
):
    upcoming = await make_workshop()
    running = await make_workshop()
    finished = await make_workshop()
    await book_one_seat(api, make_user, running["id"])
    await make_started(running["id"])
    await make_started(finished["id"], ended=True)

    lists = {
        name: [w["id"] for w in (await api.get(path)).json()]
        for name, path in [
            ("upcoming", "/api/workshops/Upcoming_Workshops"),
            ("current", "/api/workshops/current_Workshops"),
            ("ended", "/api/workshops/ended_Workshops"),
        ]
    }

    assert lists == {
        "upcoming": [upcoming["id"]],
        "current": [running["id"]],
        "ended": [finished["id"]],
    }


# ==================================
# A workshop only runs if at least 1 seat is booked
# ==================================

async def test_workshop_with_no_bookings_goes_straight_to_ended(
    api, make_workshop
):
    workshop = await make_workshop()

    # Start time reached, end time still in the future, nobody booked
    await make_started(workshop["id"])

    current = (await api.get("/api/workshops/current_Workshops")).json()
    ended = (await api.get("/api/workshops/ended_Workshops")).json()

    assert await workshop_status(workshop["id"]) == "ended"
    assert current == []
    assert [w["id"] for w in ended] == [workshop["id"]]


async def test_workshop_with_one_booking_starts(api, make_user, make_workshop):
    workshop = await make_workshop(capacity=10)
    await book_one_seat(api, make_user, workshop["id"])

    await make_started(workshop["id"])

    current = (await api.get("/api/workshops/current_Workshops")).json()

    assert await workshop_status(workshop["id"]) == "current"
    assert [w["id"] for w in current] == [workshop["id"]]


async def test_workshop_where_everyone_cancelled_goes_to_ended(
    api, make_user, make_workshop
):
    workshop = await make_workshop()
    user = await make_user()
    await register(api, workshop["id"], user)
    await cancel(api, workshop["id"], user)

    await make_started(workshop["id"])

    assert (await api.get(f"/api/workshops/{workshop['id']}")).json()["status"] == "ended"


# ==================================
# Startup migration from the old per-status collections
# ==================================

def old_workshop(start: datetime, end: datetime, seats: int = 0) -> dict:
    return {
        "_id": ObjectId(),
        "title": "Old workshop",
        "start_time": start,
        "end_time": end,
        "capacity": 10,
        "seats_taken": seats,
        "created_by": ObjectId(),
        "created_at": start - timedelta(days=5)
    }


async def test_old_collections_are_merged_with_status(api):
    now = datetime.now(timezone.utc)

    up = old_workshop(now + timedelta(days=2), now + timedelta(days=2, hours=2), 4)
    cur = old_workshop(now - timedelta(hours=1), now + timedelta(hours=1), 2)
    end = old_workshop(now - timedelta(days=2), now - timedelta(days=2) + timedelta(hours=2), 7)
    past = old_workshop(now - timedelta(days=9), now - timedelta(days=9) + timedelta(hours=2))

    await database.upcoming_workshops.insert_one(up)
    await database.current_workshops.insert_one(cur)
    await database.end_workshops.insert_one(end)
    await database.past_workshops.insert_one(past)

    await workshop_service.migrate_old_workshop_collections()

    assert await workshop_status(str(up["_id"])) == "upcoming"
    assert await workshop_status(str(cur["_id"])) == "current"
    assert await workshop_status(str(end["_id"])) == "ended"
    assert await workshop_status(str(past["_id"])) == "ended"
    assert await seats_taken(str(up["_id"])) == 4
    assert await seats_taken(str(end["_id"])) == 7

    names = await database.list_collection_names()
    for old in ("upcoming_workshops", "current_workshops",
                "end_workshops", "past_workshops"):
        assert old not in names


async def test_migration_fixes_wrong_old_collection(api):
    """A workshop left in the old upcoming collection after it ended."""
    now = datetime.now(timezone.utc)
    stale = old_workshop(now - timedelta(days=1), now - timedelta(hours=20))
    await database.upcoming_workshops.insert_one(stale)

    await workshop_service.migrate_old_workshop_collections()

    assert await workshop_status(str(stale["_id"])) == "ended"


async def test_workshop_without_status_gets_one(api):
    now = datetime.now(timezone.utc)
    legacy = old_workshop(now + timedelta(days=2), now + timedelta(days=2, hours=2))
    await database.workshops.insert_one(legacy)

    await workshop_service.migrate_old_workshop_collections()

    assert await workshop_status(str(legacy["_id"])) == "upcoming"


async def test_migration_can_run_twice(api):
    now = datetime.now(timezone.utc)
    up = old_workshop(now + timedelta(days=2), now + timedelta(days=2, hours=2))
    await database.upcoming_workshops.insert_one(up)

    await workshop_service.migrate_old_workshop_collections()
    await workshop_service.migrate_old_workshop_collections()

    assert await database.workshops.count_documents({}) == 1
