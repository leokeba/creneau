"""Request and response shapes of the Créneau API."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

Status = Literal["pending", "approved", "rejected", "cancelled"]
Frequency = Literal["weekly", "biweekly", "custom"]
# Which occurrences of a recurring booking an action applies to.
Scope = Literal["one", "following", "series"]


class SpaceInput(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=300)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class Space(BaseModel):
    id: str
    name: str
    description: str
    color: str


class Recurrence(BaseModel):
    frequency: Frequency
    # 0 = Monday … 6 = Sunday; used only by the "custom" frequency.
    weekdays: list[int] = Field(default_factory=list)
    until_date: date


class ReservationCreate(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    space_id: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    recurrence: Recurrence | None = None


class ReservationEdit(BaseModel):
    """Change details or times. For `following`/`series`, the time change is
    applied as a wall-clock shift to each occurrence."""

    scope: Scope = "one"
    title: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    space_id: str | None = None
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    allow_conflicts: bool = False


class RecurrenceChange(BaseModel):
    scope: Literal["following", "series"] = "series"
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    space_id: str | None = None
    recurrence: Recurrence
    allow_conflicts: bool = False


class Approval(BaseModel):
    scope: Scope = "one"
    allow_conflicts: bool = False


class Rejection(BaseModel):
    scope: Scope = "one"
    reason: str = Field(default="", max_length=500)


class Cancellation(BaseModel):
    scope: Scope = "one"


class Reservation(BaseModel):
    id: str
    series_id: str | None
    occurrence_index: int
    title: str
    description: str
    space_id: str
    space_name: str
    space_color: str
    starts_at: str
    ends_at: str
    original_start: str
    status: Status
    user_id: str
    organizer: str
    rejection_reason: str
    is_exception: bool
    recurrence_frequency: Frequency | None
    recurrence_weekdays: list[int]
    recurrence_until: str | None


class ReservationResult(BaseModel):
    reservations: list[Reservation]
    # Active reservations outside the change that overlap it.
    conflicts: list[Reservation] = Field(default_factory=list)
    email_warnings: list[str] = Field(default_factory=list)
