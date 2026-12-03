
from datetime import datetime, timezone
from bson import ObjectId


# Account roles
USER = "user"      # books workshops
STAFF = "staff"    # creates workshops, can create user accounts
ADMIN = "admin"    # sees all data, can create staff and user accounts


def create_user_document(
    name: str,
    email: str,
    hashed_password: str,
    role: str = USER,
    created_by: ObjectId | None = None
):
    return {
        "_id": ObjectId(),
        "name": name,
        "email": email.lower(),
        "password": hashed_password,
        "role": role,
        "is_active": True,
        "created_by": created_by,
        "created_at": datetime.now(timezone.utc)
    }
