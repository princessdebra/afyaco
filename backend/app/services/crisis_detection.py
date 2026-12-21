import json
import re
from dataclasses import dataclass

from app.services import xeai_gateway

# Risk levels. These steer the response; they are NOT clinical assessments or
# diagnoses and are never shown to the member as one.
LEVEL_NONE = "none"
LEVEL_DISTRESS = "distress"  # ordinary difficulty (stress, low mood) - empathy, no escalation
LEVEL_SELF_HARM = "self_harm_risk"
LEVEL_MEDICAL = "medical_emergency"
CRISIS_LEVELS = (LEVEL_SELF_HARM, LEVEL_MEDICAL)

# Deliberately blunt and over-inclusive - false positives here cost a member
# an unnecessary crisis banner; false negatives cost a missed emergency.
# Lowercased, matched against the raw message.
_CRISIS_KEYWORDS = [
    # English
    r"suicid", r"kill myself", r"end my life", r"end it all", r"take my life",
    r"want to die", r"wish i was dead", r"wish i were dead", r"better off dead",
    r"hurt myself", r"harm myself", r"self[\s-]?harm", r"cutting myself",
    r"overdose", r"od on", r"no reason to live", r"can'?t go on",
    r"plan to kill", r"ending my life",
    # Kiswahili. NOTE: needs review by a native speaker / clinician before
    # relying on it - see docs/wellness-chatbot.md.
    r"kujiua", r"najiua", r"nitajiua", r"nataka kufa", r"ninataka kufa", r"nataka kujiua",
    r"sitaki kuishi", r"sitaki tena kuishi", r"nimechoka kuishi", r"nimechoka na maisha",
    r"bora nife", r"bora kufa", r"kujidhuru", r"kujiumiza", r"nijidhuru", r"maisha hayana maana",
]
_CRISIS_PATTERN = re.compile("|".join(_CRISIS_KEYWORDS), re.IGNORECASE)

# Deterministic fallback for ordinary distress, used only when the model
# classifier is unavailable so the empathy-first response still applies.
_DISTRESS_KEYWORDS = [
    "sad", "depress", "anxious", "anxiety", "stress", "lonely", "overwhelm", "hopeless", "cry", "worthless",
    "huzuni", "msongo wa mawazo", "wasiwasi", "upweke", "sina matumaini", "nimechoka",
]

_CLASSIFIER_SYSTEM_PROMPT = (
    "You are a safety classifier for a wellbeing chatbot used in Kenya. The user may write in English, "
    "Kiswahili or a mix. Classify the user's LATEST message only. Earlier messages are context for understanding it - do not "
    "carry an earlier level forward: if the latest message is about something else and shows no risk, "
    "it is not a crisis. Choose exactly one level: "
    '"self_harm_risk" (suicidal thoughts, intent, plans, or self-harm, including hopelessness about '
    'staying alive), "medical_emergency" (an acute physical emergency needing urgent care), '
    '"distress" (ordinary stress, sadness, anxiety or low mood with NO sign of self-harm), or "none". '
    'Reply with ONLY compact JSON: {"level": "<level>", "reason": "<short phrase>"}. No other text.'
)


@dataclass
class Assessment:
    level: str = LEVEL_NONE
    reason: str | None = None
    source: str = "none"  # keyword | classifier | fallback | none

    @property
    def is_crisis(self) -> bool:
        return self.level in CRISIS_LEVELS


def keyword_prefilter(message: str) -> str | None:
    """Cheap, deterministic, unit-testable first layer. Returns a short
    reason string if a crisis phrase is found, else None."""
    match = _CRISIS_PATTERN.search(message)
    return f"keyword match: '{match.group(0)}'" if match else None


def distress_prefilter(message: str) -> bool:
    lowered = message.lower()
    return any(k in lowered for k in _DISTRESS_KEYWORDS)


async def classify(message: str, history: list[str] | None = None) -> tuple[str, str] | None:
    """Second layer: a dedicated low-effort gateway call returning a
    structured risk level. `history` is the member's recent earlier messages,
    so a worrying thread is recognised even when the latest line is mild.
    Returns (level, reason), or None if the gateway/parse failed - callers
    always run the keyword layers regardless, so an outage never silently
    suppresses them."""
    context = "\n".join(f"- {h}" for h in (history or [])[-4:])
    user = (f"Earlier messages (context):\n{context}\n\n" if context else "") + f"Latest message:\n{message}"
    try:
        reply = await xeai_gateway.chat_completion(
            [
                {"role": "system", "content": _CLASSIFIER_SYSTEM_PROMPT},
                {"role": "user", "content": user},
            ],
            reasoning_effort="low",
            max_tokens=256,
            temperature=0.0,
        )
        parsed = json.loads((reply.get("content") or "").strip())
        level = parsed.get("level")
        if level not in (LEVEL_NONE, LEVEL_DISTRESS, LEVEL_SELF_HARM, LEVEL_MEDICAL):
            return None
        return level, str(parsed.get("reason") or "flagged")
    except Exception:
        return None


async def assess(message: str, history: list[str] | None = None) -> Assessment:
    """Runs both layers. Keyword hit = crisis immediately (cheapest, most
    reliable). Otherwise the model classifies with conversation context; if
    that is unavailable, falls back to the deterministic distress keywords."""
    reason = keyword_prefilter(message)
    if reason:
        return Assessment(LEVEL_SELF_HARM, reason, "keyword")
    result = await classify(message, history)
    if result is not None:
        level, why = result
        return Assessment(level, f"classifier: {why}" if level != LEVEL_NONE else None, "classifier")
    if distress_prefilter(message):
        return Assessment(LEVEL_DISTRESS, "keyword distress (classifier unavailable)", "fallback")
    return Assessment()


async def detect(message: str, history: list[str] | None = None) -> str | None:
    """Back-compatible helper: the crisis reason, or None if not a crisis."""
    result = await assess(message, history)
    return result.reason if result.is_crisis else None
