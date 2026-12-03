import pytest
"""
Fire many requests at the same time and check that the seat count
never goes wrong (no overbooking, no lost seats, no double promotion).
"""

import asyncio

from app.database import database
from bson import ObjectId

from tests.helpers import cancel, register, seats_taken


pytestmark = pytest.mark.anyio


async def confirmed_count(workshop_id: str) -> int:
    return await database.registrations.count_documents({
        "workshop_id": ObjectId(workshop_id), "status": "confirmed"
    })


async def test_many_users_racing_for_few_seats(api, make_user, make_workshop):
    capacity, n_users = 5, 30
    workshop = await make_workshop(capacity=capacity)
    users = [await make_user() for _ in range(n_users)]

    responses = await asyncio.gather(*[
        register(api, workshop["id"], u) for u in users
    ])

    assert all(r.status_code == 201 for r in responses)
    statuses = [r.json()["status"] for r in responses]
    assert statuses.count("confirmed") == capacity
    assert statuses.count("waitlisted") == n_users - capacity

    assert await seats_taken(workshop["id"]) == capacity
    assert await confirmed_count(workshop["id"]) == capacity

    # Waiting list positions are 1..N with no gaps or duplicates
    positions = []
    for user in users:
        mine = (await api.get("/api/registrations/me", headers=user["headers"])).json()
        if mine[0]["status"] == "waitlisted":
            positions.append(mine[0]["waitlist_position"])
    assert sorted(positions) == list(range(1, n_users - capacity + 1))


async def test_same_user_double_click(api, make_user, make_workshop):
    user = await make_user()
    workshop = await make_workshop(capacity=5)

    responses = await asyncio.gather(*[
        register(api, workshop["id"], user) for _ in range(10)
    ])

    codes = sorted(r.status_code for r in responses)
    assert codes == [201] + [409] * 9
    assert await seats_taken(workshop["id"]) == 1
    assert await database.registrations.count_documents({
        "workshop_id": ObjectId(workshop["id"])
    }) == 1


async def test_concurrent_cancellations_promote_in_order(
    api, make_user, make_workshop
):
    capacity = 3
    workshop = await make_workshop(capacity=capacity)
    users = [await make_user() for _ in range(10)]
    for user in users:  # sequential, so the queue order is known
        await register(api, workshop["id"], user)

    responses = await asyncio.gather(*[
        cancel(api, workshop["id"], u) for u in users[:capacity]
    ])

    assert all(r.status_code == 200 for r in responses)
    assert await seats_taken(workshop["id"]) == capacity
    assert await confirmed_count(workshop["id"]) == capacity

    confirmed_ids = {
        str(r["user_id"]) async for r in database.registrations.find({
            "workshop_id": ObjectId(workshop["id"]), "status": "confirmed"
        })
    }
    assert confirmed_ids == {u["id"] for u in users[capacity:capacity * 2]}


async def test_same_user_cancels_twice_at_once(api, make_user, make_workshop):
    workshop = await make_workshop(capacity=1)
    holder, waiting = await make_user(), await make_user()
    await register(api, workshop["id"], holder)
    await register(api, workshop["id"], waiting)

    responses = await asyncio.gather(*[
        cancel(api, workshop["id"], holder) for _ in range(5)
    ])

    codes = sorted(r.status_code for r in responses)
    assert codes == [200] + [404] * 4
    assert await seats_taken(workshop["id"]) == 1
    assert await confirmed_count(workshop["id"]) == 1


async def test_mixed_registrations_and_cancellations(
    api, make_user, make_workshop
):

    capacity = 4
    workshop = await make_workshop(capacity=capacity)
    early = [await make_user() for _ in range(6)]
    for user in early:
        await register(api, workshop["id"], user)
    late = [await make_user() for _ in range(10)]

    await asyncio.gather(
        *[cancel(api, workshop["id"], u) for u in early],
        *[register(api, workshop["id"], u) for u in late]
    )

    # Whatever the interleaving, the seat count must match reality
    # and no free seat may be left while people are waiting
    confirmed = await confirmed_count(workshop["id"])
    waiting = await database.waiting_list.count_documents({
        "workshop_id": ObjectId(workshop["id"])
    })
    assert await seats_taken(workshop["id"]) == confirmed
    assert confirmed == min(capacity, confirmed + waiting)
    assert confirmed + waiting == len(late)
