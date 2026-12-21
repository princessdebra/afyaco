import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.data import wellbeing_catalogue as cat
from app.models.content_review import REVIEW_AREAS, ContentReview
from app.models.user import User, UserRole
from app.models.wellbeing import WellbeingChallenge, WellbeingIntervention
from app.services import challenges, content_review
from app.services import wellbeing as wb
from app.services.wellbeing import WellbeingError

pytestmark = pytest.mark.asyncio


def _reviewer(db, tenant, areas, role=UserRole.CLINICIAN, name="Dr Reviewer"):
    u = User(tenant_id=tenant.id, email=f"r-{uuid.uuid4().hex[:8]}@t.test", password_hash="x", role=role,
             full_name=name, content_review_areas=list(areas))
    db.add(u)
    db.commit()
    return u


def _step(db, tenant, area="mental_wellbeing", code=None):
    row = WellbeingIntervention(
        tenant_id=tenant.id, code=code or f"MS-{uuid.uuid4().hex[:6]}", category=area, title="Take a breathing break",
        description="Take three minutes to breathe comfortably.", language="en", approval_status="draft",
        version=1, required_reviews=cat.required_reviews(area), duration_minutes=3, duration_label="3 minutes",
    )
    db.add(row)
    db.commit()
    return row


def _challenge(db, tenant, area="sleep"):
    row = WellbeingChallenge(
        tenant_id=tenant.id, code=f"CH-{uuid.uuid4().hex[:6]}", title="Better sleep", description="Encourage sleep.",
        intro="Small changes help.", area=area, tracking="self_report", duration_days=7, target_days=4,
        approval_status="draft", version=1, required_reviews=cat.required_reviews(area),
        daily_plan=[{"day": d, "activity": f"Activity {d}", "microstep": None} for d in range(1, 8)],
    )
    db.add(row)
    db.commit()
    return row


def _approve_all(db, tenant, item, item_type, skip=None):
    """Records an approve decision in every required area except `skip`."""
    for area in item.required_reviews:
        if area == skip:
            continue
        user = _reviewer(db, tenant, [area])
        content_review.record_decision(
            db, tenant_id=tenant.id, user=user, item_type=item_type, item_id=item.id, area=area, decision="approve")
    db.commit()


# ---- the catalogue itself ----------------------------------------------------

def test_catalogue_has_the_documented_counts_and_codes():
    assert len(cat.MICROSTEPS) == 25
    assert [m[0] for m in cat.MICROSTEPS] == [f"MS{n:03d}" for n in range(1, 26)]
    assert len(cat.CHALLENGES) == 8
    assert [c["code"] for c in cat.CHALLENGES] == [f"CH{n:03d}" for n in range(1, 9)]


def test_every_catalogue_item_requires_language_safety_and_final_signoff():
    for _code, area, *_rest in cat.MICROSTEPS:
        required = cat.required_reviews(area)
        assert {"language", "safety", "final"} <= set(required)
    for spec in cat.CHALLENGES:
        assert {"language", "safety", "final"} <= set(cat.required_reviews(spec["area"]))


def test_domain_reviewer_matches_the_category():
    assert "psychology" in cat.required_reviews("mental_wellbeing")
    assert "nutrition" in cat.required_reviews("nutrition")
    assert "exercise" in cat.required_reviews("physical_activity")
    assert "medical" in cat.required_reviews("sleep")


def test_every_challenge_day_plan_matches_its_duration():
    for spec in cat.CHALLENGES:
        assert len(spec["plan"]) == spec["duration_days"]
        assert spec["target_days"] <= spec["duration_days"]


def test_referenced_microsteps_all_exist():
    codes = {m[0] for m in cat.MICROSTEPS}
    for spec in cat.CHALLENGES:
        for _activity, step in spec["plan"]:
            assert step is None or step in codes


# ---- the publication rule -----------------------------------------------------

async def test_item_publishes_only_when_every_required_area_approves(db, tenant):
    item = _step(db, tenant)
    assert item.approval_status == "draft"
    _approve_all(db, tenant, item, "microstep", skip="final")
    db.expire_all()
    assert db.get(WellbeingIntervention, item.id).approval_status == "draft"  # one area outstanding

    final = _reviewer(db, tenant, ["final"])
    content_review.record_decision(db, tenant_id=tenant.id, user=final, item_type="microstep", item_id=item.id,
                                   area="final", decision="approve")
    db.commit()
    db.expire_all()
    row = db.get(WellbeingIntervention, item.id)
    assert row.approval_status == "approved" and row.reviewed_by == "Dr Reviewer"
    assert row.next_review_date is not None  # a periodic re-review date is always set


