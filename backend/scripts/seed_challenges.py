"""Seeds the wellbeing challenges catalogue as DRAFT (unapproved) entries.

Members only see challenges whose approval_status is 'approved', so nothing is
offered until a qualified reviewer approves it:

    python scripts/seed_challenges.py                       # insert drafts
    python scripts/seed_challenges.py --list
    python scripts/seed_challenges.py --approve walk_7day --reviewer "Dr. Name"
    python scripts/seed_challenges.py --retire walk_7day

Generic, low-risk starter set. NOT clinically reviewed. English only.
tracking: self_report = the member confirms each day; checkin = a saved
check-in counts for the day.
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.db import SessionLocal  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.wellbeing import WellbeingChallenge  # noqa: E402

# code, title, description, area, tracking, duration_days, target_days, safety_notes
CHALLENGES = [
    ("walk_7day", "7-day walking challenge", "Take a 10-minute walk on at least 5 of the next 7 days, at a comfortable pace.",
     "physical_activity", "self_report", 7, 5,
     ["Go at a comfortable pace. If you feel unwell, or have a health condition that affects activity, check with your clinician first."]),
    ("sleep_5day", "5-day sleep routine", "Do a quick daily check-in for 4 of the next 5 days to notice how you're sleeping.",
     "sleep", "checkin", 5, 4, []),
    ("water_7day", "7-day hydration challenge", "Drink a glass of water with your meals on at least 5 of the next 7 days.",
     "nutrition", "self_report", 7, 5, []),
    ("reflect_week", "Weekly reflection", "Do a quick check-in on at least 3 days this week.",
     "mental_wellbeing", "checkin", 7, 3, []),
    ("stress_reset_5day", "5-day stress reset", "Take a 3-minute breathing break on at least 4 of the next 5 days.",
     "stress", "self_report", 5, 4, ["Return to normal breathing if you feel dizzy or uncomfortable."]),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--approve", metavar="CODE")
    ap.add_argument("--retire", metavar="CODE")
    ap.add_argument("--reviewer", metavar="NAME")
    args = ap.parse_args()
    if args.approve:
        ap.error(
            "Approving from the command line would bypass the review workflow. Approve content on the "
            "reviewer screen (/provider/content-review) so every required review area is recorded."
        )
    if args.approve and not args.reviewer:
        ap.error('--approve requires --reviewer "Name of the person who reviewed it"')

    db = SessionLocal()
    try:
        for tenant in db.query(Tenant).all():
            print(f"Tenant: {tenant.slug}")
            if args.approve or args.retire:
                code = args.approve or args.retire
                row = db.query(WellbeingChallenge).filter_by(tenant_id=tenant.id, code=code).first()
                if row is None:
                    print(f"  no challenge '{code}'")
                    continue
                if args.approve:
                    row.approval_status, row.reviewed_by, row.reviewed_at = "approved", args.reviewer, datetime.now(timezone.utc)
                else:
                    row.approval_status = "retired"
                db.commit()
                print(f"  {code}: {row.approval_status}")
                continue
            if args.list:
                for r in db.query(WellbeingChallenge).filter_by(tenant_id=tenant.id).order_by(WellbeingChallenge.code):
                    print(f"  [{r.approval_status:8}] {r.code}  reviewer={r.reviewed_by or '-'}")
                continue
            for code, title, desc, area, tracking, duration, target, safety in CHALLENGES:
                if db.query(WellbeingChallenge).filter_by(tenant_id=tenant.id, code=code).first():
                    continue  # never overwrite - a reviewer may have edited an approved row
                db.add(WellbeingChallenge(
                    tenant_id=tenant.id, code=code, title=title, description=desc, area=area, tracking=tracking,
                    duration_days=duration, target_days=target, safety_notes=safety, approval_status="draft",
                ))
                print(f"  + {code} (draft)")
            db.commit()
        print("Done.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
