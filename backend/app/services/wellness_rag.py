import math
import uuid

from sqlalchemy.orm import Session

from app.models.wellness import WellnessDoc
from app.services import xeai_gateway


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


async def search(db: Session, *, tenant_id: uuid.UUID, query: str, top_k: int = 4) -> list[WellnessDoc]:
    """Cosine-similarity search over WellnessDoc in plain Python — no vector
    store exists in this stack, and the corpus is small enough (realistically
    a few hundred rows) that this doesn't need one. See
    docs/wellness-chatbot.md before reaching for pgvector or similar.
    """
    docs = (
        db.query(WellnessDoc)
        .filter(WellnessDoc.tenant_id == tenant_id, WellnessDoc.embedding.isnot(None))
        .all()
    )
    if not docs:
        return []
    try:
        query_vec = await xeai_gateway.embed(query)
    except xeai_gateway.XeAIGatewayError:
        return []
    scored = [(doc, _cosine(query_vec, doc.embedding)) for doc in docs]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [doc for doc, _score in scored[:top_k]]


async def embed_doc(doc: WellnessDoc) -> None:
    """Call once when a WellnessDoc is created/updated (seed script or admin
    edit) — not on every search."""
    doc.embedding = await xeai_gateway.embed(f"{doc.title}\n\n{doc.content}")
