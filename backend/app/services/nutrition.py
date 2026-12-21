import asyncio
import json
import logging
import re

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.nutrition import NutritionFood
from app.services import xeai_gateway

logger = logging.getLogger("afyaco")

FDC_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
SOURCE_USDA = "USDA FoodData Central"
SOURCE_AI = "AI estimate"
SOURCE_KFCT = "Kenya Food Composition Tables 2018"

PICK_PROMPT = """You match foods to entries in a nutrition database. For each food you get a numbered list of \
candidate database entries. Pick the candidate that is the same food in the same state as eaten (prefer \
cooked/prepared over raw when the food is a cooked dish). Candidates marked [Kenya] come from the Kenya Food \
Composition Tables — prefer them over other candidates when they are the same food, especially for Kenyan dishes. \
When several candidates are variants of the same dish and nothing says which one it is, pick the plainest, most \
common variant (e.g. the ordinary maize-flour version) instead of -1. \
If no candidate is genuinely the same food, pick -1 — \
a wrong match is worse than no match. Also give your own best per-100g estimate for every food, for the food \
as eaten (cooked weight, not dry ingredients).
Reply with ONLY a JSON object, no prose:
{"picks": [{"i": 0, "pick": -1, "kcal_100g": 0, "protein_100g": 0, "carbs_100g": 0, "fat_100g": 0}]}"""


def _key(term: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (term or "").lower()).split())[:160]


