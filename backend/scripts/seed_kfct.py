"""Load the Kenya Food Composition Tables 2018 rows (data/kfct_2018.json,
produced by scripts/parse_kfct_pdf.py from the official FAO PDF) into
nutrition_foods. Idempotent: re-running updates existing rows in place.

    python -m scripts.seed_kfct
"""
import json
from pathlib import Path

from app.core.db import SessionLocal
from app.models.nutrition import NutritionFood
from app.services.nutrition import SOURCE_KFCT, _key

DATA = Path(__file__).resolve().parent.parent / "data" / "kfct_2018.json"


def main() -> None:
    foods = json.loads(DATA.read_text(encoding="utf-8"))["foods"]
    db = SessionLocal()
    by_key = {r.search_key: r for r in db.query(NutritionFood).all()}
    added = updated = 0
    for f in foods:
        key = _key(f["name"])
        row = by_key.get(key)
        if row is not None and not (row.source == SOURCE_KFCT and row.source_ref == f["code"]):
            # Another food already owns this normalised name — keep both findable.
            key = _key(f"{f['name']} {f['code']}")
            row = by_key.get(key)
        if row is None:
            row = NutritionFood(search_key=key)
            db.add(row)
            by_key[key] = row
            added += 1
        else:
            updated += 1
        row.description, row.source, row.source_ref = f["name"][:255], SOURCE_KFCT, f["code"]
        row.kcal_100g, row.protein_100g, row.carbs_100g, row.fat_100g = f["kcal"], f["protein"], f["carbs"], f["fat"]
    db.commit()
    print(f"KFCT 2018: {added} added, {updated} updated, {len(foods)} total")


if __name__ == "__main__":
    main()