async def test_a_later_rejection_unpublishes_the_item(db, tenant):
    item = _step(db, tenant)
    _approve_all(db, tenant, item, "microstep")
    db.expire_all()
    assert db.get(WellbeingIntervention, item.id).approval_status == "approved"

    psych = _reviewer(db, tenant, ["psychology"])
    content_review.record_decision(db, tenant_id=tenant.id, user=psych, item_type="microstep", item_id=item.id,
                                   area="psychology", decision="reject", comments="Not suitable as worded")
    db.commit()
    db.expire_all()
    assert db.get(WellbeingIntervention, item.id).approval_status == "draft"


@pytest.mark.parametrize("decision", ["amend", "reject", "return"])
async def test_non_approve_decisions_do_not_publish(db, tenant, decision):
    item = _step(db, tenant)
    _approve_all(db, tenant, item, "microstep", skip="safety")
    user = _reviewer(db, tenant, ["safety"])
    content_review.record_decision(db, tenant_id=tenant.id, user=user, item_type="microstep", item_id=item.id,
                                   area="safety", decision=decision, comments="needs work")
    db.commit()
    db.expire_all()
    assert db.get(WellbeingIntervention, item.id).approval_status == "draft"


async def test_editing_content_bumps_the_version_and_voids_earlier_approvals(db, tenant):
    item = _step(db, tenant)
    _approve_all(db, tenant, item, "microstep")
    db.expire_all()
    item = db.get(WellbeingIntervention, item.id)
    assert item.approval_status == "approved"

    # what the seed script does when the catalogue text changes
    item.description = "Reworded by the content owner."
    item.version += 1
    item.approval_status = "draft"
    db.commit()

    state = content_review.status(db, tenant.id, "microstep", item)
    assert state["approved_by_review"] is False
    assert set(state["outstanding"]) == set(item.required_reviews)  # every area must look again
    assert content_review.recompute(db, tenant.id, "microstep", item) == "draft"


async def test_reviewer_cannot_sign_off_an_area_they_are_not_assigned(db, tenant):
    item = _step(db, tenant)
    user = _reviewer(db, tenant, ["nutrition"])  # wrong area for a mental-wellbeing step
    with pytest.raises(WellbeingError, match="not authorised"):
        content_review.record_decision(db, tenant_id=tenant.id, user=user, item_type="microstep", item_id=item.id,
                                       area="psychology", decision="approve")


async def test_area_must_apply_to_the_item(db, tenant):
    item = _step(db, tenant, area="sleep")  # requires medical, not nutrition
    user = _reviewer(db, tenant, ["nutrition"])
    with pytest.raises(WellbeingError, match="does not apply"):
        content_review.record_decision(db, tenant_id=tenant.id, user=user, item_type="microstep", item_id=item.id,
                                       area="nutrition", decision="approve")


async def test_a_comment_is_required_unless_approving(db, tenant):
    item = _step(db, tenant)
    user = _reviewer(db, tenant, ["safety"])
    with pytest.raises(WellbeingError, match="a comment is required"):
        content_review.record_decision(db, tenant_id=tenant.id, user=user, item_type="microstep", item_id=item.id,
                                       area="safety", decision="amend", comments="   ")


async def test_decisions_are_an_append_only_audit_trail(db, tenant):
    item = _step(db, tenant)
    user = _reviewer(db, tenant, ["safety"])
    for decision, comment in (("return", "please clarify"), ("approve", None)):
        content_review.record_decision(db, tenant_id=tenant.id, user=user, item_type="microstep", item_id=item.id,
                                       area="safety", decision=decision, comments=comment)
    db.commit()
    rows = db.query(ContentReview).filter(ContentReview.item_id == item.id, ContentReview.area == "safety").all()
    assert len(rows) == 2  # the earlier decision is kept
    latest = content_review.latest_reviews(db, tenant.id, "microstep", item.id, item.version)
    assert latest["safety"].decision == "approve"  # but only the latest counts


async def test_retired_items_are_not_resurrected_by_reviews(db, tenant):
    item = _step(db, tenant)
    item.approval_status = "retired"
    db.commit()
    _approve_all(db, tenant, item, "microstep")
    db.expire_all()
    assert db.get(WellbeingIntervention, item.id).approval_status == "retired"


async def test_unknown_area_or_decision_is_refused(db, tenant):
    item = _step(db, tenant)
    user = _reviewer(db, tenant, ["safety"])
    with pytest.raises(WellbeingError, match="Unknown review area"):
        content_review.record_decision(db, tenant_id=tenant.id, user=user, item_type="microstep", item_id=item.id,
                                       area="astrology", decision="approve")
    with pytest.raises(WellbeingError, match="Unknown decision"):
        content_review.record_decision(db, tenant_id=tenant.id, user=user, item_type="microstep", item_id=item.id,
                                       area="safety", decision="looks-fine")


# ---- what members and the chatbot actually see ----------------------------------

