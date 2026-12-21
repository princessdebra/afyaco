"""Loads the wellbeing content catalogue (app/data/wellbeing_catalogue.py) as DRAFT content.

Nothing becomes visible to members here. Every item is seeded unapproved and is
published only when each of its required review areas has approved it on the
reviewer screen (/provider/content-review).

    python scripts/seed_wellbeing_catalogue.py                  # insert or update drafts
    python scripts/seed_wellbeing_catalogue.py --retire-legacy  # retire older seeded items
    python scripts/seed_wellbeing_catalogue.py --adopt-legacy   # put older items through the same review
    python scripts/seed_wellbeing_catalogue.py --list

Re-running after editing the catalogue text updates the row, bumps its version
and sends it back to draft, so published wording can never drift from what was
approved.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.db import SessionLocal  # noqa: E402
from app.data import wellbeing_catalogue as cat  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.wellbeing import WellbeingChallenge, WellbeingIntervention  # noqa: E402


def _apply(row, fields: dict) -> bool:
    """Writes fields onto row. Returns True if anything actually changed."""
    changed = False
    for key, value in fields.items():
        if getattr(row, key) != value:
            setattr(row, key, value)
            changed = True
    return changed


def _bump(row, created: bool, changed: bool, label: str) -> str:
    if created:
        return f"  + {label} (draft)"
    if not changed:
        return ""
    # Content changed: earlier approvals were for the old wording, so they no
    # longer count (content_review only counts reviews of the current version).
    row.version = (row.version or 1) + 1
    if row.approval_status != "retired":
        row.approval_status = "draft"
    row.reviewed_by = None
    row.reviewed_at = None
    return f"  ~ {label} (updated -> version {row.version}, back to draft)"


def seed_tenant(db, tenant, retire_legacy: bool, adopt_legacy: bool) -> None:
    print(f"Tenant: {tenant.slug}")
    seen_steps, seen_challenges = set(), set()

    for code, area, title, description, minutes, duration_label in cat.MICROSTEPS:
        seen_steps.add(code)
        row = db.query(WellbeingIntervention).filter_by(tenant_id=tenant.id, code=code).first()
        created = row is None
        if created:
            row = WellbeingIntervention(tenant_id=tenant.id, code=code, language="en", approval_status="draft", version=1)
            db.add(row)
        changed = _apply(row, {
            "category": area, "title": title, "description": description,
            "duration_minutes": minutes, "duration_label": duration_label, "difficulty": "easy",
            "follow_up_question": cat.FOLLOW_UPS.get(area),
            "safety_notes": cat.SAFETY.get(area, []),
            "required_reviews": cat.required_reviews(area),
        })
        line = _bump(row, created, changed, f"{code} {title}")
        if line:
            print(line)

    for spec in cat.CHALLENGES:
        seen_challenges.add(spec["code"])
        row = db.query(WellbeingChallenge).filter_by(tenant_id=tenant.id, code=spec["code"]).first()
        created = row is None
        if created:
            row = WellbeingChallenge(tenant_id=tenant.id, code=spec["code"], approval_status="draft", version=1)
            db.add(row)
        plan = [
            {"day": i + 1, "activity": activity, "microstep": step}
            for i, (activity, step) in enumerate(spec["plan"])
        ]
        changed = _apply(row, {
            "title": spec["title"], "description": spec["objective"], "intro": spec["intro"],
            "area": spec["area"], "tracking": "self_report", "daily_plan": plan,
            "duration_days": spec["duration_days"], "target_days": spec["target_days"],
            "difficulty": spec["difficulty"], "badge": spec["badge"],
            "review_note": spec["review_note"] or None,
            "safety_notes": cat.SAFETY.get(spec["area"], []),
            "required_reviews": cat.required_reviews(spec["area"]),
        })
        line = _bump(row, created, changed, f"{spec['code']} {spec['title']}")
        if line:
            print(line)

    if adopt_legacy:
        # Items seeded before the review workflow existed have no required_reviews,
        # so they could never be approved and would sit in the queue for ever. Give
        # them the reviewers their category calls for and put them back in as
        # drafts, so everything goes through one process.
        for model, seen, kind, area_attr in (
            (WellbeingIntervention, seen_steps, "microstep", "category"),
            (WellbeingChallenge, seen_challenges, "challenge", "area"),
        ):
            for row in db.query(model).filter(model.tenant_id == tenant.id):
                if row.code in seen:
                    continue
                needed = cat.required_reviews(getattr(row, area_attr))
                changed = False
                if row.required_reviews != needed:
                    row.required_reviews = needed
                    changed = True
                if row.approval_status == "retired":
                    row.approval_status = "draft"
                    changed = True
                if not row.version:
                    row.version = 1
                if changed:
                    print(f"  > {kind} {row.code} now in review ({', '.join(needed)})")

    if retire_legacy:
        for model, seen, kind in ((WellbeingIntervention, seen_steps, "microstep"), (WellbeingChallenge, seen_challenges, "challenge")):
            for row in db.query(model).filter(model.tenant_id == tenant.id):
                if row.code not in seen and row.approval_status != "retired":
                    row.approval_status = "retired"
                    print(f"  - retired legacy {kind} {row.code}")
    db.commit()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--retire-legacy", action="store_true",
                    help="retire previously seeded items that are not in the wellbeing content catalogue")
    ap.add_argument("--adopt-legacy", action="store_true",
                    help="un-retire older items and send them through the same review process")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        tenants = db.query(Tenant).all()
        if not tenants:
            print("No tenants found - run scripts/seed.py first.")
            return
        for tenant in tenants:
            if args.list:
                print(f"Tenant: {tenant.slug}")
                for model, kind in ((WellbeingIntervention, "microstep"), (WellbeingChallenge, "challenge")):
                    for r in db.query(model).filter_by(tenant_id=tenant.id).order_by(model.code):
                        print(f"  [{r.approval_status:8}] v{r.version} {kind:9} {r.code:22} {r.title}")
                continue
            seed_tenant(db, tenant, args.retire_legacy, args.adopt_legacy)
        print("Done. Nothing is visible to members until it is approved on the reviewer screen.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
