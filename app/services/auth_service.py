import logging

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.errors import DuplicateKeyError

from app.config import settings
from app.database import database
from app.models.user import ADMIN, STAFF, create_user_document
from app.utils.security import hash_password, verify_password


logger = logging.getLogger("app.auth")


def reserved_emails() -> set[str]:
    """Emails of the .env accounts: nobody can sign up or be created with them."""

    return {
        email.lower()
        for email in (settings.STAFF_EMAIL, settings.ADMIN_EMAIL)
        if email
    }


async def create_account(
    name: str,
    email: str,
    password: str,
    role: str,
    created_by: ObjectId | None = None
) -> dict:
    """
    Create an account with the given role. The caller decides which
    roles are allowed (sign-up: user; staff: user; admin: user or staff).
    """

    email = email.lower()

    if email in reserved_emails():

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This email is reserved for a system account"
        )

    document = create_user_document(
        name=name,
        email=email,
        hashed_password=hash_password(password),
        role=role,
        created_by=created_by
    )

    try:
        await database.users.insert_one(document)

    except DuplicateKeyError:

        raise HTTPException(
            status_code=400,
            detail="Email already registered"
        )

    return document


async def _ensure_env_account(
    email: str | None,
    password: str | None,
    name: str,
    role: str
):
    """
    Make sure an account from .env exists, is active, has `role` and uses
    that password. Does nothing if the email or password is missing.
    """

    if not email or not password:
        return

    email = email.lower()

    user = await database.users.find_one({"email": email})

    if user is None:

        document = create_user_document(
            name=name,
            email=email,
            hashed_password=hash_password(password),
            role=role
        )

        await database.users.insert_one(document)
        logger.info("Created %s account %s", role, email)
        return

    updates = {}

    if user.get("role") != role:
        updates["role"] = role

    if not user.get("is_active", False):
        updates["is_active"] = True

    if not verify_password(password, user["password"]):
        updates["password"] = hash_password(password)

    if updates:
        await database.users.update_one({"_id": user["_id"]}, {"$set": updates})
        logger.info("Updated %s account %s (%s)", role, email, ", ".join(updates))


async def ensure_staff_account():
    """The staff account from .env (STAFF_EMAIL / STAFF_PASSWORD)."""

    await _ensure_env_account(
        settings.STAFF_EMAIL,
        settings.STAFF_PASSWORD,
        settings.STAFF_NAME,
        STAFF
    )


async def ensure_admin_account():
    """The admin account from .env (ADMIN_EMAIL / ADMIN_PASSWORD)."""

    if (
        settings.ADMIN_EMAIL
        and settings.STAFF_EMAIL
        and settings.ADMIN_EMAIL.lower() == settings.STAFF_EMAIL.lower()
    ):
        logger.error(
            "ADMIN_EMAIL and STAFF_EMAIL are the same; admin account not set up"
        )
        return

    await _ensure_env_account(
        settings.ADMIN_EMAIL,
        settings.ADMIN_PASSWORD,
        settings.ADMIN_NAME,
        ADMIN
    )
