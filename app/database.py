
from pymongo import AsyncMongoClient, ASCENDING

from app.config import settings


client = AsyncMongoClient(
    settings.MONGODB_URL,
    serverSelectionTimeoutMS=10000,
    tz_aware=True
)

database = client[settings.DATABASE_NAME]


async def get_database():
    return database


async def connect_database():

    # Check Atlas connection
    await client.admin.command("ping")

    print("MongoDB Atlas connected successfully!")


async def create_indexes():

    await database.users.create_index(
        [("email", ASCENDING)],
        unique=True
    )

    # One workshops collection: lists filter by status and sort by time
    await database.workshops.create_index(
        [("status", ASCENDING), ("start_time", ASCENDING)]
    )

    await database.workshops.create_index(
        [("status", ASCENDING), ("end_time", ASCENDING)]
    )

    await database.registrations.create_index(
        [
            ("user_id", ASCENDING),
            ("workshop_id", ASCENDING)
        ],
        unique=True
    )

    await database.registrations.create_index(
        [
            ("workshop_id", ASCENDING),
            ("status", ASCENDING),
            ("registered_at", ASCENDING),
            ("_id", ASCENDING)
        ]
    )

    await database.registrations.create_index(
        [
            ("user_id", ASCENDING),
            ("status", ASCENDING)
        ]
    )

    # Waiting list: one place per user per workshop, queue order by joined_at
    await database.waiting_list.create_index(
        [
            ("user_id", ASCENDING),
            ("workshop_id", ASCENDING)
        ],
        unique=True
    )

    await database.waiting_list.create_index(
        [
            ("workshop_id", ASCENDING),
            ("joined_at", ASCENDING),
            ("_id", ASCENDING)
        ]
    )

    print("Database indexes created!")


async def close_database():
    await client.close()
