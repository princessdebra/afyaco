from app.models.tenant import Tenant
from app.models.user import User
from app.models.member import Member
from app.models.provider import Provider
from app.models.appointment import Appointment
from app.models.consultation import Consultation, ClinicalRecommendation
from app.models.preauth import PreAuthRequest
from app.models.claim import Claim
from app.models.fulfilment import FulfilmentOrder
from app.models.fulfilment_message import FulfilmentMessage
from app.models.clinical import MemberAllergy, MemberCondition, Icd11Code, Diagnosis, UploadedFile
from app.models.audit import AuditLog
from app.models.chat import ChatMessage
from app.models.notification import Notification
from app.models.identity import (
    BiometricEnrollment,
    HospitalEncounter,
    IdentityVerificationAttempt,
    LivenessChallenge,
    VerificationChallenge,
)
from app.models import wellbeing  # noqa: F401  (registers wellbeing tables)
from app.models import content_review  # noqa: F401  (registers content_reviews)
from app.models.wellness import (
    CrisisFlag,
    WellnessConversation,
    WellnessDoc,
    WellnessMessage,
)

__all__ = [
    "Tenant",
    "User",
    "Member",
    "Provider",
    "Appointment",
    "Consultation",
    "ClinicalRecommendation",
    "PreAuthRequest",
    "Claim",
    "FulfilmentOrder",
    "FulfilmentMessage",
    "MemberAllergy",
    "MemberCondition",
    "Icd11Code",
    "Diagnosis",
    "UploadedFile",
    "AuditLog",
    "ChatMessage",
    "Notification",
    "BiometricEnrollment",
    "HospitalEncounter",
    "LivenessChallenge",
    "VerificationChallenge",
    "IdentityVerificationAttempt",
    "WellnessConversation",
    "WellnessMessage",
    "WellnessDoc",
    "CrisisFlag",
]
from app.models.health_ai import HealthAIEntry  # noqa: E402,F401
from app.models.nutrition import NutritionFood  # noqa: E402,F401
