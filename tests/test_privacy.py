"""A person sees their own registrations and waiting-list places,
and cannot see or change anyone else's."""

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from bson import ObjectId

from app.database import database
from tests.helpers import cancel, register


pytestmark = pytest.mark.anyio


async def my_registrations(api, user):
    response = await api.get("/api/registrations/me", headers=user["headers"])
    assert response.status_code == 200
    return response.json()


@pytest.fixture
async def alice_setup(api, make_user, make_workshop):
    """Alice holds a seat in one workshop and a waiting place in another."""
    staff = await make_user("staff")
    base = datetime.now(timezone.utc) + timedelta(days=3)
    seat_ws = await make_workshop(capacity=5, start=base, staff=staff)
    full_ws = await make_workshop(capacity=1, start=base + timedelta(days=1), staff=staff)

    alice = await make_user()
    await register(api, full_ws["id"], await make_user())   # fills full_ws
    assert (await register(api, seat_ws["id"], alice)).json()["status"] == "confirmed"
    assert (await register(api, full_ws["id"], alice)).json()["status"] == "waitlisted"

    return alice, seat_ws, full_ws


async def test_user_sees_own_seats_and_waiting_places(api, alice_setup):
    alice, seat_ws, full_ws = alice_setup

    mine = {r["workshop_id"]: r for r in await my_registrations(api, alice)}

    assert set(mine) == {seat_ws["id"], full_ws["id"]}
    assert mine[seat_ws["id"]]["status"] == "confirmed"
    assert mine[full_ws["id"]]["status"] == "waitlisted"
    assert mine[full_ws["id"]]["waitlist_position"] == 1


async def test_other_user_sees_nothing_of_alices(api, make_user, alice_setup):
    bob = await make_user()

    assert await my_registrations(api, bob) == []


async def test_lists_never_mix_users(api, make_user, alice_setup):
    alice, seat_ws, full_ws = alice_setup
    bob = await make_user()
    await register(api, seat_ws["id"], bob)
    await register(api, full_ws["id"], bob)

    bobs = await my_registrations(api, bob)
    alices = await my_registrations(api, alice)

    assert len(bobs) == 2 and len(alices) == 2
    assert not {r["id"] for r in bobs} & {r["id"] for r in alices}
    # Bob is behind Alice in the queue, and each only sees their own place
    assert {r["workshop_id"]: r["waitlist_position"] for r in bobs}[full_ws["id"]] == 2
    assert {r["workshop_id"]: r["waitlist_position"] for r in alices}[full_ws["id"]] == 1


async def test_other_user_cannot_cancel_alices_seat_or_place(
    api, make_user, alice_setup
):
    alice, seat_ws, full_ws = alice_setup
    bob = await make_user()
    before = await my_registrations(api, alice)

    # Bob "cancelling" these workshops only ever looks for Bob's own entries
    assert (await cancel(api, seat_ws["id"], bob)).status_code == 404
    assert (await cancel(api, full_ws["id"], bob)).status_code == 404

    assert await my_registrations(api, alice) == before


async def test_forged_token_for_alice_is_rejected(api, alice_setup):
    alice, _, _ = alice_setup
    forged = jwt.encode(
        {
            "sub": alice["id"],
            "role": "user",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5)
        },
        "an-attacker-guessed-secret-that-is-not-the-real-one",
        algorithm="HS256"
    )

    response = await api.get(
        "/api/registrations/me", headers={"Authorization": f"Bearer {forged}"}
    )

    assert response.status_code == 401


async def test_public_workshop_data_contains_no_people(api, alice_setup):
    _, seat_ws, full_ws = alice_setup

    for path in ("/api/workshops/Upcoming_Workshops", f"/api/workshops/{full_ws['id']}"):
        body = (await api.get(path)).text
        assert "@gmail.com" not in body
        assert "user_id" not in body
