from datetime import datetime, timezone
from bson import ObjectId


# Workshop statuses (kept up to date by sync_workshop_statuses)
UPCOMING = "upcoming"   # not started yet (the only status that takes bookings)
CURRENT = "current"     # started, not ended yet
ENDED = "ended"         # finished


def create_workshop_document(
    title: str,
    start_time: datetime,
    end_time: datetime,
    capacity: int,
    staff_id: str,
    registration_deadline: datetime | None = None
):
    return {
        "_id": ObjectId(),
        "title": title,
        "start_time": start_time,
        "end_time": end_time,
        "registration_deadline": registration_deadline or start_time,
        "capacity": capacity,
        "seats_taken": 0,
        "status": UPCOMING,
        "created_by": ObjectId(staff_id),
        "created_at": datetime.now(timezone.utc)
    }
