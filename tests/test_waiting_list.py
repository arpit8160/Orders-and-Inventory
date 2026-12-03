"""The waiting list is its own collection: one entry per person waiting."""

import asyncio
from datetime import datetime, timezone

import pytest
from bson import ObjectId

from app.database import database
from app.services.registration_service import migrate_waitlisted_registrations
from tests.helpers import cancel, register, seats_taken


pytestmark = pytest.mark.anyio


async def queue(workshop_id: str) -> list[str]:
    """User IDs in the waiting list, in queue order."""
    entries = await database.waiting_list.find(
        {"workshop_id": ObjectId(workshop_id)}
    ).sort([("joined_at", 1), ("_id", 1)]).to_list(length=None)
    return [str(e["user_id"]) for e in entries]


async def registration_of(user: dict, workshop_id: str):
    return await database.registrations.find_one({
        "user_id": ObjectId(user["id"]), "workshop_id": ObjectId(workshop_id)
    })


async def test_full_workshop_adds_to_waiting_list_collection(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    seated, waiting = await make_user(), await make_user()
    await register(api, workshop["id"], seated)

    response = await register(api, workshop["id"], waiting)

    assert response.status_code == 201
    assert response.json()["status"] == "waitlisted"
    assert response.json()["waitlist_position"] == 1
    # Stored in waiting_list, not in registrations
    assert await queue(workshop["id"]) == [waiting["id"]]
    assert await registration_of(waiting, workshop["id"]) is None
    assert (await registration_of(seated, workshop["id"]))["status"] == "confirmed"


async def test_promotion_moves_first_in_queue_to_registrations(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    seated, first, second = [await make_user() for _ in range(3)]
    for user in (seated, first, second):
        await register(api, workshop["id"], user)

    await cancel(api, workshop["id"], seated)

    assert await queue(workshop["id"]) == [second["id"]]
    promoted = await registration_of(first, workshop["id"])
    assert promoted["status"] == "confirmed"
    assert promoted["promoted_at"] is not None
    assert await seats_taken(workshop["id"]) == 1

    mine = (await api.get("/api/registrations/me", headers=second["headers"])).json()
    assert mine[0]["status"] == "waitlisted"
    assert mine[0]["waitlist_position"] == 1


async def test_cancel_waiting_place_removes_entry(api, make_user, make_workshop):
    workshop = await make_workshop(capacity=1)
    seated, waiting = await make_user(), await make_user()
    await register(api, workshop["id"], seated)
    await register(api, workshop["id"], waiting)

    response = await cancel(api, workshop["id"], waiting)

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert await queue(workshop["id"]) == []
    assert await seats_taken(workshop["id"]) == 1


async def test_cannot_join_waiting_list_twice(api, make_user, make_workshop):
    workshop = await make_workshop(capacity=1)
    await register(api, workshop["id"], await make_user())
    waiting = await make_user()
    await register(api, workshop["id"], waiting)

    response = await register(api, workshop["id"], waiting)

    assert response.status_code == 409
    assert await queue(workshop["id"]) == [waiting["id"]]


async def test_double_click_on_full_workshop_joins_once(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    await register(api, workshop["id"], await make_user())
    user = await make_user()

    responses = await asyncio.gather(*[
        register(api, workshop["id"], user) for _ in range(10)
    ])

    assert sorted(r.status_code for r in responses) == [201] + [409] * 9
    assert await queue(workshop["id"]) == [user["id"]]


async def test_double_click_on_last_seat_never_both_seated_and_waiting(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    user = await make_user()

    responses = await asyncio.gather(*[
        register(api, workshop["id"], user) for _ in range(10)
    ])

    assert sorted(r.status_code for r in responses) == [201] + [409] * 9
    assert (await registration_of(user, workshop["id"]))["status"] == "confirmed"
    assert await queue(workshop["id"]) == []
    assert await seats_taken(workshop["id"]) == 1


async def test_rejoin_after_leaving_queue_goes_to_back(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    await register(api, workshop["id"], await make_user())
    a, b = await make_user(), await make_user()
    await register(api, workshop["id"], a)
    await register(api, workshop["id"], b)

    await cancel(api, workshop["id"], a)
    response = await register(api, workshop["id"], a)

    assert response.json()["waitlist_position"] == 2
    assert await queue(workshop["id"]) == [b["id"], a["id"]]


async def test_old_waitlisted_registrations_are_migrated(api, make_user, make_workshop):
    workshop = await make_workshop(capacity=1)
    user = await make_user()
    joined = datetime.now(timezone.utc).replace(microsecond=0)
    await database.registrations.insert_one({
        "_id": ObjectId(),
        "user_id": ObjectId(user["id"]),
        "workshop_id": ObjectId(workshop["id"]),
        "status": "waitlisted",
        "registered_at": joined,
        "promoted_at": None,
        "cancelled_at": None
    })

    await migrate_waitlisted_registrations()

    assert await registration_of(user, workshop["id"]) is None
    entry = await database.waiting_list.find_one({"user_id": ObjectId(user["id"])})
    assert entry["joined_at"] == joined


async def test_promoted_person_is_told_in_log(
    api, make_user, make_workshop, caplog
):
    workshop = await make_workshop(capacity=1)
    seated, waiting = await make_user(), await make_user()
    await register(api, workshop["id"], seated)
    await register(api, workshop["id"], waiting)

    with caplog.at_level("INFO", logger="app.notifications"):
        response = await cancel(api, workshop["id"], seated)

    assert response.status_code == 200
    assert (await registration_of(waiting, workshop["id"]))["status"] == "confirmed"

    notices = [r.getMessage() for r in caplog.records if r.name == "app.notifications"]
    assert len(notices) == 1
    assert waiting["email"] in notices[0]
    assert workshop["title"] in notices[0]


async def test_cancelling_other_workshop_does_not_promote(
    api, make_user, make_workshop
):
    """The mix-up seen in practice: cancelling workshop A never touches B's queue."""
    staff = await make_user("staff")
    from datetime import timedelta
    a = await make_workshop(capacity=5, staff=staff)
    b_start = datetime.now(timezone.utc) + timedelta(days=5)
    b = await make_workshop(capacity=1, start=b_start, staff=staff)
    holder, waiting = await make_user(), await make_user()
    await register(api, a["id"], holder)
    await register(api, b["id"], holder)
    await register(api, b["id"], waiting)

    await cancel(api, a["id"], holder)

    assert await queue(b["id"]) == [waiting["id"]]
    assert (await registration_of(holder, b["id"]))["status"] == "confirmed"


async def test_promoted_registration_is_dated_at_enrollment(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    seated, waiting = await make_user(), await make_user()
    await register(api, workshop["id"], seated)
    await register(api, workshop["id"], waiting)
    joined = (await database.waiting_list.find_one(
        {"user_id": ObjectId(waiting["id"])}
    ))["joined_at"]

    await cancel(api, workshop["id"], seated)

    registration = await registration_of(waiting, workshop["id"])
    # registered_at = the instant they moved into registrations
    assert registration["registered_at"] == registration["promoted_at"]
    assert registration["registered_at"] > joined
    # when they joined the queue is kept as history
    assert registration["waitlist_joined_at"] == joined

    mine = (await api.get("/api/registrations/me", headers=waiting["headers"])).json()
    assert mine[0]["status"] == "confirmed"
    assert mine[0]["registered_at"] == mine[0]["promoted_at"]
    assert mine[0]["waitlist_joined_at"] is not None
