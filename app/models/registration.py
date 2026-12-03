from datetime import datetime

from bson import ObjectId


# Registration statuses
PENDING = "pending"          # seat check in progress (short-lived)
CONFIRMED = "confirmed"      # holds a seat
WAITLISTED = "waitlisted"    # waiting for a seat
CANCELLED = "cancelled"      # cancelled by the user

# Statuses that count as "registered" for duplicate / overlap checks
ACTIVE_STATUSES = [PENDING, CONFIRMED, WAITLISTED]


def create_registration_document(
    user_id: ObjectId,
    workshop_id: ObjectId,
    registered_at: datetime
):
    return {
        "_id": ObjectId(),
        "user_id": user_id,
        "workshop_id": workshop_id,
        "status": PENDING,
        "registered_at": registered_at,
        "promoted_at": None,
        "waitlist_joined_at": None,
        "cancelled_at": None
    }
