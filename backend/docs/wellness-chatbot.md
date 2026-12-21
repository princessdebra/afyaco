# AI Wellness & Telemedicine Chatbot

A conversational assistant members can talk to about wellness/mental health,
and that can act on the platform on their behalf (book/cancel appointments,
check prescriptions/lab results/claims/benefits) via real tool-calls into the
existing APIs — not a separate re-implementation.

## Setup

1. Get a real XeAI Gateway API key from the gateway admin.
2. Put it in the devserver's `.env` as `XEAI_GATEWAY_API_KEY=sk-...` — never
   commit it, never paste it into chat with an AI assistant.
3. `XEAI_GATEWAY_BASE_URL`, `XEAI_CHAT_MODEL`, `XEAI_EMBED_MODEL` all have
   sane defaults in `app/core/config.py` and don't need to be set unless the
   gateway's address or model names change.
4. Run the new migration (`alembic upgrade head`).

## Architecture

- `app/models/wellness.py` — `WellnessConversation`, `WellnessMessage`,
  `WellnessDoc` (FAQ/RAG corpus), `CrisisFlag`.
- **Conversation kinds.** A member has up to three live threads, one per
  `WellnessConversation.kind`: `general` (their own questions), `activity`
  (check-ins on microsteps and challenges) and `reflection` (the weekly one).
  They are the chat panel's tabs. The split exists so a proactive check-in
  never interrupts a conversation the member started — before it, a weekly
  reflection could land mid-sentence in whatever they were discussing.
  `engagement.thread_for(db, tenant_id, member_id, kind)` resolves (and
  creates) the live thread; `engagement.post_assistant_message(...,
  kind=...)` is how every proactive message picks one. `POST
  /wellness/conversations?kind=` is idempotent per kind, so the frontend can
  call it on every tab switch. The WS loop appends a short system message per
  kind telling the model that thread's job (e.g. "call
  `record_intervention_feedback` when they tell you how one went").
- `app/services/xeai_gateway.py` — thin REST client for the gateway's
  OpenAI-compatible `/chat/completions` and `/embeddings`, mirroring
  `app/services/translation.py`'s existing pattern.
- `app/services/crisis_detection.py` — two layers: a keyword pre-filter
  (`keyword_prefilter`, deterministic, unit-tested) and a gateway-backed
  classifier (`classify`). Either flagging is enough (`detect`).
- `app/services/wellness_rag.py` — cosine-similarity search over
  `WellnessDoc` in plain Python. No vector store exists in this stack; this
  is fine for a corpus of a few hundred chunks. If the corpus grows into the
  tens of thousands, revisit (pgvector, or a dedicated vector store).
- `app/services/wellness_tools.py` — the tool-call schemas + implementations
  the model can invoke. Every implementation is hard-scoped to the
  authenticated member's own `member_id` in Python, never just by prompt
  instruction — see `tests/test_wellness.py` for the scoping tests this
  rests on.
- `app/services/wellness_prompts.py` — the system prompts (base, mental
  health, crisis, platform-help hint).
- `app/api/v1/wellness.py` — consent, conversations CRUD, the WS chat loop,
  and the ops-facing crisis-flag review/acknowledge endpoints.

## Crisis-line numbers

`settings.kenya_crisis_lines` (in `app/core/config.py`) is a list of
`{name, number, kind}`. Currently just Kenya Red Cross (1199), the only
number verified against an official source at the time this was built
(redcross.or.ke/contact-us). To add more:

1. Verify the number against an official source yourself — do not add a
   number recalled from memory or an unofficial site.
2. Add an entry to the `kenya_crisis_lines` list.
3. `crisis_system_prompt()` in `wellness_prompts.py` already builds its text
   from this list — no prompt or code change needed beyond the config.

## Extending the FAQ/platform-help corpus

