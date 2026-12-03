"""
Registration logic: atomic seat booking, waiting list, cancellation,
automatic promotion, overlap checks and deadlines.

Collections:
    registrations  - people holding a seat (CONFIRMED) and cancelled history
    waiting_list   - people waiting for a seat, one entry per user+workshop,
                     queue order = (joined_at, _id)

Seat counting rule:
    workshop.seats_taken == number of CONFIRMED registrations.

Seats are only ever taken with a single conditional update
(seats_taken < capacity), so two requests can never both get the
last seat, even without transactions.
"""

import asyncio
import logging
from datetime import datetime, timezone

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo import ASCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.database import database
from app.models.registration import (
    ACTIVE_STATUSES,
    CANCELLED,
    CONFIRMED,
    PENDING,
    WAITLISTED,
    create_registration_document
)
from app.models.waiting_list import create_waiting_list_entry
from app.models.workshop import UPCOMING
from app.services.workshop_service import (
    find_workshop,
    find_workshops,
    workshops
)


registrations = database.registrations
waiting_list = database.waiting_list

QUEUE_ORDER = [("joined_at", ASCENDING), ("_id", ASCENDING)]

# Stand-in for SMS / email: one log line per notification
notification_logger = logging.getLogger("app.notifications")

# How long a register request waits for an in-flight promotion to finish
PROMOTION_WAIT_STEPS = 50
PROMOTION_WAIT_SECONDS = 0.05


def _now():
    return datetime.now(timezone.utc)


def get_registration_deadline(workshop: dict) -> datetime:
    return workshop.get("registration_deadline") or workshop["start_time"]


def _already_registered():
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="You are already registered for this workshop"
    )


async def get_workshop_or_404(workshop_id: str) -> dict:

    if not ObjectId.is_valid(workshop_id):
        raise HTTPException(
            status_code=400,
            detail="Invalid workshop ID"
        )

    workshop = await find_workshop(ObjectId(workshop_id))

    if not workshop:
        raise HTTPException(
            status_code=404,
            detail="Workshop not found"
        )

    return workshop


# ==================================
# Seat helpers (atomic)
# ==================================

async def _reserve_seat(workshop_id: ObjectId) -> bool:
    """Take one seat only if one is free. Atomic.

    Only upcoming workshops take bookings.
    """

    result = await workshops.update_one(
        {
            "_id": workshop_id,
            "status": UPCOMING,
            "$expr": {"$lt": ["$seats_taken", "$capacity"]}
        },
        {"$inc": {"seats_taken": 1}}
    )

    return result.modified_count == 1


async def _release_seat(workshop_id: ObjectId):

    await workshops.update_one(
        {"_id": workshop_id, "status": UPCOMING, "seats_taken": {"$gt": 0}},
        {"$inc": {"seats_taken": -1}}
    )


async def _claim_seat_registration(
    user_id: ObjectId,
    workshop_id: ObjectId,
    registered_at: datetime,
    promoted_at: datetime | None = None,
    waitlist_joined_at: datetime | None = None
) -> dict | None:
    """
    Create a CONFIRMED registration for a seat that has already been
    reserved, or reuse a previously cancelled one (user + workshop is a
    unique index). If the user has a PENDING lock open (a register click
    in progress) the seat goes to them and that request sees it.
    Returns None if the user already holds a seat.
    """

    fields = {
        "status": CONFIRMED,
        "registered_at": registered_at,
        "promoted_at": promoted_at,
        "waitlist_joined_at": waitlist_joined_at,
        "cancelled_at": None
    }

    while True:

        existing = await registrations.find_one({
            "user_id": user_id,
            "workshop_id": workshop_id
        })

        if existing:

            if existing["status"] not in (CANCELLED, PENDING):
                return None

            updated = await registrations.find_one_and_update(
                {
                    "_id": existing["_id"],
                    "status": {"$in": [CANCELLED, PENDING]}
                },
                {"$set": fields},
                return_document=ReturnDocument.AFTER
            )

            if updated is not None:
                return updated

            continue  # changed underneath us (e.g. lock released): re-check

        registration = {
            **create_registration_document(user_id, workshop_id, registered_at),
            **fields
        }

        try:
            await registrations.insert_one(registration)

        except DuplicateKeyError:
            continue  # created concurrently: re-check

        return registration