def _num(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


_FILLER = {"and", "with", "without", "of", "in", "the", "a", "or", "wa", "ya", "za", "raw", "cooked", "salt", "plain"}


def _tokens(text: str) -> set[str]:
    return {t for t in _key(text).split() if len(t) > 2 and t not in _FILLER}


def _kfct_candidates(rows: list[NutritionFood], name: str, term: str, limit: int = 8) -> list[dict]:
    """Kenya-table foods sharing words with the food, best overlap first. Words
    from the member-facing name ("ugali") count for more than words from the
    generic English description ("cornmeal porridge"), which match too widely."""
    named, described = _tokens(name), _tokens(term)
    scored = []
    for r in rows:
        have = _tokens(r.description)
        overlap = 3 * len(named & have) + len((described - named) & have)
        if overlap:
            scored.append((-overlap, len(have), r.description, r))
    scored.sort(key=lambda s: s[:3])
    return [
        {"description": r.description, "ref": r.source_ref, "kcal": r.kcal_100g, "protein": r.protein_100g,
         "fat": r.fat_100g, "carbs": r.carbs_100g, "source": SOURCE_KFCT}
        for *_, r in scored[:limit]
    ]


async def _fdc_search(client: httpx.AsyncClient, term: str) -> list[dict]:
    """Top generic (non-branded) matches with per-100g values. Returns [] on
    any failure — the caller falls back to an AI estimate, never an error."""
    try:
        resp = await client.get(FDC_SEARCH_URL, params={
            "api_key": settings.usda_fdc_api_key, "query": term,
            "dataType": "Foundation,SR Legacy,Survey (FNDDS)", "pageSize": 5,
        })
        resp.raise_for_status()
        foods = resp.json().get("foods") or []
    except (httpx.HTTPError, ValueError):
        logger.warning("USDA FoodData Central lookup failed for %r", term)
        return []
    out = []
    for f in foods:
        n = {x.get("nutrientNumber"): x.get("value") for x in f.get("foodNutrients") or []}
        kcal = _num(n.get("208"), _num(n.get("957"), _num(n.get("958"))))
        if kcal is None:
            continue
        out.append({
            "description": f.get("description") or term, "ref": str(f.get("fdcId")), "kcal": kcal,
            "protein": _num(n.get("203")), "fat": _num(n.get("204")), "carbs": _num(n.get("205")),
            "source": SOURCE_USDA,
        })
    return out


async def _pick(foods: list[dict]) -> dict[int, dict]:
    listing = [
        {"i": i, "food": f["label"], "candidates": [
            f"{j}: {'[Kenya] ' if c['source'] == SOURCE_KFCT else ''}{c['description']}" for j, c in enumerate(f["candidates"])
        ]}
        for i, f in enumerate(foods)
    ]
    try:
        reply = await xeai_gateway.chat_completion(
            [{"role": "system", "content": PICK_PROMPT}, {"role": "user", "content": json.dumps(listing)}],
            max_tokens=1500, temperature=0.1,
        )
        match = re.search(r"\{.*\}", reply.get("content") or "", re.DOTALL)
        picks = json.loads(match.group(0)).get("picks") if match else []
    except (xeai_gateway.XeAIGatewayError, json.JSONDecodeError):
        return {}
    return {int(p["i"]): p for p in picks or [] if isinstance(p, dict) and _num(p.get("i")) is not None}


async def resolve(db: Session, items: list[dict]) -> tuple[list[dict], float]:
    """Turn [{name, search_term, grams, portion, est_calories?}] into items
    with calories/macros and a `source` saying where the numbers came from:
    the verified table when a confident match exists, otherwise an AI estimate.
    """
    prepared = []
    for it in items:
        name = str(it.get("name") or "").strip()[:120]
        if not name:
            continue
        grams = min(max(_num(it.get("grams"), 100.0), 1.0), 5000.0)
        term = str(it.get("search_term") or name).strip()[:120]
        # Keyed on the food's name as well as the search phrase, so one vague
        # phrase from the vision model can never be cached as a different food.
        key = _key(name) if _key(name) == _key(term) else _key(f"{name} {term}")
        prepared.append({"name": name, "term": term, "key": key, "grams": grams,
                         "portion": str(it.get("portion") or f"{grams:g} g")[:80], "est": _num(it.get("est_calories"))})

    keys = {p["key"] for p in prepared}
    cached = {r.search_key: r for r in db.query(NutritionFood).filter(NutritionFood.search_key.in_(keys)).all()} if keys else {}

    missing = {
        p["key"]: {"term": p["term"], "key": p["key"], "name": p["name"], "label": p["name"] if _key(p["name"]) == p["key"] else f"{p['name']} ({p['term']})"}
        for p in prepared if p["key"] not in cached
    }
    ai: dict[str, dict] = {}
    if missing:
        todo = list(missing.values())
        kfct_rows = list({r.source_ref: r for r in db.query(NutritionFood).filter(NutritionFood.source == SOURCE_KFCT).all()}.values())
        async with httpx.AsyncClient(timeout=15.0) as client:
            results = await asyncio.gather(*(_fdc_search(client, m["term"]) for m in todo))
        for m, usda in zip(todo, results):
            m["candidates"] = _kfct_candidates(kfct_rows, m["name"], m["term"]) + usda
        picks = await _pick(todo)
        for i, m in enumerate(todo):
            p = picks.get(i) or {}
            idx = _num(p.get("pick"), -1)
            if idx is not None and 0 <= int(idx) < len(m["candidates"]):
                c = m["candidates"][int(idx)]
                row = NutritionFood(search_key=m["key"], description=c["description"][:255], source=c["source"],
                                    source_ref=c["ref"], kcal_100g=c["kcal"], protein_100g=c["protein"],
                                    carbs_100g=c["carbs"], fat_100g=c["fat"])
                try:
                    with db.begin_nested():
                        db.add(row)
                    cached[m["key"]] = row
                    continue
                except IntegrityError:
                    existing = db.query(NutritionFood).filter(NutritionFood.search_key == m["key"]).first()
                    if existing:
                        cached[m["key"]] = existing
                        continue
            if _num(p.get("kcal_100g")):
                ai[m["key"]] = p
        db.commit()

    out, total = [], 0.0
    for p in prepared:
        factor = p["grams"] / 100.0
        row, est = cached.get(p["key"]), ai.get(p["key"])
        if row is not None:
            vals = (row.kcal_100g, row.protein_100g, row.carbs_100g, row.fat_100g)
            source, matched = row.source, row.description
        elif est is not None:
            vals = (_num(est.get("kcal_100g")), _num(est.get("protein_100g")), _num(est.get("carbs_100g")), _num(est.get("fat_100g")))
            source, matched = SOURCE_AI, None
        else:
            vals = (p["est"] / factor if p["est"] else None, None, None, None)
            source, matched = SOURCE_AI, None
        kcal, protein, carbs, fat = (round(v * factor, 1) if v is not None else None for v in vals)
        total += kcal or 0
        out.append({"name": p["name"], "search_term": p["term"], "portion": p["portion"], "grams": round(p["grams"]),
                    "calories": kcal, "protein_g": protein, "carbs_g": carbs, "fat_g": fat,
                    "source": source, "matched": matched})
    return out, round(total)
