import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_db_user, get_current_user, get_ws_current_user, require_roles
from app.models.member import Member
from app.models.notification import NotificationType
from app.models.user import User, UserRole
from app.models.wellness import (
    CrisisFlag,
    WellnessConversation,
    WellnessConversationStatus,
    WellnessMessage,
    WellnessMessageRole,
)
from app.models.wellbeing import HumanSupportRequest, WellbeingIntervention
from app.schemas.wellness import (
    ChallengeJoinIn, CheckInIn, ConsentIn, IntentionIn, LegalHoldIn, GoalsIn, GoalStatusIn, HumanSupportIn, JourneyStartIn,
    ProfilePatchIn, ReflectIn, ReminderIn, ResponderIn, WeeklyReflectionIn,
    WellnessConversationOut, WellnessMessageOut,
)
from app.services import audit, crisis_detection, notifications as notification_service, wellness_rag, xeai_gateway
from app.services import challenges, engagement, journeys, journeys_api, retention, rewards
from app.services import wellbeing as wellbeing_service
from app.services.wellness_hub import hub
from app.services.wellness_prompts import (
    BASE_SYSTEM_PROMPT,
    MENTAL_HEALTH_SYSTEM_PROMPT,
    PLATFORM_HELP_HINT,
    build_system_prompt,
    guard_reply,
    crisis_system_prompt,
)
from app.services.wellness_tools import TOOL_IMPLEMENTATIONS, TOOL_SCHEMAS, ToolContext

logger = logging.getLogger("afyaco")

router = APIRouter(prefix="/wellness", tags=["wellness"])

OPS_ROLES = (UserRole.INSURER_OPS, UserRole.TENANT_ADMIN)


def require_crisis_access(
    current: CurrentUser = Depends(require_roles(*OPS_ROLES)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> CurrentUser:
    """Wellness crisis transcripts and support requests are visible only to
    staff explicitly marked crisis_responder - not to every insurance admin.
    If a tenant has designated no responders, its TENANT_ADMINs act as the
    fallback so a case is never unreachable."""
    if user.crisis_responder:
        return current
    has_responders = (
        db.query(User.id).filter(User.tenant_id == current.tenant_id, User.crisis_responder.is_(True)).first()
    )
    if not has_responders and user.role == UserRole.TENANT_ADMIN:
        return current
    raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not authorised to respond to wellness cases")


def _current_member(db: Session, current: CurrentUser) -> Member:
    user = db.query(User).filter(User.id == current.user_id, User.tenant_id == current.tenant_id).first()
    if user is None or user.member_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No member record linked to this account")
    member = db.query(Member).filter(Member.id == user.member_id, Member.tenant_id == current.tenant_id).first()
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    return member


@router.post("/consent")
def give_consent(
    payload: ConsentIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> dict:
    if not payload.accepted:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Consent was not accepted")
    user.wellness_consent_at = datetime.now(timezone.utc)
    db.commit()
    return {"wellness_consent_at": user.wellness_consent_at.isoformat()}


@router.get("/consent")
def get_consent_status(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)),
    user: User = Depends(get_current_db_user),
) -> dict:
    return {"wellness_consent_at": user.wellness_consent_at.isoformat() if user.wellness_consent_at else None}


@router.get("/conversations", response_model=list[WellnessConversationOut])
def list_conversations(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)),
    db: Session = Depends(get_db),
) -> list[WellnessConversation]:
    member = _current_member(db, current)
    return (
        db.query(WellnessConversation)
        .filter(WellnessConversation.tenant_id == current.tenant_id, WellnessConversation.member_id == member.id)
        .order_by(WellnessConversation.created_at.desc())
        .all()
    )