async def _promote_next(workshop_id: ObjectId) -> dict | None:
    """
    Give an already-reserved seat to the first person in the waiting list.

    Two steps so other requests can always see what is happening:
      1. atomically mark the first entry as `promoting` (so two
         cancellations can never pick the same person)
      2. write their confirmed registration, then delete the entry
    """

    while True:

        entry = await waiting_list.find_one_and_update(
            {"workshop_id": workshop_id, "promoting": {"$ne": True}},
            {"$set": {"promoting": True}},
            sort=QUEUE_ORDER,
            return_document=ReturnDocument.AFTER
        )

        if entry is None:
            return None

        # Enrolled this instant; keep when they joined the queue as history
        enrolled_at = _now()

        registration = await _claim_seat_registration(
            entry["user_id"],
            workshop_id,
            registered_at=enrolled_at,
            promoted_at=enrolled_at,
            waitlist_joined_at=entry["joined_at"]
        )

        await waiting_list.delete_one({"_id": entry["_id"]})

        if registration is not None:
            await _notify_promoted(registration)
            return registration

        # That person already got a seat another way: try the next one


async def _notify_promoted(registration: dict):
    """Tell the person they got a seat. A log line for now (no SMS/email)."""

    user = await database.users.find_one(
        {"_id": registration["user_id"]}, {"name": 1, "email": 1}
    ) or {}

    workshop = await find_workshop(registration["workshop_id"]) or {}

    notification_logger.info(
        "NOTIFY %s <%s>: a seat opened up in '%s' (starts %s). "
        "You have been moved off the waiting list and your seat is confirmed.",
        user.get("name", "unknown"),
        user.get("email", "unknown"),
        workshop.get("title", "unknown"),
        workshop["start_time"].isoformat() if "start_time" in workshop else "?"
    )


async def fill_open_seats(workshop_id: ObjectId):
    """
    Give any free seats to people on the waiting list.
    Covers the race where a seat frees up while someone
    is being added to the waiting list.
    """

    while await _reserve_seat(workshop_id):

        if await _promote_next(workshop_id) is None:
            await _release_seat(workshop_id)
            break


# ==================================
# Checks
# ==================================

async def _active_workshop_ids(user_id: ObjectId) -> list[ObjectId]:
    """Workshops where the user holds a seat or a waiting-list place."""

    seats = await registrations.find(
        {"user_id": user_id, "status": {"$in": ACTIVE_STATUSES}},
        {"workshop_id": 1}
    ).to_list(length=None)

    waiting = await waiting_list.find(
        {"user_id": user_id},
        {"workshop_id": 1}
    ).to_list(length=None)

    return [doc["workshop_id"] for doc in seats + waiting]


async def _check_not_registered(user_id: ObjectId, workshop_id: ObjectId):

    active_ids = await _active_workshop_ids(user_id)

    if workshop_id in active_ids:
        raise _already_registered()


async def _check_overlap(user_id: ObjectId, workshop: dict):

    other_ids = [
        wid for wid in await _active_workshop_ids(user_id)
        if wid != workshop["_id"]
    ]

    if not other_ids:
        return

    clashes = await find_workshops({
        "_id": {"$in": other_ids},
        "start_time": {"$lt": workshop["end_time"]},
        "end_time": {"$gt": workshop["start_time"]}
    })

    if clashes:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This workshop overlaps with '{clashes[0]['title']}', "
                "which you are already registered for"
            )
        )


# ==================================
# Response builders
# ==================================

async def _queue_position(entry: dict) -> int:

    ahead = await waiting_list.count_documents({
        "workshop_id": entry["workshop_id"],
        "$or": [
            {"joined_at": {"$lt": entry["joined_at"]}},
            {
                "joined_at": entry["joined_at"],
                "_id": {"$lt": entry["_id"]}
            }
        ]
    })

    return ahead + 1


def _registration_response(registration: dict, workshop: dict) -> dict:

    return {
        "id": str(registration["_id"]),
        "workshop_id": str(workshop["_id"]),
        "workshop_title": workshop["title"],
        "workshop_start_time": workshop["start_time"],
        "workshop_end_time": workshop["end_time"],
        "status": registration["status"],
        "waitlist_position": None,
        "registered_at": registration["registered_at"],
        "promoted_at": registration.get("promoted_at"),
        "waitlist_joined_at": registration.get("waitlist_joined_at"),
        "cancelled_at": registration.get("cancelled_at")
    }


async def _waiting_response(
    entry: dict,
    workshop: dict,
    cancelled_at: datetime | None = None
) -> dict:

    return {
        "id": str(entry["_id"]),
        "workshop_id": str(workshop["_id"]),
        "workshop_title": workshop["title"],
        "workshop_start_time": workshop["start_time"],
        "workshop_end_time": workshop["end_time"],
        "status": CANCELLED if cancelled_at else WAITLISTED,
        "waitlist_position": (
            None if cancelled_at else await _queue_position(entry)
        ),
        "registered_at": entry["joined_at"],
        "promoted_at": None,
        "waitlist_joined_at": entry["joined_at"],
        "cancelled_at": cancelled_at
    }


