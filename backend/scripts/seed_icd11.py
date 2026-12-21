"""Crawls the REAL WHO ICD-11 MMS linearization from a self-hosted WHO
ICD-API Docker container (https://icd.who.int/docs/icd-api/ICDAPI-DockerContainer/)
and seeds it into icd11_codes. Every code/title/definition here comes
straight from the WHO API response — nothing is written from memory.

Prerequisite: the WHO ICD-API container must already be running and
reachable (see the devserver run command used alongside this script; not
duplicated here since it's a one-off ops step, not application code).

Run with: python scripts/seed_icd11.py
Resumable: raw entity responses are cached to ./data/icd11/cache/, and rows
already in the DB (by entity_uri) are skipped on a re-run.
"""

import asyncio
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import httpx
from sqlalchemy import func

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.db import SessionLocal
from app.models.clinical import Icd11Code

ICD_API_BASE_URL = os.environ.get("ICD_API_BASE_URL", "http://host.docker.internal:8382")
HEADERS = {"API-Version": "v2", "Accept-Language": "en", "Accept": "application/json"}
CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "icd11" / "cache"
CONCURRENCY = 10
MAX_RETRIES = 4
BATCH_SIZE = 200

LEADING_MARKS_RE = re.compile(r"^[\s\-–—]+")


def clean_title(raw: str) -> str:
    """Strips leading dash/indent markers some ICD exports use, without
    otherwise touching the wording — per the task's formatting-quirks rule.
    """
    return LEADING_MARKS_RE.sub("", raw).strip()


def cache_path_for(uri: str) -> Path:
    safe = quote(uri, safe="")
    return CACHE_DIR / f"{safe}.json"


def request_url_for(uri: str) -> str:
    """Entity JSON from the container uses id.who.int as a canonical URI
    namespace, not a fetchable address — the actual container only serves
    content at its own base URL with the same path, so swap the host.
    """
    path = uri.split("://", 1)[1].split("/", 1)[1] if "://" in uri else uri.lstrip("/")
    return f"{ICD_API_BASE_URL}/{path}"


async def fetch_entity(client: httpx.AsyncClient, sem: asyncio.Semaphore, uri: str) -> dict | None:
    cache_file = cache_path_for(uri)
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))

    request_url = request_url_for(uri)
    delay = 1.0
    for attempt in range(MAX_RETRIES):
        try:
            async with sem:
                resp = await client.get(request_url, headers=HEADERS, timeout=30)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json()
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(data), encoding="utf-8")
            return data
        except Exception as exc:
            if attempt == MAX_RETRIES - 1:
                print(f"  FAILED after {MAX_RETRIES} attempts: {uri} ({exc})")
                return None
            await asyncio.sleep(delay)
            delay *= 2
    return None


