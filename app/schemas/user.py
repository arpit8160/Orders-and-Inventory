
from pydantic import BaseModel, EmailStr, Field, ConfigDict, field_validator
from datetime import datetime


ALLOWED_EMAIL_DOMAIN = "@gmail.com"


def require_gmail(email: str) -> str:
    """Only @gmail.com addresses can sign up or log in."""

    if not email.lower().endswith(ALLOWED_EMAIL_DOMAIN):
        raise ValueError(
            f"Email is not correct: use a {ALLOWED_EMAIL_DOMAIN} address "
            f"(for example name{ALLOWED_EMAIL_DOMAIN})"
        )

    return email


class UserRegister(BaseModel):
    """
    Sign-up is for normal users only. There is no `role` field:
    sending one (or any unknown field) is rejected.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)

    email: EmailStr

    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def email_must_be_gmail(cls, value: str) -> str:
        return require_gmail(value)


class UserLogin(BaseModel):

    email: EmailStr

    password: str

    @field_validator("email")
    @classmethod
    def email_must_be_gmail(cls, value: str) -> str:
        return require_gmail(value)


class UserResponse(BaseModel):

    id: str

    name: str

    email: EmailStr

    role: str

    is_active: bool

    created_at: datetime


class TokenResponse(BaseModel):
    """Login returns only the token. Send it as: Authorization: Bearer <token>"""

    access_token: str


class UserTotalsResponse(BaseModel):
    """How many accounts there are of each kind."""

    total_staff: int
    total_users: int


class StaffDetail(BaseModel):
    id: str
    name: str
    email: str
    is_active: bool
    created_at: datetime
    workshops_created: int


class StaffListResponse(BaseModel):
    total_staff: int
    staff: list[StaffDetail]


class StudentDetail(BaseModel):
    id: str
    name: str
    email: str
    is_active: bool
    created_at: datetime
    seats_booked: int       # confirmed seats right now
    waiting_lists: int      # waiting lists they are on right now


class StudentListResponse(BaseModel):
    total_users: int
    users: list[StudentDetail]


class UserActiveUpdate(BaseModel):
    """Admin turns an account on (true) or off (false)."""

    model_config = ConfigDict(extra="forbid")

    is_active: bool