# ==================================
# Public service functions
# ==================================

async def _acquire_lock(
    user_id: ObjectId,
    workshop_id: ObjectId,
    now: datetime
) -> tuple[dict, dict | None]:
    """
    Claim a PENDING registration for user + workshop. The unique index
    on (user_id, workshop_id) means only one register request per person
    per workshop can be in progress at a time.

    Returns (lock, original) where original is the cancelled registration
    that was reused, or None if a new document was created.
    """

    existing = await registrations.find_one({
        "user_id": user_id,
        "workshop_id": workshop_id
    })

    if existing:

        if existing["status"] != CANCELLED:
            raise _already_registered()

        lock = await registrations.find_one_and_update(
            {"_id": existing["_id"], "status": CANCELLED},
            {"$set": {
                "status": PENDING,
                "registered_at": now,
                "promoted_at": None,
                "waitlist_joined_at": None,
                "cancelled_at": None
            }},
            return_document=ReturnDocument.AFTER
        )

        if lock is None:
            raise _already_registered()

        return lock, existing

    lock = create_registration_document(user_id, workshop_id, now)

    try:
        await registrations.insert_one(lock)

    except DuplicateKeyError:
        raise _already_registered()

    return lock, None


async def _release_lock(lock: dict, original: dict | None) -> bool:
    """
    Undo the PENDING lock. Returns False if the lock is no longer
    pending, i.e. a promotion turned it into a confirmed seat meanwhile.
    """

    if original is None:
        result = await registrations.delete_one(
            {"_id": lock["_id"], "status": PENDING}
        )
        return result.deleted_count == 1

    result = await registrations.replace_one(
        {"_id": lock["_id"], "status": PENDING},
        original
    )
    return result.modified_count == 1


async def register_for_workshop(user: dict, workshop_id: str) -> dict:

    workshop = await get_workshop_or_404(workshop_id)
    wid = workshop["_id"]
    user_id = user["_id"]

    now = _now()

    if now >= get_registration_deadline(workshop):
        raise HTTPException(
            status_code=400,
            detail="Registration deadline has passed"
        )

    await _check_not_registered(user_id, wid)
    await _check_overlap(user_id, workshop)

    lock, original = await _acquire_lock(user_id, wid, now)

    # ---------- A seat is free: take it ----------
    if await _reserve_seat(wid):

        result = await registrations.update_one(
            {"_id": lock["_id"], "status": PENDING},
            {"$set": {"status": CONFIRMED}}
        )

        if result.modified_count == 0:
            # A promotion already gave us a seat: return the spare one
            await _release_seat(wid)
            await fill_open_seats(wid)

        # A seat wins over any leftover waiting-list place
        await waiting_list.delete_many({"user_id": user_id, "workshop_id": wid})

        registration = await registrations.find_one({"_id": lock["_id"]})

        return _registration_response(registration, workshop)

    # ---------- Full: join the waiting list ----------
    entry = create_waiting_list_entry(user_id, wid, now)

    try:
        await waiting_list.insert_one(entry)

    except DuplicateKeyError:
        await _release_lock(lock, original)
        raise _already_registered()

    if not await _release_lock(lock, original):
        # Promoted while joining the queue: we hold a seat now
        await waiting_list.delete_one({"_id": entry["_id"]})
        registration = await registrations.find_one({"_id": lock["_id"]})
        return _registration_response(registration, workshop)

    # A seat may have freed up while we were joining the queue
    await fill_open_seats(wid)

    still_waiting = await waiting_list.find_one({"_id": entry["_id"]})

    if still_waiting and not still_waiting.get("promoting"):
        return await _waiting_response(still_waiting, workshop)

    # We are being (or have been) promoted: wait for the seat to be written
    for _ in range(PROMOTION_WAIT_STEPS):

        registration = await registrations.find_one({
            "user_id": user_id,
            "workshop_id": wid,
            "status": CONFIRMED
        })

        if registration:
            return _registration_response(registration, workshop)

        await asyncio.sleep(PROMOTION_WAIT_SECONDS)

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            "Your registration changed while it was being processed. "
            "Check GET /api/registrations/me for its current state."
        )
    )


