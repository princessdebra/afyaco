"""Seeds the wellbeing microsteps catalogue as DRAFT (unapproved) entries.

The assistant only ever offers microsteps whose approval_status is
'approved'. Everything seeded here starts as 'draft', so NOTHING is offered
to members until a qualified reviewer approves it:

    python scripts/seed_microsteps.py                      # insert/refresh drafts
    python scripts/seed_microsteps.py --list               # show status of each
    python scripts/seed_microsteps.py --approve sleep_screens_off --reviewer "Dr. Name"
    python scripts/seed_microsteps.py --retire sleep_screens_off

These are generic, low-risk habit prompts written as a starting set for
clinical review - they have NOT been reviewed. English only; Kiswahili
versions should be written and reviewed by a native-speaking clinician
(add them as separate rows with language='sw').
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.db import SessionLocal  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.wellbeing import WellbeingIntervention  # noqa: E402

# (code, category, title, description, minutes, follow_up, safety_notes)
STEPS = [
    ("sleep_screens_off", "sleep", "Put screens away before bed",
     "About 20 minutes before you plan to sleep, put your phone away and let your eyes and mind slow down.",
     20, "How did you sleep after trying it?", []),
    ("sleep_wind_down", "sleep", "A gentle wind-down",
     "Dim the lights and do something quiet for ten minutes before bed, like light stretching or reading.",
     10, "Did it help you settle?", []),
    ("stress_breathing", "stress", "Take a breathing break",
     "Take three minutes to slow down. Sit comfortably, relax your shoulders and breathe gently. You don't need to force it.",
     3, "How are you feeling now?", ["Return to normal breathing if you feel dizzy or uncomfortable."]),
    ("stress_reset", "stress", "Step away for a short reset",
     "Step away from what you're doing for five minutes. Get some water or fresh air, then come back.",
     5, "Did the break help?", []),
    ("activity_walk", "physical_activity", "Take a 10-minute walk",
     "Go for a 10-minute walk at a comfortable pace today, indoors or outside.",
     10, "How did the walk go?",
     ["Go at a comfortable pace. If you feel unwell, or have a health condition that affects activity, check with your clinician first."]),
    ("activity_stretch", "physical_activity", "Stretch for five minutes",
     "Take five minutes to stretch gently - shoulders, neck, back and legs.",
     5, "How does your body feel?", ["Stop if anything hurts."]),
    ("nutrition_veg", "nutrition", "Add one extra serving of vegetables",
     "Add one extra serving of vegetables to a meal today, such as sukuma wiki, cabbage or carrots.",
     5, "Were you able to add it?", []),
    ("nutrition_water", "nutrition", "Drink a glass of water",
     "Have a glass of water now, and another with your next meal.",
     2, "Did you manage it?", []),
    ("mental_good_thing", "mental_wellbeing", "Note one good thing",
     "Take a few minutes to write down one thing that went okay today, however small.",
     3, "How did that feel?", []),
    ("mental_connect", "mental_wellbeing", "Connect with someone you trust",
     "Send a message or call someone you trust today, even for a few minutes.",
     5, "How did it go?", []),
    ("condition_questions", "condition_management", "Write down questions for your clinician",
     "Jot down any questions or changes you've noticed so you can raise them at your next appointment.",
     5, "Did you write anything down?", []),
    ("general_screen_break", "general_wellbeing", "Take a screen break",
     "Look away from your screen for a few minutes. Stand up, look into the distance and relax your eyes.",
     3, "Did the break help?", []),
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
        ap.error("--approve requires --reviewer \"Name of the person who reviewed it\"")

    db = SessionLocal()
    try:
        tenants = db.query(Tenant).all()
        if not tenants:
            print("No tenants found - run scripts/seed.py first.")
            return
        for tenant in tenants:
            print(f"Tenant: {tenant.slug}")
            if args.approve or args.retire:
                code = args.approve or args.retire
                row = db.query(WellbeingIntervention).filter_by(tenant_id=tenant.id, code=code).first()
                if row is None:
                    print(f"  no microstep '{code}'")
                    continue
                if args.approve:
                    row.approval_status, row.reviewed_by = "approved", args.reviewer
                    row.reviewed_at = datetime.now(timezone.utc)
                else:
                    row.approval_status = "retired"
                db.commit()
                print(f"  {code}: {row.approval_status}")
                continue
            if args.list:
                for r in db.query(WellbeingIntervention).filter_by(tenant_id=tenant.id).order_by(WellbeingIntervention.category, WellbeingIntervention.code):
                    print(f"  [{r.approval_status:8}] {r.code}  ({r.language})  reviewer={r.reviewed_by or '-'}")
                continue
            for code, category, title, desc, minutes, follow_up, safety in STEPS:
                existing = db.query(WellbeingIntervention).filter_by(tenant_id=tenant.id, code=code, language="en").first()
                if existing:
                    continue  # never overwrite - an approved row may have been edited by a reviewer
                db.add(WellbeingIntervention(
                    tenant_id=tenant.id, code=code, category=category, title=title, description=desc,
                    duration_minutes=minutes, difficulty="easy", language="en",
                    follow_up_question=follow_up, safety_notes=safety, approval_status="draft",
                ))
                print(f"  + {code} (draft)")
            db.commit()
        print("Done.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