@router.post("/conversations", response_model=WellnessConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(
    kind: str = "general",
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> WellnessConversation:
    """Opens the member's thread of this kind, reusing the live one if there is
    already one - there is exactly one general / activity / reflection thread
    open at a time, so the chat's tabs always land on the same place."""
    if user.wellness_consent_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wellness chat consent not yet given")
    if kind not in engagement.CONVERSATION_KINDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown conversation kind")
    member = _current_member(db, current)
    conversation = engagement.thread_for(db, current.tenant_id, member.id, kind)
    db.commit()
    db.refresh(conversation)
    return conversation


def _authorize_conversation(db: Session, *, tenant_id: uuid.UUID, member_id: uuid.UUID, conversation_id: uuid.UUID) -> WellnessConversation:
    conversation = (
        db.query(WellnessConversation)
        .filter(
            WellnessConversation.id == conversation_id,
            WellnessConversation.tenant_id == tenant_id,
            WellnessConversation.member_id == member_id,
        )
        .first()
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conversation


@router.get("/conversations/{conversation_id}/messages", response_model=list[WellnessMessageOut])
def get_messages(
    conversation_id: uuid.UUID,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)),
    db: Session = Depends(get_db),
) -> list[WellnessMessage]:
    member = _current_member(db, current)
    _authorize_conversation(db, tenant_id=current.tenant_id, member_id=member.id, conversation_id=conversation_id)
    return (
        db.query(WellnessMessage)
        .filter(WellnessMessage.conversation_id == conversation_id)
        .order_by(WellnessMessage.created_at)
        .all()
    )


async def _flag_crisis(db: Session, *, tenant_id: uuid.UUID, conversation: WellnessConversation, member: Member, reason: str) -> None:
    """Always writes a CrisisFlag + notifies ops, regardless of what the
    model's reply text ends up saying — the human-escalation guarantee lives
    here, not in the prompt."""
    conversation.status = WellnessConversationStatus.CRISIS_FLAGGED
    already_open = (
        db.query(CrisisFlag.id)
        .filter(CrisisFlag.conversation_id == conversation.id, CrisisFlag.tenant_id == tenant_id, CrisisFlag.acknowledged_at.is_(None))
        .first()
    )
    if already_open:
        return  # a responder has not yet picked this case up - don't re-alert for every message
    flag = CrisisFlag(
        tenant_id=tenant_id, conversation_id=conversation.id, member_id=member.id,
        reason=reason, flagged_at=datetime.now(timezone.utc),
    )
    db.add(flag)
    db.flush()
    # Only designated responders (or tenant admins if none exist), and only
    # the minimum necessary: no member name, no message text, no reason.
    for responder in wellbeing_service._responders(db, tenant_id):
        await notification_service.notify(
            db, tenant_id=tenant_id, user_id=responder.id, type=NotificationType.WELLNESS_CRISIS,
            title="Wellness case needs review",
            body="A member may need urgent support. Open the case to review it.",
            link=f"/provider/wellness-flags/{conversation.id}",
        )


@router.websocket("/conversations/{conversation_id}/ws")
async def wellness_chat_ws(websocket: WebSocket, conversation_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    current = get_ws_current_user(websocket, db)
    if current.role != UserRole.MEMBER:
        await websocket.close(code=1008)
        return
    user = db.query(User).filter(User.id == current.user_id, User.tenant_id == current.tenant_id).first()
    if user is None or user.member_id is None or user.wellness_consent_at is None:
        await websocket.close(code=1008)
        return
    member = db.query(Member).filter(Member.id == user.member_id, Member.tenant_id == current.tenant_id).first()

    try:
        conversation = _authorize_conversation(
            db, tenant_id=current.tenant_id, member_id=member.id, conversation_id=conversation_id
        )
    except HTTPException:
        await websocket.close(code=1008)
        return

    tool_ctx = ToolContext(db, tenant_id=current.tenant_id, user_id=current.user_id, member=member, conversation_id=conversation_id)
    await hub.connect(conversation_id, websocket)
    try:
        while True:
            data = await websocket.receive_json()
            if data.get("type") != "message":
                continue
            body = (data.get("body") or "").strip()
            if not body:
                continue

            member_message = WellnessMessage(
                tenant_id=current.tenant_id, conversation_id=conversation_id,
                role=WellnessMessageRole.MEMBER, content=body,
            )
            db.add(member_message)
            db.flush()
            db.commit()
            await hub.broadcast(conversation_id, {
                "type": "message", "id": str(member_message.id), "role": "member",
                "content": body, "created_at": member_message.created_at.isoformat(),
            })

            earlier = [
                m.content for m in (
                    db.query(WellnessMessage)
                    .filter(WellnessMessage.conversation_id == conversation_id, WellnessMessage.role == WellnessMessageRole.MEMBER, WellnessMessage.id != member_message.id)
                    .order_by(WellnessMessage.created_at.desc())
                    .limit(4)
                    .all()
                )
            ][::-1]
            assessment = await crisis_detection.assess(body, earlier)
            crisis_reason = assessment.reason if assessment.is_crisis else None
            rag_context = None
            if assessment.is_crisis:
                await _flag_crisis(db, tenant_id=current.tenant_id, conversation=conversation, member=member, reason=assessment.reason or assessment.level)
                db.commit()
                system_prompt = build_system_prompt(mode="crisis")
            else:
                system_prompt = build_system_prompt(
                    mode="emotional" if assessment.level == crisis_detection.LEVEL_DISTRESS else "normal",
                    member_context=wellbeing_service.context_summary(db, current.tenant_id, member.id),
                )
                # Ground platform-help answers in the real FAQ corpus rather
                # than leaving them entirely to the model's general reasoning
                # — see docs/wellness-chatbot.md for how to extend it.
                docs = await wellness_rag.search(db, tenant_id=current.tenant_id, query=body, top_k=3)
                if docs:
                    rag_context = "\n\n".join(f"### {d.title}\n{d.content}" for d in docs)

            history = (
                db.query(WellnessMessage)
                .filter(WellnessMessage.conversation_id == conversation_id)
                .order_by(WellnessMessage.created_at)
                .all()
            )
            now = datetime.now(timezone.utc)
            messages = [
                {"role": "system", "content": system_prompt},
                {
                    "role": "system",
                    "content": (
                        f"Current date and time: {now.strftime('%A, %d %B %Y, %H:%M')} UTC "
                        f"(East Africa Time is UTC+3). Use this to resolve relative dates/times the member "
                        f"gives you (e.g. 'tomorrow at 10am') into an absolute ISO 8601 datetime with the "
                        f"+03:00 offset before calling any tool that needs one — never call a tool with a "
                        f"vague or relative date string."
                    ),
                },
            ]
            # Each thread has a job (see models/wellness.py's `kind`). Told to
            # the model so an activity thread actually records what it hears
            # instead of just replying warmly and losing it.
            if not assessment.is_crisis and conversation.kind == "activity":
                messages.append({
                    "role": "system",
                    "content": (
                        "This thread is where you check in on activities and challenges the member has tried. "
                        "When they tell you how one went, call record_intervention_feedback to save it. Never "
                        "press them for an answer, and never imply their points depend on replying."
                    ),
                })
            elif not assessment.is_crisis and conversation.kind == "reflection":
                messages.append({
                    "role": "system",
                    "content": (
                        "This thread is the member's weekly reflection. Ask about their week one question at a "
                        "time, call submit_weekly_reflection as they answer, and keep it short - this is a "
                        "conversation, not a form. Engagement is not evidence their health has improved; do "
                        "not tell them it is."
                    ),
                })
            if rag_context:
                messages.append({
                    "role": "system",
                    "content": f"Reference material from the Afyaco platform FAQ (use if relevant, ignore if not):\n\n{rag_context}",
                })
            for m in history[-20:]:
                role = "user" if m.role == WellnessMessageRole.MEMBER else "assistant"
                messages.append({"role": role, "content": m.content})

            all_tool_calls = []
            try:
                reply = await xeai_gateway.chat_completion(messages, tools=TOOL_SCHEMAS, reasoning_effort="low")
                tool_calls = reply.get("tool_calls") or []
                # Bounded loop, not a single round: booking commonly needs a
                # find_doctors lookup BEFORE book_appointment can run, so the
                # model needs to chain tool calls across turns. `tools` must
                # be passed on every call, not just the first, or the model
                # has no way to make that second call and comes back empty.
                rounds = 0
                while tool_calls and rounds < 4:
                    rounds += 1
                    all_tool_calls.extend(tool_calls)
                    messages.append(reply)
                    for call in tool_calls:
                        fn_name = call["function"]["name"]
                        import json as _json
                        try:
                            fn_args = _json.loads(call["function"].get("arguments") or "{}")
                        except _json.JSONDecodeError:
                            fn_args = {}
                        impl = TOOL_IMPLEMENTATIONS.get(fn_name)
                        try:
                            result = await impl(tool_ctx, fn_args) if impl else {"error": "Unknown tool"}
                        except Exception:
                            # A bug in one tool must not take down the whole
                            # websocket connection for the rest of the
                            # conversation — surface it to the model as a
                            # failed call so it can tell the member something
                            # went wrong, instead of crashing the handler.
                            logger.exception("Wellness tool '%s' failed", fn_name)
                            db.rollback()  # reset the session — a failed flush/insert leaves it unusable otherwise
                            result = {"error": f"'{fn_name}' failed unexpectedly — tell the member something went wrong and offer another way to help."}
                        messages.append({
                            "role": "tool", "tool_call_id": call.get("id"), "content": _json.dumps(result),
                        })
                    reply = await xeai_gateway.chat_completion(messages, tools=TOOL_SCHEMAS, reasoning_effort="low")
                    tool_calls = reply.get("tool_calls") or []
                reply_text = reply.get("content") or (
                    "I looked into that but don't have a clear answer to give you yet — could you tell me a "
                    "bit more, or try rephrasing?"
                )
            except xeai_gateway.XeAIGatewayError:
                reply_text = (
                    "I'm having trouble reaching the assistant right now. If this is urgent, please call "
                    "Kenya Red Cross on 1199 or go to your nearest emergency room."
                )

            reply_text = guard_reply(reply_text)
            assistant_message = WellnessMessage(
                tenant_id=current.tenant_id, conversation_id=conversation_id,
                role=WellnessMessageRole.ASSISTANT, content=reply_text,
                tool_calls=all_tool_calls or None,
            )
            db.add(assistant_message)
            db.commit()
            await hub.broadcast(conversation_id, {
                "type": "message", "id": str(assistant_message.id), "role": "assistant",
                "content": reply_text, "created_at": assistant_message.created_at.isoformat(),
                "crisis_flagged": bool(crisis_reason),
            })
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(conversation_id, websocket)


@router.get("/crisis-flags/{conversation_id}")
def get_crisis_flag(
    conversation_id: uuid.UUID,
    current: CurrentUser = Depends(require_crisis_access),
    db: Session = Depends(get_db),
) -> dict:
    conversation = (
        db.query(WellnessConversation)
        .filter(WellnessConversation.id == conversation_id, WellnessConversation.tenant_id == current.tenant_id)
        .first()
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    flag = (
        db.query(CrisisFlag)
        .filter(CrisisFlag.conversation_id == conversation_id, CrisisFlag.tenant_id == current.tenant_id)
        .order_by(CrisisFlag.flagged_at.desc())
        .first()
    )
    # Every transcript read is audit-logged.
    audit.record(
        db, tenant_id=current.tenant_id, actor_user_id=current.user_id,
        action="wellness.crisis_transcript.viewed", resource_type="wellness_conversation",
        resource_id=str(conversation.id), context=None,
    )
    db.commit()
    member = db.get(Member, conversation.member_id)
    messages = (
        db.query(WellnessMessage)
        .filter(WellnessMessage.conversation_id == conversation_id)
        .order_by(WellnessMessage.created_at)
        .all()
    )
    all_flags = (
        db.query(CrisisFlag)
        .filter(CrisisFlag.conversation_id == conversation_id, CrisisFlag.tenant_id == current.tenant_id)
        .all()
    )
    eligible_at = retention.purge_after(all_flags)
    return {
        "conversation_id": str(conversation.id),
        "member_name": member.full_name if member else None,
        "retention": {
            "days": settings.crisis_transcript_retention_days,
            "purge_enforced": settings.wellness_retention_enforce,
            "purge_after": eligible_at.isoformat() if eligible_at else None,
            "purged_at": flag.transcript_purged_at.isoformat() if flag and flag.transcript_purged_at else None,
            "legal_hold": any(f.legal_hold for f in all_flags),
            "legal_hold_reason": next((f.legal_hold_reason for f in all_flags if f.legal_hold), None),
        },
        "flag": {
            "reason": flag.reason, "flagged_at": flag.flagged_at.isoformat(),
            "acknowledged_at": flag.acknowledged_at.isoformat() if flag and flag.acknowledged_at else None,
        } if flag else None,
        "messages": [
            {"role": m.role.value, "content": m.content, "created_at": m.created_at.isoformat()} for m in messages
        ],
    }


@router.post("/crisis-flags/{conversation_id}/acknowledge")
def acknowledge_crisis_flag(
    conversation_id: uuid.UUID,
    current: CurrentUser = Depends(require_crisis_access),
    db: Session = Depends(get_db),
) -> dict:
    flags = (
        db.query(CrisisFlag)
        .filter(CrisisFlag.conversation_id == conversation_id, CrisisFlag.tenant_id == current.tenant_id)
        .all()
    )
    if not flags:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No crisis flag found for this conversation")
    # The responder reviews the whole conversation, so every open flag on it is acknowledged - otherwise an
    # older unacknowledged flag would stay "open" forever and block the retention clock.
    now = datetime.now(timezone.utc)
    for flag in flags:
        if flag.acknowledged_at is None:
            flag.acknowledged_by, flag.acknowledged_at = current.user_id, now
    db.commit()
    return {"acknowledged_at": max(f.acknowledged_at for f in flags).isoformat()}



# ===========================================================================
# Wellbeing companion: profile, goals, check-ins, progress, human support
# ===========================================================================

def _profile_out(db: Session, tenant_id: uuid.UUID, member: Member) -> dict:
    profile = wellbeing_service.get_profile(db, tenant_id, member.id)
    consented = bool(profile and profile.profiling_consent_at)
    return {
        "consent": consented,
        "profiling_consent_at": profile.profiling_consent_at.isoformat() if consented else None,
        "preferred_language": profile.preferred_language if profile else None,
        "communication_preference": profile.communication_preference if profile else None,
        "preferred_activities": (profile.preferred_activities or []) if profile else [],
        "goals": [
            {"id": str(g.id), "area": g.area, "status": g.status}
            for g in wellbeing_service.list_goals(db, tenant_id, member.id)
        ] if consented else [],
        "checked_in_today": wellbeing_service.checked_in_today(db, tenant_id, member.id) if consented else False,
        "reminders": {
            "enabled": bool(consented and profile.reminders_consent_at),
            "hour": profile.reminder_hour if profile else 8,
        },
        "journey": (
            journeys_api.out(j) if consented and (j := journeys.active_journey(db, tenant_id, member.id)) else None
        ),
    }


def _wb(call):
    try:
        return call()
    except wellbeing_service.WellbeingError as exc:
        text = str(exc)
        code = status.HTTP_403_FORBIDDEN if text.startswith("consent_required") else status.HTTP_400_BAD_REQUEST
        raise HTTPException(code, text)


@router.get("/profile")
def get_wellbeing_profile(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    return _profile_out(db, current.tenant_id, _current_member(db, current))


@router.post("/profile/consent")
def give_profiling_consent(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    wellbeing_service.give_profiling_consent(db, current.tenant_id, member.id)
    db.commit()
    return _profile_out(db, current.tenant_id, member)


@router.delete("/profile/consent")
def withdraw_profiling_consent(
    erase: bool = False,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """Withdraw consent to personalised support. erase=true also deletes the
    member's goals, check-ins and microstep history."""
    member = _current_member(db, current)
    wellbeing_service.withdraw_profiling_consent(db, current.tenant_id, member.id, erase=erase)
    db.commit()
    return _profile_out(db, current.tenant_id, member)


@router.patch("/profile")
def patch_wellbeing_profile(
    payload: ProfilePatchIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    profile = _wb(lambda: wellbeing_service.require_consent(db, current.tenant_id, member.id))
    if payload.preferred_language is not None:
        if payload.preferred_language not in ("en", "sw", ""):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "preferred_language must be 'en' or 'sw'")
        profile.preferred_language = payload.preferred_language or None
    if payload.communication_preference is not None:
        profile.communication_preference = payload.communication_preference[:120] or None
    if payload.preferred_activities is not None:
        profile.preferred_activities = [a[:40] for a in payload.preferred_activities[:10]]
    db.commit()
    return _profile_out(db, current.tenant_id, member)


@router.get("/goals")
def list_goals(current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db)) -> list[dict]:
    member = _current_member(db, current)
    return _profile_out(db, current.tenant_id, member)["goals"]


@router.post("/goals", status_code=status.HTTP_201_CREATED)
def set_goals(
    payload: GoalsIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> list[dict]:
    member = _current_member(db, current)
    _wb(lambda: wellbeing_service.set_goals(db, current.tenant_id, member.id, payload.areas, payload.note))
    db.commit()
    return _profile_out(db, current.tenant_id, member)["goals"]


@router.patch("/goals/{goal_id}")
def update_goal(
    goal_id: uuid.UUID, payload: GoalStatusIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    goal = _wb(lambda: wellbeing_service.set_goal_status(db, current.tenant_id, member.id, goal_id, payload.status))
    db.commit()
    return {"id": str(goal.id), "area": goal.area, "status": goal.status}


@router.post("/checkins", status_code=status.HTTP_201_CREATED)
def post_checkin(
    payload: CheckInIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    checkin = _wb(lambda: wellbeing_service.save_checkin(
        db, current.tenant_id, member.id, mood=payload.mood, energy=payload.energy, sleep=payload.sleep, note=payload.note,
    ))
    db.commit()
    return {"id": str(checkin.id), "created_at": checkin.created_at.isoformat()}


@router.get("/checkins")
def get_checkins(
    days: int = 30,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> list[dict]:
    member = _current_member(db, current)
    _wb(lambda: wellbeing_service.require_consent(db, current.tenant_id, member.id))
    rows = wellbeing_service.list_checkins(db, current.tenant_id, member.id, days=max(1, min(days, 90)))
    return [{"id": str(c.id), "mood": c.mood, "energy": c.energy, "sleep": c.sleep, "created_at": c.created_at.isoformat()} for c in rows]


@router.get("/progress")
def get_progress(
    days: int = 7,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    _wb(lambda: wellbeing_service.require_consent(db, current.tenant_id, member.id))
    return wellbeing_service.progress(db, current.tenant_id, member.id, days=max(1, min(days, 90)))


def _support_out(r: HumanSupportRequest, *, staff: bool = False, member_name: str | None = None) -> dict:
    out = {
        "id": str(r.id), "urgency": r.urgency, "reason": r.reason, "status": r.status,
        "created_at": r.created_at.isoformat(), "respond_by": r.due_by.isoformat(),
        "overdue": wellbeing_service.is_overdue(r),
        "accepted_at": r.accepted_at.isoformat() if r.accepted_at else None,
    }
    if staff:
        out["member_name"] = member_name
    return out


@router.post("/human-support", status_code=status.HTTP_201_CREATED)
async def request_human_support(
    payload: HumanSupportIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """A real hand-off: creates a tracked request with an owner and deadline,
    notifies the responders, and returns an acknowledgement. Not for
    emergencies - the UI shows emergency guidance alongside this."""
    member = _current_member(db, current)
    conversation_id = None
    if payload.conversation_id:
        conversation_id = _authorize_conversation(
            db, tenant_id=current.tenant_id, member_id=member.id, conversation_id=payload.conversation_id
        ).id
    request = await wellbeing_service.create_support_request(
        db, tenant_id=current.tenant_id, member=member, conversation_id=conversation_id,
        reason=payload.reason, urgency=payload.urgency,
    )
    db.commit()
    return _support_out(request)


@router.get("/human-support")
def my_support_requests(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> list[dict]:
    member = _current_member(db, current)
    rows = (
        db.query(HumanSupportRequest)
        .filter(HumanSupportRequest.tenant_id == current.tenant_id, HumanSupportRequest.member_id == member.id)
        .order_by(HumanSupportRequest.created_at.desc()).limit(20).all()
    )
    return [_support_out(r) for r in rows]


@router.get("/support-requests")
def list_support_requests(
    current: CurrentUser = Depends(require_crisis_access), db: Session = Depends(get_db),
) -> list[dict]:
    rows = (
        db.query(HumanSupportRequest)
        .filter(HumanSupportRequest.tenant_id == current.tenant_id)
        .order_by(HumanSupportRequest.created_at.desc()).limit(100).all()
    )
    names = {m.id: m.full_name for m in db.query(Member).filter(Member.id.in_({r.member_id for r in rows})).all()} if rows else {}
    return [_support_out(r, staff=True, member_name=names.get(r.member_id)) for r in rows]


@router.post("/support-requests/{request_id}/accept")
def accept_support_request(
    request_id: uuid.UUID, current: CurrentUser = Depends(require_crisis_access), db: Session = Depends(get_db),
) -> dict:
    request = _wb(lambda: wellbeing_service.accept_support_request(db, current.tenant_id, request_id, current.user_id))
    db.commit()
    return _support_out(request)


@router.post("/support-requests/{request_id}/resolve")
def resolve_support_request(
    request_id: uuid.UUID, current: CurrentUser = Depends(require_crisis_access), db: Session = Depends(get_db),
) -> dict:
    request = _wb(lambda: wellbeing_service.resolve_support_request(db, current.tenant_id, request_id, current.user_id))
    db.commit()
    return _support_out(request)


@router.patch("/responders/{user_id}")
def set_crisis_responder(
    user_id: uuid.UUID, payload: ResponderIn,
    current: CurrentUser = Depends(require_roles(UserRole.TENANT_ADMIN)), db: Session = Depends(get_db),
) -> dict:
    """Tenant admins designate which staff may respond to wellness cases."""
    target = db.query(User).filter(User.id == user_id, User.tenant_id == current.tenant_id).first()
    if target is None or target.role == UserRole.MEMBER:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff user not found")
    target.crisis_responder = payload.crisis_responder
    audit.record(
        db, tenant_id=current.tenant_id, actor_user_id=current.user_id,
        action="wellness.responder.changed", resource_type="user", resource_id=str(target.id),
        context={"crisis_responder": payload.crisis_responder},
    )
    db.commit()
    return {"user_id": str(target.id), "crisis_responder": target.crisis_responder}



# ---- reminders & journeys ---------------------------------------------------

@router.put("/reminders")
def put_reminders(
    payload: ReminderIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """Turn the daily check-in reminder on/off and set its hour (East Africa
    Time). Its own consent: off by default, in-app notification only, with
    generic text that carries no wellbeing content."""
    member = _current_member(db, current)
    _wb(lambda: journeys_api.set_reminders(db, current.tenant_id, member.id, enabled=payload.enabled, hour=payload.hour))
    db.commit()
    return _profile_out(db, current.tenant_id, member)["reminders"]


@router.get("/journeys/catalogue")
def journeys_catalogue(current: CurrentUser = Depends(require_roles(UserRole.MEMBER))) -> list[dict]:
    return journeys.catalogue()


@router.post("/journeys", status_code=status.HTTP_201_CREATED)
def start_journey(
    payload: JourneyStartIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    journey = _wb(lambda: journeys_api.start(db, current.tenant_id, member.id, payload.code))
    db.commit()
    return journeys_api.out(journey)


@router.delete("/journeys/{journey_id}")
def stop_journey(
    journey_id: uuid.UUID,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    journey = _wb(lambda: journeys_api.stop(db, current.tenant_id, member.id, journey_id))
    db.commit()
    return journeys_api.out(journey)



# ---- challenges & rewards ---------------------------------------------------

@router.get("/challenges")
def list_challenges(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    available = _wb(lambda: challenges.list_available(db, current.tenant_id, member.id))
    mine = challenges.my_challenges(db, current.tenant_id, member.id)
    db.commit()  # refresh() may have closed an expired challenge
    return {"available": available, "mine": mine}


@router.post("/challenges", status_code=status.HTTP_201_CREATED)
def join_challenge(
    payload: ChallengeJoinIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    result = _wb(lambda: challenges.join(db, current.tenant_id, member.id, payload.code))
    db.commit()
    return result


@router.post("/challenges/{member_challenge_id}/log")
def log_challenge_day(
    member_challenge_id: uuid.UUID,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """The member confirms they did today's activity."""
    member = _current_member(db, current)
    result = _wb(lambda: challenges.log_today(db, current.tenant_id, member.id, member_challenge_id))
    db.commit()
    return result


@router.delete("/challenges/{member_challenge_id}")
def leave_challenge(
    member_challenge_id: uuid.UUID,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    result = _wb(lambda: challenges.leave(db, current.tenant_id, member.id, member_challenge_id))
    db.commit()
    return result


@router.post("/challenges/{member_challenge_id}/pause")
def pause_challenge(
    member_challenge_id: uuid.UUID,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """Stops the daily nudge without losing progress - no deadline keeps
    running while paused."""
    member = _current_member(db, current)
    result = _wb(lambda: challenges.pause(db, current.tenant_id, member.id, member_challenge_id))
    db.commit()
    return result


@router.post("/challenges/{member_challenge_id}/resume")
def resume_challenge(
    member_challenge_id: uuid.UUID,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    result = _wb(lambda: challenges.resume(db, current.tenant_id, member.id, member_challenge_id))
    db.commit()
    return result


@router.get("/rewards")
def get_rewards(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    _wb(lambda: wellbeing_service.require_consent(db, current.tenant_id, member.id))
    return rewards.summary(db, current.tenant_id, member.id)



# ---- retention ---------------------------------------------------------------

@router.post("/crisis-flags/{conversation_id}/hold")
def set_legal_hold(
    conversation_id: uuid.UUID, payload: LegalHoldIn,
    current: CurrentUser = Depends(require_roles(UserRole.TENANT_ADMIN)), db: Session = Depends(get_db),
) -> dict:
    """Place or release a legal hold on a flagged conversation's transcript.
    A held transcript is never purged. A reason is required to place one;
    every change is audit-logged."""
    flags = (
        db.query(CrisisFlag)
        .filter(CrisisFlag.conversation_id == conversation_id, CrisisFlag.tenant_id == current.tenant_id)
        .all()
    )
    if not flags:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No crisis flag found for this conversation")
    reason = (payload.reason or "").strip()
    if payload.hold and not reason:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A reason is required to place a legal hold")
    for f in flags:
        f.legal_hold = payload.hold
        f.legal_hold_reason = reason[:300] if payload.hold else None
    audit.record(
        db, tenant_id=current.tenant_id, actor_user_id=current.user_id,
        action="wellness.legal_hold.placed" if payload.hold else "wellness.legal_hold.released",
        resource_type="wellness_conversation", resource_id=str(conversation_id), context={"reason": reason[:300]} if payload.hold else None,
    )
    db.commit()
    return {"conversation_id": str(conversation_id), "legal_hold": payload.hold}


@router.delete("/conversations")
def delete_my_chat_history(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """The member deletes their chat history. Never-flagged conversations are
    deleted now; safety-flagged ones are kept for the retention period."""
    member = _current_member(db, current)
    result = retention.delete_member_conversations(db, current.tenant_id, member.id)
    audit.record(
        db, tenant_id=current.tenant_id, actor_user_id=current.user_id,
        action="wellness.conversations.deleted_by_member", resource_type="member", resource_id=str(member.id),
        context={"deleted": result["deleted"], "retained": result["retained"]},
    )
    db.commit()
    return result


# ---- recommended microsteps (used by the "Recommended for you" card) --------

@router.get("/microsteps/recommended")
def recommended_microsteps(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> list[dict]:
    """Up to 2 approved microsteps matching the member's goals, same ranking
    the chatbot tool uses. Returns [] (not an error) without consent, so the
    page can simply hide the section rather than show a 403."""
    member = _current_member(db, current)
    if not wellbeing_service.has_profiling_consent(db, current.tenant_id, member.id):
        return []
    items = wellbeing_service.find_microsteps(db, current.tenant_id, member.id, limit=2)
    return [
        {
            "id": str(i.id), "title": i.title, "description": i.description,
            "duration": i.duration_label or f"{i.duration_minutes} minutes", "category": i.category,
            # Shown in the instructions modal before the member commits to it.
            "difficulty": i.difficulty,
            "follow_up_question": i.follow_up_question, "safety_notes": i.safety_notes or [],
        }
        for i in items
    ]


@router.post("/microsteps/{intervention_id}/try")
async def try_microstep(
    intervention_id: uuid.UUID,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """The member taps "Try this activity" on a recommendation - records it as
    offered and tried, then asks how it went in the activity thread straight
    away and hands back that thread so the page can open the chat on it. Asked
    here rather than from a background job so there is no wait before the
    question appears."""
    member = _current_member(db, current)

    def do():
        record = wellbeing_service.offer_microstep(db, current.tenant_id, member.id, intervention_id)
        return wellbeing_service.record_feedback(
            db, current.tenant_id, member.id, record.id, status="tried", helpful=None, feedback=None,
        )

    record = _wb(do)
    step = db.get(WellbeingIntervention, intervention_id)
    conversation = engagement.thread_for(db, current.tenant_id, member.id, "activity")
    if conversation is not None and step is not None:
        question = step.follow_up_question or "How did it feel?"
        await engagement.post_assistant_message(
            db, current.tenant_id, member.id,
            f"You just tried {step.title}. {question} No pressure to answer - skip it if you would rather not.",
            kind="activity",
        )
    db.commit()
    return {
        "id": str(record.id), "status": record.status,
        "conversation_id": str(conversation.id) if conversation is not None else None,
    }


# ---- microstep reflection ---------------------------------------------------

@router.post("/microsteps/interventions/{record_id}/reflect")
def reflect_on_microstep(
    record_id: uuid.UUID, payload: ReflectIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """Optional 4-option reflection on a microstep already marked tried -
    never a condition for the points it already earned."""
    member = _current_member(db, current)
    record = _wb(lambda: wellbeing_service.record_feedback(
        db, current.tenant_id, member.id, record_id, status="tried", rating=payload.rating,
    ))
    db.commit()
    return {"id": str(record.id), "status": record.status, "rating": record.feedback_rating}


# ---- personal action plans (intentions) --------------------------------------

@router.post("/microsteps/{intervention_id}/intention", status_code=status.HTTP_201_CREATED)
def set_intention(
    intervention_id: uuid.UUID, payload: IntentionIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    row = _wb(lambda: wellbeing_service.set_intention(
        db, current.tenant_id, member.id, intervention_id, frequency=payload.frequency, preferred_time=payload.preferred_time,
    ))
    db.commit()
    return {"id": str(row.id), "frequency": row.frequency, "preferred_time": row.preferred_time}


@router.get("/intentions")
def list_intentions(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> list[dict]:
    member = _current_member(db, current)
    rows = wellbeing_service.list_intentions(db, current.tenant_id, member.id)
    return [
        {
            "id": str(intention.id), "frequency": intention.frequency, "preferred_time": intention.preferred_time,
            "microstep_id": str(step.id), "microstep_title": step.title,
        }
        for intention, step in rows
    ]


@router.delete("/intentions/{intention_id}")
def delete_intention(
    intention_id: uuid.UUID,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    _wb(lambda: wellbeing_service.delete_intention(db, current.tenant_id, member.id, intention_id))
    db.commit()
    return {"deleted": True}


# ---- weekly reflection -------------------------------------------------------

@router.get("/reflections/current")
def current_reflection(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    member = _current_member(db, current)
    return _wb(lambda: wellbeing_service.get_reflection_status(db, current.tenant_id, member.id))


@router.post("/reflections")
def submit_reflection(
    payload: WeeklyReflectionIn,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)), db: Session = Depends(get_db),
) -> dict:
    """Every field is optional, and skip=true submits an empty one so the
    prompt stops reappearing for the week without forcing an answer."""
    member = _current_member(db, current)
    row = _wb(lambda: wellbeing_service.submit_weekly_reflection(
        db, current.tenant_id, member.id, went_well=payload.went_well, found_difficult=payload.found_difficult,
        focus_next=payload.focus_next, skip=payload.skip,
    ))
    db.commit()
    return {"week_start": row.week_start, "skipped": row.skipped}
