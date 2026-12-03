"""
All workshops are stored in ONE collection, `workshops`. Each workshop
has a `status`:

    upcoming  - not started yet (all seat booking happens here)
    current   - started, not ended yet
    ended     - finished

sync_workshop_statuses() updates the status as time passes:
    upcoming -> current  when it starts, if at least 1 seat is booked
    upcoming -> ended    when it starts with no seats booked (it never runs),
                         or if its end time has already passed too
    current  -> ended    when it ends
It runs every minute in the background AND before every workshop read,
so statuses are always accurate even between background runs.
"""

import asyncio
import logging
from datetime import datetime, timezone

from bson import ObjectId

from app.database import database
from app.models.workshop import CURRENT, ENDED, UPCOMING


logger = logging.getLogger("app.workshops")

workshops = database.workshops

# Older versions kept one collection per status. Their workshops are
# merged into `workshops` on startup with the matching status.
OLD_COLLECTIONS = {
    "upcoming_workshops": UPCOMING,
    "current_workshops": CURRENT,
    "end_workshops": ENDED,
    "past_workshops": ENDED,
}

SYNC_INTERVAL_SECONDS = 60


# ==================================
# Keeping statuses up to date
# ==================================

async def sync_workshop_statuses():
    """
    Each step is a single atomic update, and only the `status` field
    changes, so a booking that happens at the same moment is never lost.
    """

    now = datetime.now(timezone.utc)

    # Ended first, so a workshop whose start and end have both passed
    # goes straight from upcoming to ended
    await workshops.update_many(
        {"status": {"$in": [UPCOMING, CURRENT]}, "end_time": {"$lte": now}},
        {"$set": {"status": ENDED}}
    )

    # Start time reached with no seats booked: the workshop does not run,
    # it goes straight to ended
    await workshops.update_many(
        {"status": UPCOMING, "start_time": {"$lte": now}, "seats_taken": 0},
        {"$set": {"status": ENDED}}
    )

    # Start time reached with at least 1 seat booked: it is running
    await workshops.update_many(
        {
            "status": UPCOMING,
            "start_time": {"$lte": now},
            "seats_taken": {"$gte": 1}
        },
        {"$set": {"status": CURRENT}}
    )


async def migrate_old_workshop_collections():
    """
    Merge the old per-status collections into `workshops`, and give
    a status to any old workshop that has none. Then fix statuses by time.
    Safe to run more than once.
    """

    await workshops.update_many(
        {"status": {"$exists": False}},
        {"$set": {"status": UPCOMING}}
    )

    moved = 0

    for name, status in OLD_COLLECTIONS.items():

        old = database[name]

        for doc in await old.find({}).to_list(length=None):

            doc["status"] = status

            # Copy first, then delete: if this stops halfway, the next
            # startup copies the same document again (no duplicates)
            await workshops.replace_one({"_id": doc["_id"]}, doc, upsert=True)
            await old.delete_one({"_id": doc["_id"]})
            moved += 1

        if await old.count_documents({}) == 0:
            await old.drop()

    if moved:
        logger.info("Merged %d workshops into the workshops collection", moved)

    await sync_workshop_statuses()


async def run_sync_forever():

    while True:

        try:
            await sync_workshop_statuses()
        except Exception:
            logger.exception("Workshop status sync failed")

        await asyncio.sleep(SYNC_INTERVAL_SECONDS)


# ==================================
# Lookups
# ==================================

async def find_workshop(workshop_id: ObjectId) -> dict | None:

    await sync_workshop_statuses()

    return await workshops.find_one({"_id": workshop_id})


async def find_workshops(query: dict) -> list[dict]:

    return await workshops.find(query).to_list(length=None)
