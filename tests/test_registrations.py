import pytest
from datetime import datetime, timedelta, timezone

from tests.helpers import (
    cancel,
    register,
    seats_taken,
    set_workshop_fields,
    status_of
)


pytestmark = pytest.mark.anyio


async def test_register_confirms_seat(api, make_user, make_workshop):
    user = await make_user()
    workshop = await make_workshop(capacity=2)

    response = await register(api, workshop["id"], user)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "confirmed"
    assert body["waitlist_position"] is None
    assert await seats_taken(workshop["id"]) == 1


async def test_duplicate_registration_rejected(api, make_user, make_workshop):
    user = await make_user()
    workshop = await make_workshop()

    await register(api, workshop["id"], user)
    response = await register(api, workshop["id"], user)

    assert response.status_code == 409
    assert await seats_taken(workshop["id"]) == 1


async def test_full_workshop_puts_users_on_waitlist_in_order(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    users = [await make_user() for _ in range(3)]

    results = [(await register(api, workshop["id"], u)).json() for u in users]

    assert [r["status"] for r in results] == ["confirmed", "waitlisted", "waitlisted"]
    assert [r["waitlist_position"] for r in results] == [None, 1, 2]
    assert await seats_taken(workshop["id"]) == 1


async def test_cancel_confirmed_promotes_first_waitlisted(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    first, second, third = [await make_user() for _ in range(3)]
    for user in (first, second, third):
        await register(api, workshop["id"], user)

    response = await cancel(api, workshop["id"], first)

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"

    promoted = await status_of(second, workshop["id"])
    assert promoted["status"] == "confirmed"
    assert promoted["promoted_at"] is not None

    my_regs = (await api.get("/api/registrations/me", headers=third["headers"])).json()
    assert my_regs[0]["status"] == "waitlisted"
    assert my_regs[0]["waitlist_position"] == 1

    assert await seats_taken(workshop["id"]) == 1


async def test_cancel_without_waitlist_frees_seat(api, make_user, make_workshop):
    user = await make_user()
    workshop = await make_workshop(capacity=1)
    await register(api, workshop["id"], user)

    await cancel(api, workshop["id"], user)

    assert await seats_taken(workshop["id"]) == 0
    detail = (await api.get(f"/api/workshops/{workshop['id']}")).json()
    assert detail["available_seats"] == 1


async def test_cancel_waitlisted_does_not_change_seats(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    confirmed, waiting = await make_user(), await make_user()
    await register(api, workshop["id"], confirmed)
    await register(api, workshop["id"], waiting)

    response = await cancel(api, workshop["id"], waiting)

    assert response.status_code == 200
    assert (await status_of(confirmed, workshop["id"]))["status"] == "confirmed"
    assert await seats_taken(workshop["id"]) == 1


async def test_cancel_without_registration(api, make_user, make_workshop):
    user = await make_user()
    workshop = await make_workshop()

    response = await cancel(api, workshop["id"], user)

    assert response.status_code == 404


async def test_cancel_twice(api, make_user, make_workshop):
    user = await make_user()
    workshop = await make_workshop()
    await register(api, workshop["id"], user)

    assert (await cancel(api, workshop["id"], user)).status_code == 200
    assert (await cancel(api, workshop["id"], user)).status_code == 404
    assert await seats_taken(workshop["id"]) == 0


async def test_reregister_after_cancel_goes_to_back_of_queue(
    api, make_user, make_workshop
):
    workshop = await make_workshop(capacity=1)
    first, second = await make_user(), await make_user()
    await register(api, workshop["id"], first)
    await register(api, workshop["id"], second)

    await cancel(api, workshop["id"], first)
    response = await register(api, workshop["id"], first)

    assert response.status_code == 201
    assert response.json()["status"] == "waitlisted"
    assert response.json()["waitlist_position"] == 1
    assert (await status_of(second, workshop["id"]))["status"] == "confirmed"


async def test_overlapping_workshop_rejected(api, make_user, make_workshop):
    user = await make_user()
    staff = await make_user("staff")
    base = (datetime.now(timezone.utc) + timedelta(days=2)).replace(microsecond=0)

    morning = await make_workshop(start=base, hours=2, staff=staff)          # 0h-2h
    overlapping = await make_workshop(start=base + timedelta(hours=1), staff=staff)  # 1h-3h
    back_to_back = await make_workshop(start=base + timedelta(hours=2), staff=staff)  # 2h-4h

    assert (await register(api, morning["id"], user)).status_code == 201

    response = await register(api, overlapping["id"], user)
    assert response.status_code == 409
    assert "overlaps" in response.json()["detail"]

    # Ending exactly when the next one starts is not an overlap
    assert (await register(api, back_to_back["id"], user)).status_code == 201


async def test_waitlisted_registration_counts_for_overlap(
    api, make_user, make_workshop
):

    staff = await make_user("staff")
    base = datetime.now(timezone.utc) + timedelta(days=2)
    full = await make_workshop(capacity=1, start=base, staff=staff)
    clash = await make_workshop(start=base + timedelta(minutes=30), staff=staff)

    await register(api, full["id"], await make_user())
    user = await make_user()
    assert (await register(api, full["id"], user)).json()["status"] == "waitlisted"

    assert (await register(api, clash["id"], user)).status_code == 409


async def test_overlap_ignored_after_cancel(api, make_user, make_workshop):
    user = await make_user()
    staff = await make_user("staff")
    base = datetime.now(timezone.utc) + timedelta(days=2)
    first = await make_workshop(start=base, staff=staff)
    second = await make_workshop(start=base + timedelta(minutes=30), staff=staff)

    await register(api, first["id"], user)
    await cancel(api, first["id"], user)

    assert (await register(api, second["id"], user)).status_code == 201


async def test_registration_after_deadline_rejected(api, make_user, make_workshop):
    user = await make_user()
    workshop = await make_workshop()
    await set_workshop_fields(
        workshop["id"],
        registration_deadline=datetime.now(timezone.utc) - timedelta(minutes=1)
    )

    response = await register(api, workshop["id"], user)

    assert response.status_code == 400
    assert "deadline" in response.json()["detail"].lower()


async def test_registration_before_deadline_allowed(api, make_user, make_workshop):
    user = await make_user()
    start = datetime.now(timezone.utc) + timedelta(days=3)
    workshop = await make_workshop(
        start=start, registration_deadline=start - timedelta(days=1)
    )

    assert (await register(api, workshop["id"], user)).status_code == 201


async def test_cancel_after_start_rejected(api, make_user, make_workshop):
    user = await make_user()
    workshop = await make_workshop()
    await register(api, workshop["id"], user)
    now = datetime.now(timezone.utc)
    await set_workshop_fields(
        workshop["id"],
        start_time=now - timedelta(minutes=5),
        end_time=now + timedelta(hours=1)
    )

    response = await cancel(api, workshop["id"], user)

    assert response.status_code == 400
    assert await seats_taken(workshop["id"]) == 1


async def test_register_bad_workshop_ids(api, make_user):
    user = await make_user()

    assert (await register(api, "not-an-id", user)).status_code == 400
    assert (await register(api, "000000000000000000000000", user)).status_code == 404


async def test_my_registrations(api, make_user, make_workshop):
    user = await make_user()
    staff = await make_user("staff")
    base = datetime.now(timezone.utc) + timedelta(days=2)
    first = await make_workshop(start=base, staff=staff)
    second = await make_workshop(start=base + timedelta(days=1), staff=staff)
    await register(api, first["id"], user)
    await register(api, second["id"], user)
    await cancel(api, first["id"], user)

    response = await api.get("/api/registrations/me", headers=user["headers"])

    statuses = {r["workshop_id"]: r["status"] for r in response.json()}
    assert statuses == {first["id"]: "cancelled", second["id"]: "confirmed"}


async def test_queue_order_as_each_person_sees_it(api, make_user, make_workshop):
    workshop = await make_workshop(capacity=1)
    users = [await make_user() for _ in range(3)]
    for user in users:
        await register(api, workshop["id"], user)

    views = [
        (await api.get("/api/registrations/me", headers=u["headers"])).json()[0]
        for u in users
    ]

    assert [v["status"] for v in views] == ["confirmed", "waitlisted", "waitlisted"]
    assert [v["waitlist_position"] for v in views] == [None, 1, 2]
