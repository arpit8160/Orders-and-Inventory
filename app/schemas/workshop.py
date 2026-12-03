from datetime import datetime, timezone

from pydantic import (
    BaseModel,
    Field,
    field_serializer,
    field_validator,
    model_validator
)

from app.utils.datetime_input import parse_datetime_input, to_app_timezone


TIME_HELP = (
    "Easy formats: '2026-11-20 10:00', '20-11-2026 10:00', "
    "'20/11/2026 10:00 AM'. Without a timezone, India time (IST) is used. "
    "Full ISO like '2026-11-20T10:00:00+05:30' also works."
)


class WorkshopCreate(BaseModel):

    # Example values are set on each field (not as one model-level example)
    # because Pydantic sorts a model-level example's keys alphabetically.
    # Per-field examples keep the order below in /docs.

    title: str = Field(
        min_length=3,
        max_length=150,
        examples=["FastAPI Testing Workshop"]
    )
    start_time: datetime = Field(
        description=f"When it starts. {TIME_HELP}",
        examples=["2026-11-25 10:00"]
    )
    end_time: datetime = Field(
        description=f"When it ends. {TIME_HELP}",
        examples=["2026-11-25 12:00"]
    )
    Total_capacity_of_student: int = Field(
        gt=0,
        description="How many students can book a seat",
        examples=[20]
    )
    registration_deadline: datetime | None = Field(
        default=None,
        description=(
            "Optional. Registration closes at this time "
            f"(defaults to the start time). {TIME_HELP}"
        ),
        examples=["2026-11-24 18:00"]
    )

    @field_validator(
        "start_time", "end_time", "registration_deadline", mode="before"
    )
    @classmethod
    def parse_easy_datetime(cls, value):
        return parse_datetime_input(value)

    @model_validator(mode="after")
    def validate_workshop(self):

        now = datetime.now(timezone.utc)

        if self.start_time <= now:
            raise ValueError(
                "Workshop start time must be in the future "
                f"(you sent {to_app_timezone(self.start_time):%d-%m-%Y %H:%M %Z}, "
                f"now is {to_app_timezone(now):%d-%m-%Y %H:%M %Z})"
            )

        if self.end_time <= self.start_time:
            raise ValueError("End time must be after start time")

        if self.registration_deadline is not None:

            if self.registration_deadline <= now:
                raise ValueError("Registration deadline must be in the future")

            if self.registration_deadline > self.start_time:
                raise ValueError(
                    "Registration deadline cannot be after the start time"
                )

        return self


class WorkshopResponse(BaseModel):
    id: str
    title: str
    start_time: datetime
    end_time: datetime
    registration_deadline: datetime
    Total_capacity_of_student: int
    seats_taken: int
    available_seats: int
    status: str  # "upcoming", "current" or "ended"
    created_at: datetime

    @field_serializer(
        "start_time", "end_time", "registration_deadline", "created_at"
    )
    def show_in_app_timezone(self, value: datetime) -> str:
        return to_app_timezone(value).isoformat()
