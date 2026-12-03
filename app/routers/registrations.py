import csv
import io
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.schemas.registration import RegistrationResponse
from app.services import registration_service
from app.utils.dependencies import require_staff, require_user


router = APIRouter(
    prefix="/api",
    tags=["Registrations"]
)

# ==================================
# My Registrations - User Only
# ==================================

@router.get(
    "/registrations/me",
    response_model=list[RegistrationResponse]
)
async def get_my_registrations(
    current_user: Annotated[dict, Depends(require_user)]
):
    """
        Get the list of workshops the current user is registered for. \n
        Requires the user to be logged in.
    """
    return await registration_service.get_my_registrations(current_user)


# ==================================
# Register for Workshop - User Only
# ==================================

@router.post(
    "/workshops/{workshop_id}/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED
)
async def register_for_workshop(
    workshop_id: str,
    current_user: Annotated[dict, Depends(require_user)]
):
    """
        Register the current user for a workshop. \n
        Requires the user to be logged in.
    """
    return await registration_service.register_for_workshop(
        current_user, workshop_id
    )


# ==================================
# Cancel Registration - User Only
# ==================================

@router.put(
    "/workshops/{workshop_id}/register",
    response_model=RegistrationResponse
)
async def cancel_registration(
    workshop_id: str,
    current_user: Annotated[dict, Depends(require_user)]
):
    """
        Cancel the current user's registration for a workshop. \n
        Requires the user to be logged in.
    """
    return await registration_service.cancel_registration(
        current_user, workshop_id
    )
