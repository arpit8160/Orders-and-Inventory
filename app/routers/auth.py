
from typing import Annotated

from fastapi import APIRouter, HTTPException, status, Depends

from app.database import database
from app.schemas.user import (
    UserRegister,
    UserLogin,
    UserResponse,
    TokenResponse
)

from app.models.user import STAFF, USER
from app.services import auth_service

from app.utils.security import (
    verify_password,
    create_access_token
)

from app.utils.dependencies import get_current_user, require_admin


router = APIRouter(
    prefix="/api/auth",
    tags=["Authentication"]
)

@router.get(
    "/me",
    response_model=UserResponse
)
async def get_my_profile(
    current_user: Annotated[dict, Depends(get_current_user)]
):
    """
    Get the profile of the currently logged-in account (user, staff or admin).
    """

    return user_to_response(current_user)


def user_to_response(user: dict) -> dict:

    return {
        "id": str(user["_id"]),
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
        "is_active": user["is_active"],
        "created_at": user["created_at"]
    }



@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Sign up (normal users only)"
)
async def register(user_data: UserRegister):
    """
    Create a **normal user** account. Staff and admin cannot sign up \n
    Requires **name**, **email** and **password**.
    """

    user_document = await auth_service.create_account(
        name=user_data.name,
        email=user_data.email,
        password=user_data.password,
        role=USER
    )

    return user_to_response(user_document)


@router.post(
    "/register_staff",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a staff account (admin only)"
)
async def register_staff(
    user_data: UserRegister,
    current_admin: Annotated[dict, Depends(require_admin)]
):
    """
    Create a **staff** account. Only the **admin** can do this \n
    Requires **name**, **email** and **password**.
    """

    user_document = await auth_service.create_account(
        name=user_data.name,
        email=user_data.email,
        password=user_data.password,
        role=STAFF,
        created_by=current_admin["_id"]
    )

    return user_to_response(user_document)


@router.post(
    "/login",
    response_model=TokenResponse
)
async def login(user_data: UserLogin):
    """
        login **normal users**, **staff** and **admin** accounts. \n
        login with **email** and **password**. Returns a JWT access token if successful.
    """

    user = await database.users.find_one(
        {"email": user_data.email.lower()}
    )

    if not user or not verify_password(
        user_data.password,
        user["password"]
    ):

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password"
        )

    if not user.get("is_active", False):

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive"
        )

    access_token = create_access_token(
        user_id=str(user["_id"])
    )

    return {
        "access_token": access_token,
        "token_type": "bearer"
    }


