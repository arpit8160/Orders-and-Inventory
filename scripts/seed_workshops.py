"""
Add 5 sample workshops with each status: upcoming, current and ended.

Run from the project root:

    venv/bin/python -m scripts.seed_workshops

Times are set relative to now, and the status is set to match them.
Running it again skips any workshop whose title already exists.
"""

import asyncio
from datetime import datetime, timedelta, timezone

from app.database import client, database
from app.models.workshop import (
    CURRENT,
    ENDED,
    UPCOMING,
    create_workshop_document
)
from app.services.workshop_service import workshops


# (title, start offset from now, duration, capacity)
UPCOMING_ITEMS = [
    ("Intro to Python Programming", timedelta(days=2), timedelta(hours=3), 30),
    ("FastAPI for Beginners", timedelta(days=4), timedelta(hours=2), 25),
    ("MongoDB Atlas Essentials", timedelta(days=7), timedelta(hours=3), 20),
    ("Git and GitHub Basics", timedelta(days=10), timedelta(hours=2), 40),
    ("UI/UX Design Fundamentals", timedelta(days=14), timedelta(hours=4), 15),
]

# Started in the past, still running (multi-day so they stay "current")
CURRENT_ITEMS = [
    ("Full-Stack Web Bootcamp", -timedelta(days=1), timedelta(days=4), 30),
    ("Data Science with Pandas", -timedelta(hours=3), timedelta(days=2), 25),
    ("Cloud Computing Week", -timedelta(days=2), timedelta(days=5), 35),
    ("Machine Learning Sprint", -timedelta(hours=6), timedelta(days=3), 20),
    ("Cybersecurity Lab Series", -timedelta(days=1), timedelta(days=6), 18),
]

ENDED_ITEMS = [
    ("HTML and CSS Crash Course", -timedelta(days=3), timedelta(hours=3), 40),
    ("JavaScript Essentials", -timedelta(days=6), timedelta(hours=3), 35),
    ("SQL for Beginners", -timedelta(days=9), timedelta(hours=2), 30),
    ("Docker Fundamentals", -timedelta(days=12), timedelta(hours=4), 20),
    ("Public Speaking for Developers", -timedelta(days=20), timedelta(hours=2), 25),
]


async def title_exists(title: str) -> bool:

    return await workshops.find_one({"title": title}, {"_id": 1}) is not None


async def seed_section(name, status, items, staff_id, now):

    added = 0

    for title, start_offset, duration, capacity in items:

        if await title_exists(title):
            print(f"  skip (exists): {title}")
            continue

        start = now + start_offset
        end = start + duration

        # Upcoming: registration closes 1 hour before start
        deadline = start - timedelta(hours=1) if start > now else start

        doc = create_workshop_document(
            title=title,
            start_time=start,
            end_time=end,
            capacity=capacity,
            staff_id=staff_id,
            registration_deadline=deadline
        )

        doc["status"] = status

        await workshops.insert_one(doc)
        added += 1
        print(f"  added: {title}")

    print(f"{name}: {added} added")


async def main():

    staff = await database.users.find_one({"role": "staff"}, {"_id": 1})

    if staff is None:
        raise SystemExit(
            "No staff user found. Start the app once with STAFF_EMAIL and "
            "STAFF_PASSWORD set in .env, then run this again."
        )

    staff_id = str(staff["_id"])

    # Round to the hour so times look tidy
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    await seed_section("Upcoming", UPCOMING, UPCOMING_ITEMS, staff_id, now)
    await seed_section("Current", CURRENT, CURRENT_ITEMS, staff_id, now)
    await seed_section("Ended", ENDED, ENDED_ITEMS, staff_id, now)

    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
