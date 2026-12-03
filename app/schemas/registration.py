from datetime import datetime

from pydantic import BaseModel


class RegistrationResponse(BaseModel):
    id: str
    workshop_id: str
    workshop_title: str
    workshop_start_time: datetime
    workshop_end_time: datetime
    status: str
    waitlist_position: int | None = None
    registered_at: datetime
    promoted_at: datetime | None = None
    waitlist_joined_at: datetime | None = None
    cancelled_at: datetime | None = None


class AttendeeResponse(BaseModel):
    """A student holding a confirmed seat."""

    user_id: str
    name: str
    email: str
    registered_at: datetime


class WorkshopAttendeesResponse(BaseModel):
    workshop_id: str
    workshop_title: str
    workshop_status: str
    total_capacity: int
    total_attendees: int
    attendees: list[AttendeeResponse]


class WaitingStudentResponse(BaseModel):
    """A student on the waiting list. position 1 = next to get a seat."""

    user_id: str
    name: str
    email: str
    position: int
    joined_at: datetime


class WorkshopWaitingListResponse(BaseModel):
    workshop_id: str
    workshop_title: str
    workshop_status: str
    total_waiting: int
    waiting_list: list[WaitingStudentResponse]


class CancelledStudentResponse(BaseModel):
    """A student who cancelled their confirmed seat."""

    user_id: str
    name: str
    email: str
    registered_at: datetime
    cancelled_at: datetime


class WorkshopCancelledResponse(BaseModel):
    workshop_id: str
    workshop_title: str
    workshop_status: str
    total_cancelled: int
    cancelled: list[CancelledStudentResponse]


# ---------- All workshops (staff and admin) ----------

class AllWaitingStudentResponse(WaitingStudentResponse):
    """position is the student's place in that workshop's queue."""

    workshop_id: str
    workshop_title: str


class AllWaitingListResponse(BaseModel):
    total_waiting: int
    waiting_list: list[AllWaitingStudentResponse]


class AllCancelledStudentResponse(CancelledStudentResponse):
    workshop_id: str
    workshop_title: str


class AllCancelledResponse(BaseModel):
    total_cancelled: int
    cancelled: list[AllCancelledStudentResponse]


class StudentWorkshopsResponse(BaseModel):
    """One student and every workshop they joined, are waiting for or cancelled."""

    id: str
    name: str
    email: str
    is_active: bool
    created_at: datetime
    total_joined: int       # confirmed seats
    total_waiting: int      # waiting-list places
    total_cancelled: int    # cancelled seats
    workshops: list[RegistrationResponse]
