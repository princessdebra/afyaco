"""Retention of wellness crisis transcripts.

What this does, exactly:
- A flagged conversation's transcript becomes eligible for removal
  `crisis_transcript_retention_days` after its LAST flag was acknowledged by a
  responder. Messages up to that acknowledgement are deleted; messages sent
  after it are not (they belong to later events).
- It is NEVER purged while: any flag is unacknowledged, a legal hold is set,
  or a human-support request linked to the conversation is still open.
- After a purge the flag keeps only metadata (who/when/acknowledged) with the
  free-text reason reduced to its source; the audit log is untouched.
- Free-text reasons on resolved human-support requests are scrubbed on the
  same schedule.
- Nothing is deleted unless `wellness_retention_enforce` is true. Otherwise the
  sweep only writes a dry-run audit entry saying what it WOULD remove.

The retention period is a placeholder in config, not legal advice: see
docs/wellness-data-retention-policy.md.
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tenant import Tenant
from app.models.wellbeing import HumanSupportRequest
from app.models.wellness import (
    CrisisFlag, WellnessConversation, WellnessConversationStatus, WellnessMessage,
)
from app.services import audit

SCRUBBED_REQUEST = "[removed under retention policy]"
UNREVIEWED_AFTER = timedelta(days=7)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _scrub_reason(reason: str) -> str:
    source = reason.split(":", 1)[0].strip() if reason else "unknown"
    return f"{source}: removed under retention policy"


def _flags_by_conversation(db: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, list[CrisisFlag]]:
    out: dict[uuid.UUID, list[CrisisFlag]] = {}
    for flag in db.query(CrisisFlag).filter(CrisisFlag.tenant_id == tenant_id):
        out.setdefault(flag.conversation_id, []).append(flag)
    return out


def purge_after(flags: list[CrisisFlag], days: int | None = None) -> datetime | None:
    """When this conversation's transcript becomes eligible, or None if it
    cannot be yet (unacknowledged, on hold, or already purged)."""
    days = settings.crisis_transcript_retention_days if days is None else days
    pending = [f for f in flags if f.transcript_purged_at is None]
    if not pending or any(f.legal_hold or f.acknowledged_at is None for f in flags):
        return None
    return max(f.acknowledged_at for f in pending) + timedelta(days=days)


def _open_requests(db: Session, conversation_id: uuid.UUID) -> bool:
    return (
        db.query(HumanSupportRequest.id)
        .filter(HumanSupportRequest.conversation_id == conversation_id, HumanSupportRequest.status != "resolved")
        .first() is not None
    )


def sweep(db: Session, *, tenant_id: uuid.UUID | None = None, enforce: bool | None = None, now: datetime | None = None, days: int | None = None) -> dict:
    """One retention pass. Returns {tenant_id: counts}. `enforce` defaults to
    the config flag; when false nothing is modified except a dry-run audit entry."""
    enforce = settings.wellness_retention_enforce if enforce is None else enforce
    now = now or _now()
    days = settings.crisis_transcript_retention_days if days is None else days
    tenants = [tenant_id] if tenant_id else [t.id for t in db.query(Tenant.id)]
    report: dict = {}

    for tid in tenants:
        counts = {"conversations": 0, "messages": 0, "flags": 0, "requests": 0, "held": 0, "unreviewed_flags": 0}
        for conv_id, flags in _flags_by_conversation(db, tid).items():
            if any(f.legal_hold for f in flags):
                counts["held"] += 1
            if any(f.acknowledged_at is None and f.flagged_at < now - UNREVIEWED_AFTER for f in flags):
                counts["unreviewed_flags"] += 1
            eligible_at = purge_after(flags, days)
            if eligible_at is None or eligible_at > now or _open_requests(db, conv_id):
                continue
            pending = [f for f in flags if f.transcript_purged_at is None]
            cutoff = max(f.acknowledged_at for f in pending)
            msgs = db.query(WellnessMessage).filter(WellnessMessage.conversation_id == conv_id, WellnessMessage.created_at <= cutoff)
            counts["conversations"] += 1
            counts["flags"] += len(pending)
            counts["messages"] += msgs.count()
            linked = db.query(HumanSupportRequest).filter(
                HumanSupportRequest.conversation_id == conv_id, HumanSupportRequest.reason != SCRUBBED_REQUEST)
            counts["requests"] += linked.count()
            if enforce:
                msgs.delete(synchronize_session=False)
                for f in pending:
                    f.reason = _scrub_reason(f.reason)
                    f.transcript_purged_at = now
                for r in linked:
                    r.reason = SCRUBBED_REQUEST

        old = db.query(HumanSupportRequest).filter(
            HumanSupportRequest.tenant_id == tid, HumanSupportRequest.status == "resolved",
            HumanSupportRequest.resolved_at < now - timedelta(days=days), HumanSupportRequest.reason != SCRUBBED_REQUEST,
        )
        counts["requests"] += old.count()
        if enforce:
            for r in old:
                r.reason = SCRUBBED_REQUEST

        report[tid] = counts
        if any(counts[k] for k in ("conversations", "messages", "flags", "requests")) or counts["unreviewed_flags"]:
            audit.record(
                db, tenant_id=tid, actor_user_id=None,
                action="wellness.retention.purged" if enforce else "wellness.retention.dry_run",
                resource_type="tenant", resource_id=str(tid), context={**counts, "retention_days": days},
            )
    db.flush()
    return report


def delete_member_conversations(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> dict:
    """The member's own request to delete their chat history. Conversations
    that were never safety-flagged are deleted outright. Safety-flagged ones
    are kept for the retention period (a safety record a clinician may need)
    and removed automatically after it; they are closed so they no longer
    appear in the member's chat."""
    flags = _flags_by_conversation(db, tenant_id)
    deleted = retained = 0
    for conv in db.query(WellnessConversation).filter(WellnessConversation.tenant_id == tenant_id, WellnessConversation.member_id == member_id):
        if conv.id in flags:
            if conv.status != WellnessConversationStatus.CLOSED:
                conv.status = WellnessConversationStatus.CLOSED
            retained += 1
            continue
        db.query(HumanSupportRequest).filter(HumanSupportRequest.conversation_id == conv.id).update({"conversation_id": None})
        db.query(WellnessMessage).filter(WellnessMessage.conversation_id == conv.id).delete(synchronize_session=False)
        db.delete(conv)
        deleted += 1
    db.flush()
    return {"deleted": deleted, "retained": retained, "retention_days": settings.crisis_transcript_retention_days}
