# Wellness chat data - retention policy (DRAFT for review)

**Status: draft. Not legal advice.** Every period below is a placeholder chosen so the system has a safe, explicit
default. They must be confirmed by whoever owns data-protection compliance for this service (and counsel) before any
deletion is switched on. Health and mental-health information is sensitive personal data; the questions under
"Decisions needed" are the ones that need an answer from a person, not from engineering.

## What the system does today

| Data | Where | Kept | Removed |
|---|---|---|---|
| Ordinary wellness chat messages | `wellness_messages` | Until the member deletes them ("Delete my chat history") | Immediately on the member's request. **No automatic expiry yet.** |
| Safety-flagged conversation transcript | `wellness_messages` for a conversation with a `crisis_flags` row | Until the retention period after the **last flag was acknowledged** by a responder | Automatically, only if enforcement is switched on (see below). Messages up to the acknowledgement are deleted; later messages are not. |
| Crisis flag record | `crisis_flags` | Indefinitely, as metadata only (who flagged, when, who acknowledged) | After a purge the free-text `reason` is reduced to its source (e.g. "keyword: removed under retention policy"). |
| Human-support request text | `human_support_requests.reason` | Until the retention period after it was resolved | Replaced with "[removed under retention policy]" on the same schedule. |
| Audit log (who viewed a transcript, holds, purges) | `audit_logs` | Not covered here - append-only by design | Not removed by this policy. It contains no message content. |
| Goals, check-ins, microsteps, points, challenges | wellbeing tables | Until the member withdraws or erases | Immediately on "Turn off and delete my data". |

## Rules the system enforces (in code, with tests)

1. **Never purged while the case is open.** Any unacknowledged flag, any legal hold, or any still-open human-support
   request on the conversation blocks purging of that conversation.
2. **The clock starts at acknowledgement,** not at the time of the message, so a case nobody reviewed is never silently
   deleted. Flags left unreviewed for more than 7 days are counted in the daily report.
3. **Legal hold.** A tenant admin can place a hold (a reason is required) and release it. A held transcript is never purged.
   Both actions are audit-logged.
4. **Off by default.** `WELLNESS_RETENTION_ENFORCE=false`. While off, a daily sweep only writes an audit entry
   (`wellness.retention.dry_run`) listing what it *would* remove. Turning enforcement on is a deliberate configuration change.
   When on, each purge is audit-logged (`wellness.retention.purged`) with counts, never content.
5. **Member deletion.** A member can delete their chat history. Conversations that were never safety-flagged are deleted at
   once. Safety-flagged conversations are kept for the retention period (they may be needed by a clinician or a review),
   hidden from the member's chat, and removed automatically afterwards. The member is told this plainly when they delete.
6. **Access.** Only designated crisis responders (or tenant admins when none are designated) can read a flagged transcript;
   every read is audit-logged; notifications contain no names or message text.

## Placeholders to set

| Setting | Default | Meaning |
|---|---|---|
| `CRISIS_TRANSCRIPT_RETENTION_DAYS` | 365 | Days after the last flag is acknowledged before the transcript is eligible |
| `WELLNESS_RETENTION_ENFORCE` | false | Actually delete (true) or only report (false) |
| `WELLNESS_RETENTION_SWEEP_HOUR` | 2 | Hour (East Africa Time) the daily sweep runs |

## Decisions needed (not engineering questions)

1. **How long** must a crisis transcript be kept after review, and what is the lawful basis and purpose for keeping it
   that long? (Duty of care, clinical follow-up, complaints, and legal claims all point in different directions.)
2. **Should the free-text transcript be deleted, or redacted/anonymised** so statistics survive? Today it is deleted and only
   metadata is kept.
3. **Member erasure of safety-flagged chats:** is it acceptable to keep them for the retention period after a member asks
   to delete, or must they be deleted immediately unless a hold applies? The current behaviour is the former.
4. **Ordinary (non-flagged) chats** currently have no automatic expiry. Should they, and after how long?
5. **Who may place a legal hold** and who reviews holds periodically (a hold with no review is indefinite retention).
6. **Backups:** deleted rows persist in database backups until those expire. The backup retention must be consistent with
   this policy; this system does not manage backups.
7. **Data-protection registration, impact assessment and breach procedures** for this processing - and whether the insurer or
   Afyaco is the controller for it.
8. **Review cadence** for this policy and for the 1199 helpline entry (the only verified crisis contact in config).

## Switching enforcement on (when decided)

1. Set the retention days to the agreed value.
2. Run for a while with enforcement off and read the `wellness.retention.dry_run` audit entries to confirm they match
   expectations (counts of conversations, messages, held cases, unreviewed flags).
3. Set `WELLNESS_RETENTION_ENFORCE=true` and redeploy. Purging is **irreversible**; take a backup first.