async def cancel_registration(user: dict, workshop_id: str) -> dict:

    workshop = await get_workshop_or_404(workshop_id)
    wid = workshop["_id"]

    now = _now()

    if now >= workshop["start_time"]:
        raise HTTPException(
            status_code=400,
            detail="Cannot cancel after the workshop has started"
        )

    user_id = user["_id"]

    # ---------- Holding a seat? ----------
    cancelled = await _cancel_seat(user_id, wid, now)

    if cancelled is not None:
        return _registration_response(cancelled, workshop)

    # ---------- On the waiting list? ----------
    entry = await waiting_list.find_one_and_delete({
        "user_id": user_id,
        "workshop_id": wid,
        "promoting": {"$ne": True}
    })

    if entry is not None:
        return await _waiting_response(entry, workshop, cancelled_at=now)

    # ---------- Promoted / being promoted at this very moment? ----------
    # A promotion writes the seat BEFORE deleting the queue entry. So:
    # look at the entry first, then try to cancel a seat. If the entry
    # was already gone when we looked, any seat already existed and the
    # cancel attempt would have found it, so there really is nothing.
    for _ in range(PROMOTION_WAIT_STEPS):

        being_promoted = await waiting_list.find_one(
            {"user_id": user_id, "workshop_id": wid, "promoting": True}
        )

        cancelled = await _cancel_seat(user_id, wid, now)

        if cancelled is not None:
            return _registration_response(cancelled, workshop)

        if not being_promoted:
            break

        await asyncio.sleep(PROMOTION_WAIT_SECONDS)

    raise HTTPException(
        status_code=404,
        detail="You have no active registration for this workshop"
    )


async def _cancel_seat(
    user_id: ObjectId,
    workshop_id: ObjectId,
    now: datetime
) -> dict | None:
    """Cancel a confirmed seat and hand it to the next person in line."""

    # Atomic: only one request can cancel this registration
    cancelled = await registrations.find_one_and_update(
        {
            "user_id": user_id,
            "workshop_id": workshop_id,
            "status": CONFIRMED
        },
        {"$set": {"status": CANCELLED, "cancelled_at": now}},
        return_document=ReturnDocument.AFTER
    )

    if cancelled is None:
        return None

    if await _promote_next(workshop_id) is None:
        await _release_seat(workshop_id)
        await fill_open_seats(workshop_id)

    return cancelled


async def get_my_registrations(user: dict) -> list[dict]:
    """Seats (confirmed / cancelled) and waiting-list places, newest first."""

    seats = await registrations.find(
        {"user_id": user["_id"], "status": {"$ne": PENDING}}
    ).to_list(length=None)

    waiting = await waiting_list.find(
        {"user_id": user["_id"]}
    ).to_list(length=None)

    workshop_ids = list({d["workshop_id"] for d in seats + waiting})

    workshops = {
        w["_id"]: w
        for w in await find_workshops({"_id": {"$in": workshop_ids}})
    }

    result = [
        _registration_response(r, workshops[r["workshop_id"]])
        for r in seats
        if r["workshop_id"] in workshops
    ]

    for entry in waiting:
        if entry["workshop_id"] in workshops:
            result.append(
                await _waiting_response(entry, workshops[entry["workshop_id"]])
            )

    result.sort(key=lambda r: r["registered_at"], reverse=True)

    return result


# ==================================
# Student lists (staff and admin)
# ==================================

async def _students_by_id(docs: list[dict]) -> dict:
    """Name and email of each student in `docs`, looked up in one query."""

    return {
        u["_id"]: u
        for u in await database.users.find(
            {"_id": {"$in": [d["user_id"] for d in docs]}},
            {"name": 1, "email": 1}
        ).to_list(length=None)
    }


def _workshop_header(workshop: dict) -> dict:

    return {
        "workshop_id": str(workshop["_id"]),
        "workshop_title": workshop["title"],
        "workshop_status": workshop["status"]
    }


async def get_workshop_attendees(workshop_id: str) -> dict:
    """Students holding a confirmed seat, in the order they booked."""

    workshop = await get_workshop_or_404(workshop_id)

    seats = await registrations.find(
        {"workshop_id": workshop["_id"], "status": CONFIRMED}
    ).sort([("registered_at", ASCENDING), ("_id", ASCENDING)]).to_list(length=None)

    users = await _students_by_id(seats)

    attendees = [
        {
            "user_id": str(seat["user_id"]),
            "name": users[seat["user_id"]]["name"],
            "email": users[seat["user_id"]]["email"],
            "registered_at": seat["registered_at"]
        }
        for seat in seats
        if seat["user_id"] in users  # skip accounts that no longer exist
    ]

    return {
        **_workshop_header(workshop),
        "total_capacity": workshop["capacity"],
        "total_attendees": len(attendees),
        "attendees": attendees
    }


