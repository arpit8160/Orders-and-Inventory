"""
User Activity (staff and admin only): who is attending, who is waiting
and who cancelled, per workshop or across all workshops.
"""

from typing import Annotated

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Response

from app.schemas.registration import (
    AllCancelledResponse,
    AllWaitingListResponse,
    StudentWorkshopsResponse,
    WorkshopAttendeesResponse,
    WorkshopCancelledResponse,
    WorkshopWaitingListResponse
)
from app.database import database
from app.models.registration import CANCELLED, CONFIRMED, WAITLISTED
from app.routers.auth import user_to_response
from app.schemas.user import (
    StaffListResponse,
    StudentListResponse,
    UserActiveUpdate,
    UserResponse,
    UserTotalsResponse
)
from app.services import registration_service
from app.utils.spreadsheet import CSV_RESPONSE, csv_download, ist_text, slug
from app.utils.dependencies import require_admin, require_staff_or_admin


router = APIRouter(
    prefix="/api"
    
)


# ==================================
# Workshop Attendees - Staff and Admin
# ==================================

@router.get(
    "/workshops/{workshop_id}/attend",
    response_model=WorkshopAttendeesResponse
)
async def get_workshop_attend(
    workshop_id: str,
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        List the students attending a workshop (confirmed seats), with
        their **name** and **email**, in the order they booked. \n
        Only **staff** and **admin** can see this.
    """
    return await registration_service.get_workshop_attendees(workshop_id)


@router.get(
    "/workshops/{workshop_id}/attend/download",
    response_class=Response,
    responses=CSV_RESPONSE
)
async def download_workshop_attend(
    workshop_id: str,
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        Download the students attending a workshop as a **spreadsheet
        file** (CSV, opens in Excel or Google Sheets): No., Name, Email and
        when they booked (India time), in booking order. \n
        Only **staff** and **admin** can download this.
    """

    data = await registration_service.get_workshop_attendees(workshop_id)

    return csv_download(
        f"attendees_{slug(data['workshop_title'])}.csv",
        ["No.", "Name", "Email", "Booked At (IST)"],
        [
            [number, attendee["name"], attendee["email"],
             ist_text(attendee["registered_at"])]
            for number, attendee in enumerate(data["attendees"], start=1)
        ]
    )


# ==================================
# All Waiting Lists - Staff and Admin
# ==================================

@router.get(
    "/registrations/waiting-list",
    response_model=AllWaitingListResponse
)
async def get_all_waiting_lists(
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        Everyone waiting for a seat in **any** workshop, with their **name**,
        **email** and the **workshop**. Grouped by workshop, each in queue
        order (position 1 gets that workshop's next free seat). \n
        Only **staff** and **admin** can see this.
    """
    return await registration_service.get_all_waiting_lists()


# ==================================
# All Cancelled Seats - Staff and Admin
# ==================================

@router.get(
    "/registrations/cancelled",
    response_model=AllCancelledResponse
)
async def get_all_cancellations(
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        Every student who cancelled a seat in **any** workshop, with their
        **name**, **email** and the **workshop**, most recent first. \n
        Only **staff** and **admin** can see this.
    """
    return await registration_service.get_all_cancellations()


# ==================================
# Workshop Waiting List - Staff and Admin
# ==================================

@router.get(
    "/workshops/{workshop_id}/waiting-list",
    response_model=WorkshopWaitingListResponse
)
async def get_workshop_waiting_list(
    workshop_id: str,
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        List the students waiting for a seat, with their **name** and
        **email**, in queue order (position 1 gets the next free seat). \n
        Only **staff** and **admin** can see this.
    """
    return await registration_service.get_workshop_waiting_list(workshop_id)


# ==================================
# Workshop Cancelled Seats - Staff and Admin
# ==================================

@router.get(
    "/workshops/{workshop_id}/cancelled",
    response_model=WorkshopCancelledResponse
)
async def get_workshop_cancellations(
    workshop_id: str,
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        List the students who cancelled their seat, with their **name** and
        **email**, most recent first. \n
        Only **staff** and **admin** can see this.
    """
    return await registration_service.get_workshop_cancellations(workshop_id)


# ==================================
# Total Staff and Users - Staff and Admin
# ==================================

@router.get(
    "/users/total",
    response_model=UserTotalsResponse
)
async def get_user_totals(
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        How many **staff** and **user** (student) accounts exist. \n
        Only **staff** and **admin** can see this.
    """

    return {
        "total_staff": await database.users.count_documents({"role": "staff"}),
        "total_users": await database.users.count_documents({"role": "user"})
    }


async def _count_by(collection, field: str, match: dict) -> dict:
    """{value of `field`: number of documents} in one aggregation."""

    rows = await (await collection.aggregate([
        {"$match": match},
        {"$group": {"_id": f"${field}", "n": {"$sum": 1}}}
    ])).to_list(length=None)

    return {row["_id"]: row["n"] for row in rows}


# ==================================
# Staff List - Staff and Admin
# ==================================

@router.get(
    "/users/staff",
    response_model=StaffListResponse
)
async def get_staff_list(
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        Every **staff** account with **name**, **email**, whether it is
        active, when it was created and how many workshops it created.
        Newest first. \n
        Only **staff** and **admin** can see this.
    """

    staff = await database.users.find({"role": "staff"}).sort(
        "created_at", -1
    ).to_list(length=None)

    created = await _count_by(database.workshops, "created_by", {})

    return {
        "total_staff": len(staff),
        "staff": [
            {
                "id": str(s["_id"]),
                "name": s["name"],
                "email": s["email"],
                "is_active": s.get("is_active", False),
                "created_at": s["created_at"],
                "workshops_created": created.get(s["_id"], 0)
            }
            for s in staff
        ]
    }


# ==================================
# Student List - Staff and Admin
# ==================================

@router.get(
    "/users/students",
    response_model=StudentListResponse
)
async def get_student_list(
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        Every **user** (student) account with **name**, **email**, whether
        it is active, when it was created, how many seats it holds and how
        many waiting lists it is on. Newest first. \n
        Only **staff** and **admin** can see this.
    """

    students = await database.users.find({"role": "user"}).sort(
        "created_at", -1
    ).to_list(length=None)

    seats = await _count_by(
        database.registrations, "user_id", {"status": CONFIRMED}
    )
    waiting = await _count_by(database.waiting_list, "user_id", {})

    return {
        "total_users": len(students),
        "users": [
            {
                "id": str(u["_id"]),
                "name": u["name"],
                "email": u["email"],
                "is_active": u.get("is_active", False),
                "created_at": u["created_at"],
                "seats_booked": seats.get(u["_id"], 0),
                "waiting_lists": waiting.get(u["_id"], 0)
            }
            for u in students
        ]
    }


# ==================================
# One Student's Workshops - Staff and Admin
# ==================================

@router.get(
    "/users/students/{user_id}",
    response_model=StudentWorkshopsResponse
)
async def get_student_workshops(
    user_id: str,
    current_user: Annotated[dict, Depends(require_staff_or_admin)]
):
    """
        One student (by **user ID**): their **name**, **email**, how many
        workshops they **joined**, are **waiting** for and **cancelled**,
        and the list of those workshops, newest first. \n
        Only **staff** and **admin** can see this.
    """

    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=400, detail="Invalid user ID")

    student = await database.users.find_one(
        {"_id": ObjectId(user_id), "role": "user"}
    )

    if student is None:
        raise HTTPException(status_code=404, detail="Student not found")

    # Same list the student sees at /api/registrations/me
    workshops = await registration_service.get_my_registrations(student)

    def count(status_value: str) -> int:
        return sum(1 for w in workshops if w["status"] == status_value)

    return {
        "id": str(student["_id"]),
        "name": student["name"],
        "email": student["email"],
        "is_active": student.get("is_active", False),
        "created_at": student["created_at"],
        "total_joined": count(CONFIRMED),
        "total_waiting": count(WAITLISTED),
        "total_cancelled": count(CANCELLED),
        "workshops": workshops
    }


# ==================================
# Activate / Deactivate Account - Admin Only
# ==================================

@router.put(
    "/users/{user_id}/active",
    response_model=UserResponse
)
async def set_account_active(
    user_id: str,
    update: UserActiveUpdate,
    current_admin: Annotated[dict, Depends(require_admin)]
):
    """
        Turn a **staff** or **user** account on or off with
        **{"is_active": true}** or **{"is_active": false}**. \n
        An inactive account cannot log in, and any token it already has
        stops working straight away. Its bookings are kept. \n
        Admin accounts cannot be changed here. Only the **admin** can do this.
    """

    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=400, detail="Invalid user ID")

    target = await database.users.find_one({"_id": ObjectId(user_id)})

    if target is None:
        raise HTTPException(status_code=404, detail="User not found")

    if target["role"] == "admin":
        raise HTTPException(
            status_code=403,
            detail="Admin accounts cannot be activated or deactivated here"
        )

    await database.users.update_one(
        {"_id": target["_id"]},
        {"$set": {"is_active": update.is_active}}
    )

    return user_to_response({**target, "is_active": update.is_active})
