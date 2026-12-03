from bson import ObjectId

from app.database import database
from app.services.workshop_service import find_workshop, workshops


async def register(api, workshop_id: str, user: dict):
    return await api.post(
        f"/api/workshops/{workshop_id}/register", headers=user["headers"]
    )


async def cancel(api, workshop_id: str, user: dict):
    return await api.put(
        f"/api/workshops/{workshop_id}/register", headers=user["headers"]
    )


async def seats_taken(workshop_id: str) -> int:
    workshop = await find_workshop(ObjectId(workshop_id))
    return workshop["seats_taken"]


async def status_of(user: dict, workshop_id: str) -> dict:
    registration = await database.registrations.find_one({
        "user_id": ObjectId(user["id"]),
        "workshop_id": ObjectId(workshop_id)
    })
    return registration


async def set_workshop_fields(workshop_id: str, **fields):
    """Change a workshop's fields (used to fake the passage of time)."""
    await workshops.update_one(
        {"_id": ObjectId(workshop_id)}, {"$set": fields}
    )


async def workshop_status(workshop_id: str) -> str | None:
    """The stored status of a workshop, as it is in the database right now."""
    workshop = await workshops.find_one({"_id": ObjectId(workshop_id)})
    return workshop["status"] if workshop else None