`scripts/seed_wellness_docs.py` seeds a starter set of platform-help FAQs
(booking, prescriptions, lab tests, claims, benefits, dependants, order
inquiries, identity verification, notifications) for every tenant —
idempotent, safe to re-run. The WS chat loop (`app/api/v1/wellness.py`)
calls `wellness_rag.search()` on every non-crisis message and, if it finds
matches, injects them as a reference system message before calling the
gateway — platform-help answers are grounded in this corpus, not left
entirely to the model's general reasoning.

Add more rows to `WellnessDoc` (category `platform_help` for "how do I..."
questions, `wellness_general` reserved for a future licensed external
health-content corpus — do not fill it with recalled general health
information). Call `wellness_rag.embed_doc()` once per row after
creating/editing it (the seed script already does this for you).

## Adding more tool-calls

Add a schema to `TOOL_SCHEMAS` and an implementation to
`TOOL_IMPLEMENTATIONS` in `wellness_tools.py`. Every new implementation must
take a `ToolContext` (never a raw member_id from model output) and filter
every query by `ctx.member.id`/`ctx.tenant_id`.

## Testing

- `tests/test_wellness.py` — CI-safe, deterministic: crisis-keyword
  detection and member-data-scoping (including the "ask it to cancel someone
  else's appointment" privacy-attack scenario).
- `scripts/wellness_live_check.py` — manual, optional: runs real scenarios
  against the live gateway so a human can judge conversational quality. Not
  run in CI (flaky against a live LLM, burns gateway budget).

## Future work

- A real "vetted external health sources" RAG corpus, once licensed/approved
  content is supplied — `WellnessDoc.category = wellness_general` is where
  it would live.
- More crisis-line numbers once vetted (see above).
- A fine-tuning pass on real (anonymized, consented) conversation logs once
  there's enough volume to make it worthwhile.

---

## Wellbeing companion layer

Built on top of the chatbot above without changing its socket, auth or booking tools.

**Consent is per purpose.** `User.wellness_consent_at` = use the chat. `MemberWellbeingProfile.profiling_consent_at` =
personalised support (goals, check-ins, microstep history). Every profile/goal/check-in/microstep tool and endpoint
refuses with `consent_required` until the member opts in. `DELETE /wellness/profile/consent?erase=true` withdraws and
deletes the member's profile, goals, check-ins and microstep history.

**Data it may use.** Only what the member told the assistant (goals, preferences, self-reported 1-5 check-ins). It is not
given appointments, prescriptions, lab results or claims to personalise advice, and never infers a condition.

**Microsteps** (`wellbeing_interventions`). The assistant offers only rows with `approval_status = 'approved'`.
`scripts/seed_microsteps.py` inserts a generic starter set as **draft** - none are offered until a qualified reviewer
approves them: `python scripts/seed_microsteps.py --approve CODE --reviewer "Name"`. Add Kiswahili as separate rows
(`language='sw'`) written and reviewed by a native-speaking clinician.

**Risk classification.** `crisis_detection.assess()` returns `none | distress | self_harm_risk | medical_emergency`.
Keyword layer (English + Kiswahili) first, then a model classifier that also sees the member's last four messages. If the
model is unavailable, deterministic distress keywords still select the empathy-first prompt. The Kiswahili phrases and
the classifier's false-positive/negative rate **need clinical and native-speaker testing before relying on them.**

**Human hand-off.** `POST /wellness/human-support` (and the `request_human_support` tool) creates a tracked
`HumanSupportRequest` with a respond-by time (`SUPPORT_SLA_ROUTINE_MINUTES` / `SUPPORT_SLA_URGENT_MINUTES`, defaults
240 / 30 - placeholders, set to what the team commits to), notifies responders, and acknowledges to the member. Staff work
the queue at `/provider/wellness-support`. Overdue requests are flagged there; **automatic escalation of unacknowledged
requests needs a background scheduler, which does not exist yet.**

**Who can see crisis cases.** Only users with `crisis_responder = true` (set by a tenant admin via
`PATCH /wellness/responders/{user_id}`). If a tenant has none, its TENANT_ADMINs are the fallback. Notifications carry no
name or message text, and every transcript read is written to the audit log (`wellness.crisis_transcript.viewed`).

**Background engagement** (`services/engagement.py`). The engagement service decides *when*; the chat handles the
conversation. Durable jobs in `engagement_jobs` (idempotent `dedupe_key`), claimed with `FOR UPDATE SKIP LOCKED` by a
60-second loop started in `app/main.py`; failed jobs retry 3 times with backoff, then are marked `failed`; jobs a crashed
worker left `running` are recovered after 10 minutes. Three job kinds:
- `checkin_reminder` - daily, at the member's chosen hour (East Africa Time). **Its own consent, off by default.** Skipped if
  they already checked in today, and re-checks consent when it runs.
- `journey_step` - a 7-day guided journey (`sleep_7day`, `stress_7day`, defined in `services/journeys.py`). Each day's message is
  built from the approved microsteps and the member's recorded data, with no model involved: nothing unapproved is offered,
  nothing is claimed done unless the member said so, and day 7's figures come from the database. One active journey at a time.
- `support_escalation` - at a request's respond-by time, if still `open`, alerts responders **and** tenant admins.

Delivery is in-app only: a notification (title "Afyaco", generic text, no wellbeing content) plus the message waiting in the
chat. There is **no phone push channel**. Withdrawing consent cancels everything proactive; erase also deletes the jobs.
Add a journey by adding an entry to `JOURNEYS` (a 7-item plan of `baseline|step|followup|adapt|reinforce|reflect`).

**Challenges, points and badges** (`services/challenges.py`, `services/rewards.py`). No challenge/points system existed
in the codebase, so this is a small new one with deliberate limits:
- Challenges live in `wellbeing_challenges` and, like microsteps, **only `approved` rows are listed or joinable**. Seed the draft
  starter set with `python scripts/seed_challenges.py`; approve with `--approve CODE --reviewer "Name"`. They are not clinically
  reviewed. Two kinds: `self_report` (the member confirms each day; the chatbot may only log it when the member says they did it)
  and `checkin` (a saved check-in counts automatically).
- A day counts once per calendar day (EAT) and a challenge completes at `target_days` logged inside its window. A window that
  passes without completion becomes `ended` - neutral wording, never "failed". Max 2 active at once.
- Points are **non-monetary, effort-only and idempotent** (`points_ledger.dedupe_key`): check-in 5 (once/day), microstep tried 5
  (max 3/day), challenge day 10, challenge complete 50, journey complete 40. Nothing is awarded for scores, outcomes, claims or
  being unwell.
- Streaks count any recorded activity day and are only broken after a whole missed day. Badges are **derived at read time** from
  recorded data, never stored or granted by the model.
- A daily follow-up (`challenge_checkin` job) posts a message in the chat; the notification is generic like the others.
- **No redemption, no leaderboards, no comparison, nothing shared with the insurer.** A reply guard appends a correction if the
  model promises prizes, discounts or premium reductions. If real rewards are wanted later, that is a business and compliance
  decision (rewards linked to cover or premiums can raise regulatory questions) - do not add it without that review.

**Retention of crisis transcripts** (`services/retention.py`; full draft policy and the decisions it needs in
`docs/wellness-data-retention-policy.md`). A flagged conversation's messages become eligible for deletion
`CRISIS_TRANSCRIPT_RETENTION_DAYS` (placeholder: 365) after its last flag was acknowledged; never while a flag is
unacknowledged, a legal hold is set, or a related support request is open. **Purging is off by default**
(`WELLNESS_RETENTION_ENFORCE=false`): a daily per-tenant job only writes a `wellness.retention.dry_run` audit entry saying what
it would remove. Tenant admins can place/release a legal hold (reason required, audited) on the staff case page. Members can
delete their chat history; flagged chats are kept for the retention period, hidden from the member, then removed.
Not covered: database backups, and ordinary (non-flagged) chats, which have no automatic expiry.

**Unreviewed crisis flags.** Every minute the engagement loop scans for crisis flags nobody has acknowledged (so flags that
predate this feature are covered too) and queues an alert for `CRISIS_UNREVIEWED_ALERT_MINUTES` after the flag was raised
(placeholder: 30). It goes to the designated responders **and** all tenant admins, repeats hourly, and stops at
`CRISIS_UNREVIEWED_MAX_ALERTS` (placeholder: 4) or as soon as someone acknowledges. The text is generic (no name, no reason).
Acknowledging a case acknowledges every open flag on it.

**Content catalogue and approval workflow** (`app/data/wellbeing_catalogue.py`, `services/content_review.py`,
reviewer screen at `/provider/content-review`). The supplied catalogue - 25 microsteps (MS001-MS025) in six categories and
8 challenges (CH001-CH008) with day-by-day plans - is seeded as **draft** by
`python scripts/seed_wellbeing_catalogue.py` (add `--retire-legacy` to retire the earlier placeholder items).

Publication rule, enforced in code: an item is published only when **every** review area in its `required_reviews` has
recorded an `approve` decision **for the item's current version**. Areas follow the catalogue's Part D - each item needs
language + safety + final sign-off, plus its domain reviewer (psychology, medical, nutrition or exercise). Decisions are
the catalogue's Part E (approve / approve with amendments / reject / return); anything other than `approve` holds the item
back, and a comment is required. Decisions are append-only, so the trail of how an item was approved is kept.

A reviewer can only sign off areas a tenant admin has assigned to them (`users.content_review_areas`, set on the same
screen). Editing the catalogue text and re-seeding bumps the item's `version`, which voids earlier approvals and sends it
back for review, so published wording cannot drift from what was approved. Approval also sets a periodic
`next_review_date` (default 12 months), and overdue items are flagged - they are **not** auto-unpublished.
Approving from the command line is deliberately blocked; `seed_microsteps.py`/`seed_challenges.py` remain only as the
legacy placeholder seeds.

**Not built yet:** push/SMS channels, KPI dashboards. The loop runs inside the API process, like the
appointment-reminder loop; it is multi-worker-safe, but a dedicated worker would be the next step if the API is scaled.

## Fitness plans: reminders and the Live Form Coach agent

Two separate pieces, joined by one link. Neither replaces the existing fitness flow — the plan builders, the
manual Live Form Coach setup and its plan-following session queue all work exactly as before.

**Workout reminders in the chat** (`workout_reminder`, `services/engagement.py`). Scheduled the moment a member
saves a Home or Gym plan (`POST /health-ai/fitness-plan`), and rescheduled by its own handler, so the chain
continues without a cron entry. Behaviour:

- **Cadence comes from the plan**, via `_reminder_gap_days()`: `round(7 / days_per_week)`, floored at 2 so nobody
  is nudged daily. A 4-day plan is nudged about every other day; a 1-day plan weekly. Fires at 17:00 EAT.
- **Silent if they're already training.** If a camera-tracked `workout` entry exists inside the gap window the
  message is skipped and the next one queued — telling an active member to train is noise.
- **Self-terminating.** No plan, no reschedule (same pattern as the challenge jobs), so deleting a plan needs no
  explicit cancellation anywhere.
- Posts to the **activity** thread, never `general`, and carries an action button to `/portal/my-health?tab=form`.
- Scheduling is deduped on *any pending reminder for that member*, not on a date. Deduping on a date looked
  tidier but meant a job firing early or late could not queue its successor, silently ending the chain.

**Message action buttons** (`WellnessMessage.actions`, nullable JSON). `[{"label", "href"}]`, rendered under the
bubble by `WellnessPanel.jsx`. Always server-generated and always in-app paths — the model cannot put a button in
a message, only `post_assistant_message(..., actions=...)` can.

**Nothing is self-counted any more** (`afyaco/src/lib/formEngine.js`). Each of the ~23 named exercises is a
hand-written rep detector with its own angle thresholds and form checks, which is why `trackerForExercise()`
refuses variants it would judge wrongly — a single-leg hip thrust is not a hip thrust as far as those angles go.
Those exercises used to drop out of camera tracking entirely. Now `fallbackTracker()` routes them to one of two
generic trackers instead:

- `generic` — counts reps without knowing the exercise. It watches six body signals (knee / elbow / hip angle,
  torso lean, wrist height, hip height), spends ~1.5s learning which one actually swings for this member, then
  counts that signal's cycles on the same 170-at-rest / 90-at-peak scale every other tracker uses, so the rep
  and shallow-rep logic downstream is unchanged. A movement smaller than `GENERIC_MIN_RANGE` is treated as
  tracking noise and counts nothing.
- `generic_hold` — a plain timer, for anything whose name reads as a hold ("Side Plank", "Dead Hang 30s").

**Both set `formChecked: false`, and that flag is load-bearing.** The UI shows "Rep-counted" / "Timed" rather
than "Form-checked", the live panel says "Counting your reps" instead of "Good form" (a generic tracker runs no
checks, so its status is *always* `good` — printing that as a verdict would claim a judgement nobody made), and
`workout_session` appends an explicit "NO form analysis was run" note to the debrief prompt so the model doesn't
fill the silence with plausible technique notes. Generic sessions are still saved to history, under the plan's
own wording via `WorkoutSessionIn.label` — which is ignored for the named exercises, so a squat can't be
relabelled as something else.

`afyaco/scripts/check-form-engine.mjs` drives both trackers with synthetic poses (`node scripts/check-form-engine.mjs`).
There is no JS test runner in this project; a rep counter that silently miscounts is worse than honest
self-counting, so it is checked this way rather than not at all.

**The posture gate is per-orientation, not per-exercise — a real bug this caught.** A plan step named "Single-Leg
Hip Thrust" fell back to `generic`, which counts *any* repeating movement; doing squats during that step counted
them as hip-thrust reps. `expectedPosture()`/`observedPosture()` (added for exactly this) only catch a standing-vs-
floor mismatch, which is the common case, but two floor exercises still read as identical to each other — the
real fix for a specific confusion is always a dedicated tracker, not a better gate.

**Four more named trackers, added directly in response to that bug**, all going through the same synthetic-pose
check as the rest: `single_leg_glute_bridge` (identical hip-angle math to `glute_bridge` — one leg working instead
of two doesn't change the angle, so the "single-leg variants are refused" rule in `trackerForExercise()` was overly
cautious for this one), `mountain_climber` (min of the two knee angles, same "whichever side is moving" pattern as
`lunge`), `bird_dog` (max of four candidate limb angles — whichever arm or leg is currently extending — since only
one of the four moves at a time), `superman` (same shoulder-hip-knee angle as a bridge, but a much narrower
threshold band: the real range of motion is a few degrees, not a few inches). None of these were checked against a
real camera before shipping — same as every tracker already in this file — so field reports on miscounting are
the next-best signal, same as this whole feature's genesis.

**The Live Form Coach agent** (`POST /health-ai/coach-chat`). Its own agent, separate from the wellness chatbot,
scoped to one question: what are we training right now. It greets the member on the page, offers the days of the
plans they already built, and returns an action the page executes.

- **The opening turn is written in code, not generated** — the page has to greet correctly even when the gateway
  is down, and it is the one message every member sees.
- **Plans are read from the database, never taken from the request.** The model is told which plans exist and may
  only name those.
- **`_validate_action()` is the real guarantee.** Whatever the model proposes is re-checked against the member's
  own plans before it reaches the client: a plan id they don't own, a `day_index` out of range, or an exercise
  outside `EXERCISE_LABELS` is dropped. The model chooses from the member's plans or nothing at all — see
  `tests/test_workout_coach.py`, which asserts exactly this and does not assert conversational quality.
- Actions are `{"type": "start_plan", "plan_id", "day_index"}` or `{"type": "free_session", "exercise"}`. The
  frontend passes them to `FormCoach`'s existing `start()` via an override argument, so the session that runs is
  the same plan-following queue the manual picker has always produced.
- The prompt tells it to refuse to start a session if the member mentions pain, dizziness or chest discomfort.

## Behaviour-change features

**Microstep reflection happens in conversation, not in a form.** Tapping "Try this activity" on the page records the
try (and its points) and, in the same request, posts the question into the member's **activity thread** and returns
that thread's `conversation_id` so the page opens the chat straight onto it. (This was a `microstep_reflection_prompt`
background job firing ~60s later; the wait meant the member had usually moved on by the time it arrived.) The member
replies in their own words and the model calls `record_intervention_feedback` with the
closest of 4 ratings (`helped | neutral | not_helpful | unsure`). A natural reply carries no ID, so that tool's
`intervention_id` is optional: omitted, it resolves via `latest_awaiting_reflection()` to the member's most recent
tried-but-unrated step from the last 2 days. Reflection is never required and never gates points already earned.
`POST /wellness/microsteps/interventions/{id}/reflect` still exists for a direct, non-conversational write. Ranking in
`find_microsteps` uses a rolling `MICROSTEP_COOLDOWN_DAYS` (3) instead of permanently suppressing anything tried; a step
rated `helped` is, once its cooldown passes, ranked *above* unfamiliar ones, so a member can be offered something they
liked again rather than only ever seeing something new.