async def crawl() -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()

    async with httpx.AsyncClient() as client:
        sem = asyncio.Semaphore(CONCURRENCY)

        root_index = await fetch_entity(client, sem, f"{ICD_API_BASE_URL}/icd/release/11/mms")
        if root_index is None:
            raise RuntimeError("Could not reach the ICD-API container — is it running on ICD_API_BASE_URL?")
        latest_release_uri = root_index["latestRelease"]
        release_id = latest_release_uri.rstrip("/").split("/")[-2]
        print(f"Release: {release_id} (from {latest_release_uri})")

        root = await fetch_entity(client, sem, latest_release_uri)
        if root is None:
            raise RuntimeError(f"Could not fetch MMS root entity at {latest_release_uri}")

        # BFS: (uri, chapter_title). Chapter title is fixed to whichever
        # top-level child this branch descends from, and carried down
        # unchanged to every descendant, matching the model's flat
        # "chapter" column.
        queue: list[tuple[str, str | None]] = [(c, None) for c in root.get("child", [])]
        processed = 0

        while queue:
            batch = queue[:CONCURRENCY]
            queue = queue[CONCURRENCY:]
            results = await asyncio.gather(*[fetch_entity(client, sem, uri) for uri, _chapter in batch])

            for (uri, chapter), entity in zip(batch, results):
                if entity is None or uri in seen:
                    continue
                seen.add(uri)
                processed += 1
                if processed % 500 == 0:
                    print(f"  processed {processed}, coded rows so far: {len(rows)}, queue: {len(queue)}")

                class_kind = entity.get("classKind", "")
                title_raw = (entity.get("title") or {}).get("@value", "")
                this_chapter = chapter if chapter is not None else title_raw  # top-level entity IS the chapter
                code = (entity.get("code") or "").strip()

                if code:
                    definition = (entity.get("definition") or {}).get("@value")
                    parent_list = entity.get("parent") or []
                    rows.append({
                        "code": code,
                        "release": release_id,
                        "title": clean_title(title_raw),
                        "definition": definition,
                        "chapter": clean_title(this_chapter),
                        "class_kind": class_kind,
                        "entity_uri": uri,
                        "parent_uri": parent_list[0] if parent_list else None,
                    })

                for child_uri in entity.get("child", []):
                    if child_uri not in seen:
                        queue.append((child_uri, this_chapter))

        print(f"Crawl complete: {processed} entities visited, {len(rows)} coded rows found.")
        return rows


def write_rows(rows: list[dict]) -> None:
    db = SessionLocal()
    try:
        existing_uris = {u for (u,) in db.query(Icd11Code.entity_uri).all()}
        new_rows = [r for r in rows if r["entity_uri"] not in existing_uris]
        print(f"{len(existing_uris)} already in DB, {len(new_rows)} new rows to insert.")
        now = datetime.now(timezone.utc)
        for i in range(0, len(new_rows), BATCH_SIZE):
            batch = [{**r, "id": uuid.uuid4(), "created_at": now, "updated_at": now} for r in new_rows[i:i + BATCH_SIZE]]
            db.bulk_insert_mappings(Icd11Code, batch)
            db.commit()
            print(f"  inserted {min(i + BATCH_SIZE, len(new_rows))}/{len(new_rows)}")
    finally:
        db.close()


def sanity_checks(release_id: str) -> None:
    db = SessionLocal()
    try:
        total = db.query(Icd11Code).filter(Icd11Code.release == release_id).count()
        print(f"\nTotal coded rows for release {release_id}: {total}")
        if not (14000 <= total <= 22000):
            print(f"  WARNING: expected roughly ~17,000 rows — {total} is notably outside that range.")

        dupes = (
            db.query(Icd11Code.code, Icd11Code.release)
            .filter(Icd11Code.release == release_id)
            .group_by(Icd11Code.code, Icd11Code.release)
            .having(func.count() > 1)
            .all()
        )
        print(f"Duplicate (code, release) pairs: {len(dupes)}" + (f" — e.g. {dupes[:5]}" if dupes else ""))

        malformed = db.query(Icd11Code).filter(
            Icd11Code.release == release_id, (Icd11Code.code == "") | (Icd11Code.title == "")
        ).count()
        print(f"Malformed (empty code/title) rows: {malformed}")

        db30 = db.query(Icd11Code).filter(Icd11Code.code == "DB30", Icd11Code.release == release_id).first()
        print(f"Spot check DB30: {db30.title if db30 else 'NOT FOUND'}")

        for code in ["1A00", "5A11", "BA00", "CA23"]:
            row = db.query(Icd11Code).filter(Icd11Code.code == code, Icd11Code.release == release_id).first()
            print(f"Spot check {code}: {row.title if row else 'NOT FOUND'} (chapter: {row.chapter if row else '—'})")
    finally:
        db.close()


async def main() -> None:
    rows = await crawl()
    if not rows:
        print("No rows crawled — aborting without touching the database.")
        return
    write_rows(rows)
    sanity_checks(rows[0]["release"])


if __name__ == "__main__":
    asyncio.run(main())
