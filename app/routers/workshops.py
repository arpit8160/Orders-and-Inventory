from typing import Annotated

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.models.workshop import (
    CURRENT,
    ENDED,
    UPCOMING,
    create_workshop_document
)
from app.schemas.workshop import WorkshopCreate, WorkshopResponse
from app.services.workshop_service import (
    find_workshop,
    sync_workshop_statuses,
    workshops
)
from app.utils.dependencies import require_staff
from app.utils.spreadsheet import CSV_RESPONSE, csv_download, ist_text


router = APIRouter(
    prefix="/api/workshops",
    tags=["Workshops"]
)



# ==================================
# Shared response builder
# ==================================

def workshop_to_response(workshop: dict) -> dict:

    return {
        "id": str(workshop["_id"]),
        "title": workshop["title"],
        "start_time": workshop["start_time"],
        "end_time": workshop["end_time"],
        "registration_deadline": workshop.get(
            "registration_deadline", workshop["start_time"]
        ),
        "Total_capacity_of_student": workshop["capacity"],
        "seats_taken": workshop["seats_taken"],
        "available_seats": (
            workshop["capacity"] - workshop["seats_taken"]
        ),
        "status": workshop["status"],
        "created_at": workshop["created_at"]
    }


async def list_workshops(status_value: str, sort_field: str, direction: int):

    await sync_workshop_statuses()

    cursor = workshops.find(
        {"status": status_value}
    ).sort(sort_field, direction)

    return [workshop_to_response(w) for w in await cursor.to_list(length=100)]


# ==================================
# Get Upcoming Workshops - Public
# (not started yet)
# ==================================

@router.get("/Upcoming_Workshops", response_model=list[WorkshopResponse])
async def get_upcoming_workshops():
    """Workshops that have not started."""

    return await list_workshops(UPCOMING, "start_time", 1)


# ==================================
# Get Current Workshops - Public
# (started and not yet ended)
# ==================================

@router.get("/current_Workshops", response_model=list[WorkshopResponse])
async def get_current_workshops():
    """Workshops running right now."""

    return await list_workshops(CURRENT, "end_time", 1)


# ==================================
# Get Ended Workshops - Public
# (already finished)
# ==================================

@router.get("/ended_Workshops", response_model=list[WorkshopResponse])
async def get_ended_workshops():
    """Workshops that have finished."""

    return await list_workshops(ENDED, "end_time", -1)


# ==================================
# Download Workshop Lists - Public
# ==================================

WORKSHOP_CSV_HEADER = [
    "No.", "Title", "Start (IST)", "End (IST)", "Registration Deadline (IST)",
    "Total Capacity", "Seats Taken", "Available Seats", "Status"
]


async def _workshops_csv(
    status_value: str,
    sort_field: str,
    direction: int,
    filename: str
) -> Response:

    await sync_workshop_statuses()

    found = await workshops.find(
        {"status": status_value}
    ).sort(sort_field, direction).to_list(length=None)

    return csv_download(filename, WORKSHOP_CSV_HEADER, [
        [
            number,
            w["title"],
            ist_text(w["start_time"]),
            ist_text(w["end_time"]),
            ist_text(w.get("registration_deadline") or w["start_time"]),
            w["capacity"],
            w["seats_taken"],
            w["capacity"] - w["seats_taken"],
            w["status"]
        ]
        for number, w in enumerate(found, start=1)
    ])


@router.get(
    "/Upcoming_Workshops/download",
    response_class=Response,
    responses=CSV_RESPONSE
)
async def download_upcoming_workshops():
    """
        Download all **upcoming** workshops as a spreadsheet file (CSV),
        soonest first. \n
        No login needed.
    """
    return await _workshops_csv(UPCOMING, "start_time", 1, "upcoming_workshops.csv")


@router.get(
    "/current_Workshops/download",
    response_class=Response,
    responses=CSV_RESPONSE
)
async def download_current_workshops():
    """
        Download all **current** (running now) workshops as a spreadsheet
        file (CSV), ending soonest first. \n
        No login needed.
    """
    return await _workshops_csv(CURRENT, "end_time", 1, "current_workshops.csv")


@router.get(
    "/ended_Workshops/download",
    response_class=Response,
    responses=CSV_RESPONSE
)
async def download_ended_workshops():
    """
        Download all **ended** workshops as a spreadsheet file (CSV),
        most recently ended first. \n
        No login needed.
    """
    return await _workshops_csv(ENDED, "end_time", -1, "ended_workshops.csv")


# ==================================
# Get Workshop Details - Public
# ==================================

@router.get("/{workshop_id}", response_model=WorkshopResponse)
async def get_workshop_details(workshop_id: str):
    """
        Get the details of a workshop by its ID.
    """

    if not ObjectId.is_valid(workshop_id):
        raise HTTPException(
            status_code=400,
            detail="Invalid workshop ID"
        )

    workshop = await find_workshop(ObjectId(workshop_id))

    if not workshop:
        raise HTTPException(
            status_code=404,
            detail="Workshop not found"
        )

    return workshop_to_response(workshop)

# ==================================
# Create Workshop - Staff Only
# ==================================

@router.post(
    "/create",
    response_model=WorkshopResponse,
    status_code=status.HTTP_201_CREATED
)
async def create_workshop(
    workshop: WorkshopCreate,
    current_staff: Annotated[dict, Depends(require_staff)]
):
    """
        craete a new workshop. Staff only. \n
        Requires **title**, **start_time**, **end_time**, **Total_capacity_of_student**
    """

    workshop_data = create_workshop_document(
        title=workshop.title,
        start_time=workshop.start_time,
        end_time=workshop.end_time,
        capacity=workshop.Total_capacity_of_student,
        staff_id=str(current_staff["_id"]),
        registration_deadline=workshop.registration_deadline
    )

    # New workshops always start in the future, so status is "upcoming"
    await workshops.insert_one(workshop_data)

    return workshop_to_response(workshop_data)