**Personal action plans** (`MicrostepIntention`). A member's own stated intent for a microstep - frequency and an optional
preferred time, both free text in their own words. `set_intention` / `list_intentions` / `delete_intention`; one per
(member, microstep), a new one replaces the old. **Nothing reads this to automate or auto-mark anything complete** - it
is purely a note to the member themselves, shown back to them under "Your plans".

**Challenge pause/resume** (`services/challenges.py`: `pause`, `resume`). Pausing stops the daily nudge without losing
progress or deadline fairness: no job is cancelled - the nudge handler already checks `status == "active"` on every run
(the same mechanism `leave()` relies on) and simply stops rescheduling itself once that's false. Resuming shifts
`start_date` forward by the paused duration, so the window and "day X of Y" pick up where the member left off rather
than the pause counting against them. Paused challenges still count toward `MAX_ACTIVE` and are still excluded from
`list_available()` (via `_attempted()`, which already covers every status), but are listed back to the member via a new
`_mine()` helper (active + paused) alongside `_active()` (active only - used for nudges and automatic check-in logging).

**Weekly reflection** (`WeeklyReflection`, one row per member per ISO week, East Africa Time). Three optional
questions (what went well / was difficult / to focus on next) plus a `skip` option that still counts the week as done.
Asked conversationally: `schedule_weekly_reflection_prompts()` runs each loop tick and, for any member whose week is
due, queues one `weekly_reflection_prompt` job that posts all three questions as a single chat message. The member
answers over as many turns as they like and the model calls the `submit_weekly_reflection` tool, which MERGES - a later
call carrying only `focus_next` never blanks a `went_well` given a moment earlier. The My Wellbeing page shows only a
one-line pointer to the chat when a reflection is due; there is no form. The latest `focus_next` (only that
field - not `went_well`/`found_difficult`, which stay private to the member) is added to `context_summary()` so the
chatbot can honestly reference it; nothing algorithmic reads it yet.

**Principles enforced in code, not just prompt text, throughout this section:** nothing is ever permanently suppressed
(cooldowns, not bans); reflection and planning are always optional and never gate points already earned; a missed day or
a pause is never framed as failure (see the coaching prompt's "never shame them... about a missed day" rule and the
pause copy above); engagement metrics (points, streaks, tried steps) are never treated as or reported as a clinical
outcome anywhere in this codebase.
