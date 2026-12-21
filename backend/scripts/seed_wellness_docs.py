"""Seeds the wellness chatbot's platform-help FAQ corpus (WellnessDoc,
category=platform_help) for every tenant. Content here describes Afyaco's
own real, built features — not general health information, which the
chatbot deliberately does NOT get a pre-ingested corpus for (see
docs/wellness-chatbot.md). Idempotent — safe to re-run; skips docs that
already exist for a tenant (matched by title).

Embeddings require XEAI_GATEWAY_API_KEY to be set — if it isn't, docs are
still inserted (so content is ready) but left unembedded, and therefore
won't be matched by wellness_rag.search() until re-run with a key set.

Run with: python scripts/seed_wellness_docs.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.db import SessionLocal
from app.models.tenant import Tenant
from app.models.wellness import WellnessDoc, WellnessDocCategory
from app.services import wellness_rag
from app.services.xeai_gateway import XeAIGatewayError

FAQS = [
    (
        "How do I book a consultation?",
        "Go to Find Care, search or browse doctors, pick one, and choose a date/time and whether you want "
        "a video or chat consultation. The appointment is confirmed once the clinician accepts it.",
    ),
    (
        "How do I join a video or chat consultation?",
        "Open Consultations — your confirmed appointments show a Join Call or Chat button that becomes "
        "active around your scheduled time.",
    ),
    (
        "How do I see my prescriptions?",
        "Open Prescriptions — it lists every prescription a clinician has written for you, with dosage and "
        "fulfilment status (e.g. with pharmacy, delivered).",
    ),
    (
        "How do I request a prescription refill?",
        "On the Prescriptions page, eligible prescriptions show a Refill button — this requests a new "
        "fulfilment of the same prescription without a new consultation.",
    ),
    (
        "How do I upload an outside prescription a doctor gave me elsewhere?",
        "On the Prescriptions page there's an option to upload an external prescription — a photo or PDF "
        "is the main thing needed; typing the drug name and dosage is optional, not required.",
    ),
    (
        "How do I see my lab test results?",
        "Open Lab Tests — it lists every lab order placed for you along with its status and results once "
        "they're ready.",
    ),
    (
        "How do I submit or check an insurance claim?",
        "Open Claims — you can see every claim's status there. Claims are usually submitted by the "
        "provider after a visit, not typed in by the member.",
    ),
    (
        "How do I check my benefits or cover balance?",
        "Your benefit balances are shown on your member/benefits pages and are always fetched live from "
        "your insurer, never from an old cached number, since that balance changes as claims are processed.",
    ),
    (
        "How do I see or manage my dependants?",
        "Open Dependants — it lists everyone covered under your policy (spouse, children, etc.) along with "
        "their cover status.",
    ),
    (
        "How do I ask my pharmacy or lab about my order's progress?",
        "Open the order from Prescriptions or Lab Tests — there's a message thread on it where you can ask "
        "the pharmacy or lab directly about progress or delivery.",
    ),
    (
        "How do I verify my identity for a hospital visit?",
        "Open Identity Verification — it walks you through the biometric/liveness check used to confirm "
        "it's really you at a facility visit.",
    ),
    (
        "Where do I see notifications like appointment confirmations?",
        "The bell icon in the top bar shows real-time notifications — appointment confirmations, new "
        "messages, and anything else that needs your attention.",
    ),
]


async def main() -> None:
    db = SessionLocal()
    try:
        tenants = db.query(Tenant).all()
        if not tenants:
            print("No tenants found — run scripts/seed.py first.")
            return

        gateway_warned = False
        for tenant in tenants:
            print(f"Tenant: {tenant.slug}")
            for title, content in FAQS:
                existing = (
                    db.query(WellnessDoc)
                    .filter(WellnessDoc.tenant_id == tenant.id, WellnessDoc.title == title)
                    .first()
                )
                if existing and existing.embedding is not None:
                    continue
                doc = existing or WellnessDoc(
                    tenant_id=tenant.id, title=title, content=content,
                    category=WellnessDocCategory.PLATFORM_HELP,
                )
                if existing is None:
                    db.add(doc)
                    db.flush()
                try:
                    await wellness_rag.embed_doc(doc)
                except XeAIGatewayError as exc:
                    if not gateway_warned:
                        print(f"  (embedding skipped — {exc}; doc content saved, will need re-embedding later)")
                        gateway_warned = True
                print(f"  + {title}" if existing is None else f"  ~ {title} (embedded)")
            db.commit()
        print("Done.")
    finally:
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
