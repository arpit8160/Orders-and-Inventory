from datetime import datetime

from bson import ObjectId


def create_waiting_list_entry(
    user_id: ObjectId,
    workshop_id: ObjectId,
    joined_at: datetime
):
    """
    One person waiting for a seat in one workshop.
    Queue order is (joined_at, _id): earliest first.
    """

    return {
        "_id": ObjectId(),
        "user_id": user_id,
        "workshop_id": workshop_id,
        "joined_at": joined_at
    }
