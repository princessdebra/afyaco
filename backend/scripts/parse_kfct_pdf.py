"""Extract the proximate (energy/protein/fat/carbohydrate per 100 g edible
portion) rows from the official Kenya Food Composition Tables 2018 PDF
(FAO / Government of Kenya, https://openknowledge.fao.org/handle/20.500.14283/i8897en).

Usage:
    pdftotext -raw I8897EN.pdf kfct_raw.txt
    python scripts/parse_kfct_pdf.py kfct_raw.txt data/kfct_2018.json

The PDF repeats every food code in several tables (proximates, minerals,
vitamins...). A row is only accepted as a proximate row when it passes two
arithmetic checks that mineral/vitamin rows cannot pass by accident:
  * kJ / kcal is the joule conversion factor (~4.184), and
  * water + protein + fat + carbohydrate + fibre + ash is ~100 g.
Rows failing either check are dropped and counted, never guessed at.
"""
import json
import re
import sys

CODE = re.compile(r"^(\d{5,6})\s+(.*)$")
NUM = re.compile(r"^\[?\d+(?:\.\d+)?\]?\*?$")


def number(tok: str) -> float | None:
    if tok in ("tr", "-"):
        return 0.0
    return float(tok.strip("[]*")) if NUM.match(tok) else None


def split_tail(text: str) -> tuple[str, list[float]]:
    """Split 'Name words 596 141 64.5 ...' into the name and its trailing numbers."""
    toks, vals = text.split(), []
    while toks:
        v = number(toks[-1])
        if v is None:
            break
        vals.insert(0, v)
        toks.pop()
    return " ".join(toks), vals


def proximates(vals: list[float]) -> dict | None:
    if len(vals) == 9 and vals[0] <= 1.0:  # leading edible-portion coefficient
        vals = vals[1:]
    if len(vals) != 8:
        return None
    kj, kcal, water, protein, fat, carbs, fibre, ash = vals
    if kcal <= 0 or not 4.05 <= kj / kcal <= 4.35:
        return None
    if not 96.0 <= water + protein + fat + carbs + fibre + ash <= 104.0:
        return None
    return {"kcal": kcal, "protein": protein, "fat": fat, "carbs": carbs}


def main(src: str, dest: str) -> None:
    lines = [ln.strip() for ln in open(src, encoding="utf-8", errors="replace")]
    foods, rejected, i = {}, set(), 0
    while i < len(lines):
        m = CODE.match(lines[i])
        if not m:
            i += 1
            continue
        code, rest = m.group(1), m.group(2)
        name, vals = split_tail(rest)
        # A long name wraps: "CODE name" / "(continuation)" / "1.00 510 121 ..."
        j = i + 1
        while len(vals) < 8 and j < min(i + 4, len(lines)) and not CODE.match(lines[j]):
            more_name, more_vals = split_tail(lines[j])
            if more_vals and not more_name:
                vals = more_vals
                j += 1
                break
            if more_vals:
                break
            name = f"{name} {more_name}".strip()
            j += 1
        row = proximates(vals)
        if row and name and code not in foods:
            foods[code] = {"code": code, "name": name, **row}
            rejected.discard(code)
        elif code not in foods:
            rejected.add(code)
        i += 1

    out = sorted(foods.values(), key=lambda f: f["code"])
    json.dump({
        "source": "Kenya Food Composition Tables 2018",
        "publisher": "FAO / Government of Kenya",
        "url": "https://openknowledge.fao.org/handle/20.500.14283/i8897en",
        "basis": "per 100 g edible portion",
        "foods": out,
    }, open(dest, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"accepted {len(out)} foods; {len(rejected)} codes had no row passing both checks")
    print("codes without a valid proximate row:", ", ".join(sorted(rejected)) or "none")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
