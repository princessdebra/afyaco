import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.wellness import WellnessConversationStatus, WellnessMessageRole


class WellnessConversationOut(BaseModel):
    id: uuid.UUID
    member_id: uuid.UUID
    status: WellnessConversationStatus
    title: str | None
    kind: str
    created_at: datetime

    class Config:
        from_attributes = True


class WellnessMessageOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: WellnessMessageRole
    content: str
    # Optional buttons under the message, e.g. [{"label": ..., "href": ...}].
    actions: list[dict] | None = None
    created_at: datetime

    class Config:
        from_attributes = True


class ConsentIn(BaseModel):
    accepted: bool


class ProfilePatchIn(BaseModel):
    preferred_language: str | None = None
    communication_preference: str | None = None
    preferred_activities: list[str] | None = None


class GoalsIn(BaseModel):
    areas: list[str]
    note: str | None = None


class GoalStatusIn(BaseModel):
    status: str


class CheckInIn(BaseModel):
    mood: int
    energy: int
    sleep: int
    note: str | None = None


class HumanSupportIn(BaseModel):
    reason: str = ""
    urgency: str = "routine"
    conversation_id: uuid.UUID | None = None


class ResponderIn(BaseModel):
    crisis_responder: bool


class ReminderIn(BaseModel):
    enabled: bool
    hour: int | None = None


class JourneyStartIn(BaseModel):
    code: str


class ChallengeJoinIn(BaseModel):
    code: str


class LegalHoldIn(BaseModel):
    hold: bool
    reason: str | None = None


class ReflectIn(BaseModel):
    rating: str  # helped | neutral | not_helpful | unsure


class IntentionIn(BaseModel):
    frequency: str
    preferred_time: str | None = None


class WeeklyReflectionIn(BaseModel):
    went_well: str | None = None
    found_difficult: str | None = None
    focus_next: str | None = None
    skip: bool = False