async def get_workshop_waiting_list(workshop_id: str) -> dict:
    """Students waiting for a seat, in queue order (position 1 is next)."""

    workshop = await get_workshop_or_404(workshop_id)

    entries = await waiting_list.find(
        {"workshop_id": workshop["_id"]}
    ).sort(QUEUE_ORDER).to_list(length=None)

    users = await _students_by_id(entries)

    waiting = [
        {
            "user_id": str(entry["user_id"]),
            "name": users[entry["user_id"]]["name"],
            "email": users[entry["user_id"]]["email"],
            "position": position,
            "joined_at": entry["joined_at"]
        }
        for position, entry in enumerate(entries, start=1)
        if entry["user_id"] in users
    ]

    return {
        **_workshop_header(workshop),
        "total_waiting": len(waiting),
        "waiting_list": waiting
    }


async def get_workshop_cancellations(workshop_id: str) -> dict:
    """Students who cancelled their seat, most recent first."""

    workshop = await get_workshop_or_404(workshop_id)

    cancelled_seats = await registrations.find(
        {"workshop_id": workshop["_id"], "status": CANCELLED}
    ).sort([("cancelled_at", -1), ("_id", -1)]).to_list(length=None)

    users = await _students_by_id(cancelled_seats)

    cancelled = [
        {
            "user_id": str(seat["user_id"]),
            "name": users[seat["user_id"]]["name"],
            "email": users[seat["user_id"]]["email"],
            "registered_at": seat["registered_at"],
            "cancelled_at": seat["cancelled_at"]
        }
        for seat in cancelled_seats
        if seat["user_id"] in users
    ]

    return {
        **_workshop_header(workshop),
        "total_cancelled": len(cancelled),
        "cancelled": cancelled
    }


async def _workshops_by_id(docs: list[dict]) -> dict:

    return {
        w["_id"]: w
        for w in await find_workshops(
            {"_id": {"$in": list({d["workshop_id"] for d in docs})}}
        )
    }


async def get_all_waiting_lists() -> dict:
    """
    Everyone waiting for a seat in any workshop, grouped by workshop,
    each group in queue order. position = place in that workshop's queue.
    """

    entries = await waiting_list.find({}).sort(
        [("workshop_id", ASCENDING), *QUEUE_ORDER]
    ).to_list(length=None)

    users = await _students_by_id(entries)
    found = await _workshops_by_id(entries)

    waiting = []
    position = 0
    previous_workshop = None

    for entry in entries:

        # Count positions per workshop (including any skipped row below)
        if entry["workshop_id"] != previous_workshop:
            position = 0
            previous_workshop = entry["workshop_id"]

        position += 1

        if entry["user_id"] not in users or entry["workshop_id"] not in found:
            continue

        waiting.append({
            "user_id": str(entry["user_id"]),
            "name": users[entry["user_id"]]["name"],
            "email": users[entry["user_id"]]["email"],
            "workshop_id": str(entry["workshop_id"]),
            "workshop_title": found[entry["workshop_id"]]["title"],
            "position": position,
            "joined_at": entry["joined_at"]
        })

    return {"total_waiting": len(waiting), "waiting_list": waiting}


async def get_all_cancellations() -> dict:
    """Every cancelled seat in any workshop, most recent first."""

    cancelled_seats = await registrations.find(
        {"status": CANCELLED}
    ).sort([("cancelled_at", -1), ("_id", -1)]).to_list(length=None)

    users = await _students_by_id(cancelled_seats)
    found = await _workshops_by_id(cancelled_seats)

    cancelled = [
        {
            "user_id": str(seat["user_id"]),
            "name": users[seat["user_id"]]["name"],
            "email": users[seat["user_id"]]["email"],
            "workshop_id": str(seat["workshop_id"]),
            "workshop_title": found[seat["workshop_id"]]["title"],
            "registered_at": seat["registered_at"],
            "cancelled_at": seat["cancelled_at"]
        }
        for seat in cancelled_seats
        if seat["user_id"] in users and seat["workshop_id"] in found
    ]

    return {"total_cancelled": len(cancelled), "cancelled": cancelled}


# ==================================
# Startup migration
# ==================================

async def migrate_waitlisted_registrations():
    """
    Older data kept waiting-list places as registrations with
    status 'waitlisted'. Move them into the waiting_list collection.
    """

    old = await registrations.find(
        {"status": WAITLISTED}
    ).to_list(length=None)

    for doc in old:

        try:
            await waiting_list.insert_one(
                create_waiting_list_entry(
                    doc["user_id"], doc["workshop_id"], doc["registered_at"]
                )
            )
        except DuplicateKeyError:
            pass

        await registrations.delete_one({"_id": doc["_id"], "status": WAITLISTED})
