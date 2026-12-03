
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from bson import ObjectId
import jwt

from app.database import database
from app.utils.security import decode_access_token


# "Authorize" in /docs shows a single box: paste the access_token only
bearer_scheme = HTTPBearer(
    scheme_name="Access token",
    description=(
        "Log in with POST /api/auth/login, then paste the access_token "
        "here. Paste the token only, do not type 'Bearer'."
    ),
    auto_error=False
)


async def get_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme)
    ]
):

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token",
        headers={"WWW-Authenticate": "Bearer"}
    )

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not logged in: send your access token",
            headers={"WWW-Authenticate": "Bearer"}
        )

    try:

        payload = decode_access_token(credentials.credentials)

        user_id = payload.get("sub")

        if not user_id or not ObjectId.is_valid(user_id):
            raise credentials_exception

    except jwt.InvalidTokenError:
        raise credentials_exception

    user = await database.users.find_one(
        {"_id": ObjectId(user_id)}
    )

    if not user or not user.get("is_active", False):
        raise credentials_exception

    return user


async def require_staff(
    current_user: Annotated[dict, Depends(get_current_user)]
):

    if current_user["role"] != "staff":

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staff access required"
        )

    return current_user


async def require_user(
    current_user: Annotated[dict, Depends(get_current_user)]
):

    if current_user["role"] != "user":

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Normal user access required"
        )

    return current_user


async def require_admin(
    current_user: Annotated[dict, Depends(get_current_user)]
):

    if current_user["role"] != "admin":

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )

    return current_user


async def require_staff_or_admin(
    current_user: Annotated[dict, Depends(get_current_user)]
):

    if current_user["role"] not in ("staff", "admin"):

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staff or admin access required"
        )

    return current_user