async def test_unapproved_catalogue_content_is_invisible_to_members(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    challenge = _challenge(db, tenant)
    db.commit()
    assert wb.find_microsteps(db, tenant.id, member.id) == []
    assert challenges.list_available(db, tenant.id, member.id) == []
    with pytest.raises(WellbeingError):
        challenges.join(db, tenant.id, member.id, challenge.code)

    _approve_all(db, tenant, step, "microstep")
    _approve_all(db, tenant, challenge, "challenge")
    db.expire_all()
    assert [s.id for s in wb.find_microsteps(db, tenant.id, member.id)] == [step.id]
    assert [c["code"] for c in challenges.list_available(db, tenant.id, member.id)] == [challenge.code]


async def test_joined_challenge_exposes_the_days_activity(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    challenge = _challenge(db, tenant)
    _approve_all(db, tenant, challenge, "challenge")
    db.expire_all()
    joined = challenges.join(db, tenant.id, member.id, challenge.code)
    db.commit()
    assert joined["today_activity"] == "Activity 1"
    assert len(joined["daily_plan"]) == 7


# ---- listing and reviewer administration --------------------------------------

async def test_listing_filters_and_summary_counts(db, tenant):
    pending = _step(db, tenant)
    published = _step(db, tenant, area="sleep")
    _approve_all(db, tenant, published, "microstep")
    db.expire_all()

    all_items = content_review.list_items(db, tenant.id)
    assert {i["id"] for i in all_items} >= {str(pending.id), str(published.id)}
    assert {i["id"] for i in content_review.list_items(db, tenant.id, state="approved")} == {str(published.id)}
    assert str(pending.id) in {i["id"] for i in content_review.list_items(db, tenant.id, state="pending")}
    assert content_review.list_items(db, tenant.id, item_type="challenge") == []

    summary = content_review.summary(db, tenant.id)
    assert summary["approved"] >= 1 and summary["pending"] >= 1
    assert summary["outstanding_by_area"]["final"] >= 1


async def test_tenant_admin_assigns_review_areas_and_members_are_refused(db, tenant, member):
    admin = _reviewer(db, tenant, [], role=UserRole.TENANT_ADMIN, name="Admin")
    staff = _reviewer(db, tenant, [])
    result = content_review.set_reviewer_areas(db, tenant.id, admin, staff.id, ["psychology", "language"])
    db.commit()
    assert result["areas"] == ["language", "psychology"]

    with pytest.raises(WellbeingError, match="Unknown review area"):
        content_review.set_reviewer_areas(db, tenant.id, admin, staff.id, ["astrology"])

    member_user = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x",
                       role=UserRole.MEMBER, full_name="M", member_id=member.id)
    db.add(member_user)
    db.commit()
    with pytest.raises(WellbeingError, match="Members cannot be"):
        content_review.set_reviewer_areas(db, tenant.id, admin, member_user.id, ["safety"])


async def test_another_tenants_item_is_not_reachable(db, tenant):
    from app.models.tenant import Tenant, TenantKind

    other = Tenant(slug=f"o-{uuid.uuid4().hex[:6]}", name="Other", kind=TenantKind.MIP, adapter_key="stub")
    db.add(other)
    db.commit()
    theirs = _step(db, other)
    user = _reviewer(db, tenant, ["psychology"])
    with pytest.raises(WellbeingError, match="not found"):
        content_review.record_decision(db, tenant_id=tenant.id, user=user, item_type="microstep", item_id=theirs.id,
                                       area="psychology", decision="approve")


async def test_overdue_periodic_review_is_flagged(db, tenant):
    item = _step(db, tenant)
    _approve_all(db, tenant, item, "microstep")
    db.expire_all()
    item = db.get(WellbeingIntervention, item.id)
    item.next_review_date = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    assert content_review.status(db, tenant.id, "microstep", item)["review_overdue"] is True
    assert content_review.summary(db, tenant.id)["review_overdue"] >= 1


def test_review_areas_cover_the_catalogues_approval_table():
    assert set(REVIEW_AREAS) == {"medical", "psychology", "nutrition", "exercise", "language", "safety", "final"}


async def test_an_item_with_no_required_reviews_can_never_be_published(db, tenant):
    """Rows seeded before the review workflow existed list no reviewers. They must
    stay unpublished rather than count as 'nothing left to approve'."""
    item = _step(db, tenant)
    item.required_reviews = None
    db.commit()
    state = content_review.status(db, tenant.id, "microstep", item)
    assert state["approved_by_review"] is False
    assert content_review.recompute(db, tenant.id, "microstep", item) == "draft"


async def test_adopting_a_legacy_item_gives_it_the_right_reviewers(db, tenant):
    """What --adopt-legacy does: un-retire an older item and give it the reviewers
    its category calls for, so it goes through the same approval as everything else."""
    item = _step(db, tenant, area="physical_activity")
    item.required_reviews = None
    item.approval_status = "retired"
    db.commit()

    item.required_reviews = cat.required_reviews(item.category)
    item.approval_status = "draft"
    db.commit()
    assert set(item.required_reviews) == {"exercise", "language", "safety", "final"}
    _approve_all(db, tenant, item, "microstep")
    db.expire_all()
    assert db.get(WellbeingIntervention, item.id).approval_status == "approved"
