#!/usr/bin/env python3
"""Create a review-only PoE2DB candidate without touching runtime data."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DATA_TREE = ROOT / "data" / "poetore" / "poe2"
SCHEMA = "poe2db_provisional_candidate_v1"
LOCALES = ("us", "jp")
POOLS = ("normal", "desecrated")
MODS_VIEW_MARKER = "new ModsView("
USER_AGENT = "PoENavi PoE2DB provisional data audit"


class AlignmentError(ValueError):
    """Raised when localized pages cannot be aligned without guessing."""


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def extract_mods_view(html: bytes) -> dict[str, Any]:
    text = html.decode("utf-8")
    position = text.find(MODS_VIEW_MARKER)
    if position < 0:
        raise ValueError("PoE2DB page does not contain new ModsView(...)")
    position += len(MODS_VIEW_MARKER)
    payload, _end = json.JSONDecoder().raw_decode(text[position:])
    if not isinstance(payload, dict):
        raise TypeError("ModsView payload must be an object")
    for pool in POOLS:
        if not isinstance(payload.get(pool), list):
            raise TypeError(f"ModsView payload field {pool!r} must be a list")
    return payload


def _string_list(row: dict[str, Any], key: str) -> tuple[str, ...]:
    value = row.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise TypeError(f"{key} must be a list of strings")
    return tuple(value)


def structural_signature(row: dict[str, Any]) -> dict[str, Any]:
    try:
        level = int(row["Level"])
        generation = int(row["ModGenerationTypeID"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Level and ModGenerationTypeID must be integers") from exc
    drop_chance = row.get("DropChance")
    if not isinstance(drop_chance, (int, float)):
        raise TypeError("DropChance must be numeric")
    return {
        "required_level": level,
        "generation_type_id": generation,
        "families": _string_list(row, "ModFamilyList"),
        "spawn_tags": _string_list(row, "spawn_no"),
        "drop_chance": drop_chance,
    }


def _localized(row: dict[str, Any]) -> dict[str, str]:
    name = row.get("Name")
    text = row.get("str")
    if not isinstance(name, str) or not isinstance(text, str):
        raise TypeError("localized Name and str must be strings")
    return {"name": name, "text_html": text}


def _affix(generation_type_id: int) -> str:
    return {1: "prefix", 2: "suffix"}.get(
        generation_type_id, f"generation_{generation_type_id}"
    )


def _provisional_key(category: str, pool: str, index: int, signature: dict) -> str:
    value = json.dumps(
        [category, pool, index, signature],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "poe2db-" + sha256_bytes(value)[:24]


def _aligned_rows(
    category: str,
    pool: str,
    english: list[dict[str, Any]],
    japanese: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if len(english) != len(japanese):
        raise AlignmentError(
            f"{category}/{pool}: row count mismatch: us={len(english)} jp={len(japanese)}"
        )
    result = []
    for index, (en_row, ja_row) in enumerate(zip(english, japanese, strict=True)):
        en_signature = structural_signature(en_row)
        ja_signature = structural_signature(ja_row)
        if en_signature != ja_signature:
            raise AlignmentError(
                f"{category}/{pool}[{index}]: structural mismatch between us and jp"
            )
        generation = en_signature["generation_type_id"]
        result.append(
            {
                "provisional_key": _provisional_key(
                    category, pool, index, en_signature
                ),
                "source_index": index,
                "affix": _affix(generation),
                **en_signature,
                "localized": {
                    "en": _localized(en_row),
                    "ja": _localized(ja_row),
                },
            }
        )
    return result


def _assign_derived_tiers(rows: list[dict[str, Any]]) -> None:
    buckets: dict[tuple[Any, ...], set[int]] = defaultdict(set)
    for row in rows:
        key = (
            row["generation_type_id"],
            tuple(row["families"]),
            tuple(row["spawn_tags"]),
        )
        buckets[key].add(row["required_level"])
    tiers = {
        key: {
            level: index + 1 for index, level in enumerate(sorted(levels, reverse=True))
        }
        for key, levels in buckets.items()
    }
    for row in rows:
        key = (
            row["generation_type_id"],
            tuple(row["families"]),
            tuple(row["spawn_tags"]),
        )
        row["derived_tier"] = tiers[key][row["required_level"]]


def _source_pages(
    pages: dict[str, dict[str, bytes]],
    urls: dict[str, dict[str, str]],
    fetched_at: str,
) -> list[dict[str, Any]]:
    return [
        {
            "category": category,
            "locale": locale,
            "url": urls[category][locale],
            "fetched_at_utc": fetched_at,
            "sha256": sha256_bytes(pages[category][locale]),
            "snapshot": f"{category}.{locale}.html",
        }
        for category in sorted(pages)
        for locale in LOCALES
    ]


def build_candidate(
    pages: dict[str, dict[str, bytes]],
    *,
    fetched_at: str,
    urls: dict[str, dict[str, str]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    categories = []
    normal_rows = 0
    desecrated_rows = 0
    for category in sorted(pages):
        if set(pages[category]) != set(LOCALES):
            raise AlignmentError(f"{category}: both us and jp pages are required")
        localized = {
            locale: extract_mods_view(pages[category][locale]) for locale in LOCALES
        }
        pools = {}
        for pool in POOLS:
            rows = _aligned_rows(
                category,
                pool,
                localized["us"][pool],
                localized["jp"][pool],
            )
            _assign_derived_tiers(rows)
            pools[pool] = rows
        normal_rows += len(pools["normal"])
        desecrated_rows += len(pools["desecrated"])
        categories.append({"category": category, "pools": pools})

    summary = {
        "categories": len(categories),
        "normal_rows": normal_rows,
        "desecrated_rows": desecrated_rows,
    }
    source_pages = _source_pages(pages, urls, fetched_at)
    candidate = {
        "schema": SCHEMA,
        "provisional": True,
        "runtime_compatible": False,
        "source": {
            "provider": "PoE2DB",
            "pages": source_pages,
        },
        "warnings": [
            "Review-only candidate; never load this schema at runtime.",
            "Derived tiers are provisional and are not stable PoB2 modifier identities.",
            "Verify licensing, official Trade stat IDs, and Japanese in-game screenshots before adoption.",
        ],
        "categories": categories,
    }
    report = {
        "schema": "poe2db_provisional_audit_report_v1",
        "status": "REVIEW_REQUIRED",
        "candidate_schema": SCHEMA,
        "summary": summary,
        "pages": source_pages,
        "candidate_written": True,
    }
    return candidate, report


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def validate_output_paths(
    candidate_path: Path,
    report_path: Path,
    snapshot_dir: Path,
    runtime_data_tree: Path = RUNTIME_DATA_TREE,
) -> None:
    resolved = [candidate_path.resolve(), report_path.resolve(), snapshot_dir.resolve()]
    if len(set(resolved)) != len(resolved):
        raise ValueError("candidate, report, and snapshot outputs must be different")
    for path in resolved:
        if _inside(path, runtime_data_tree):
            raise ValueError(f"output must not be inside runtime data tree: {path}")
    for path in (candidate_path, report_path, snapshot_dir):
        if path.exists():
            raise FileExistsError(f"refusing to overwrite existing output: {path}")


def fetch_page(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def run_audit(
    *,
    categories: list[str],
    candidate_path: Path,
    report_path: Path,
    snapshot_dir: Path,
    base_url: str = "https://poe2db.tw",
    fetcher: Callable[[str], bytes] = fetch_page,
    fetched_at: str | None = None,
    runtime_data_tree: Path = RUNTIME_DATA_TREE,
) -> dict[str, Any]:
    validate_output_paths(candidate_path, report_path, snapshot_dir, runtime_data_tree)
    if not categories or len(categories) != len(set(categories)):
        raise ValueError("categories must be non-empty and unique")
    fetched_at = fetched_at or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    pages: dict[str, dict[str, bytes]] = {}
    urls: dict[str, dict[str, str]] = {}
    for category in categories:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", category):
            raise ValueError(f"unsafe PoE2DB category: {category!r}")
        pages[category] = {}
        urls[category] = {}
        for locale in LOCALES:
            url = (
                base_url.rstrip("/")
                + f"/{locale}/"
                + urllib.parse.quote(category, safe="")
            )
            urls[category][locale] = url
            pages[category][locale] = fetcher(url)

    snapshot_dir.mkdir(parents=True)
    for category in sorted(pages):
        for locale in LOCALES:
            (snapshot_dir / f"{category}.{locale}.html").write_bytes(
                pages[category][locale]
            )
    page_manifest = {
        "schema": "poe2db_snapshot_manifest_v1",
        "pages": _source_pages(pages, urls, fetched_at),
    }
    _write_json(snapshot_dir / "manifest.json", page_manifest)

    try:
        candidate, report = build_candidate(pages, fetched_at=fetched_at, urls=urls)
    except (AlignmentError, TypeError, ValueError) as exc:
        report = {
            "schema": "poe2db_provisional_audit_report_v1",
            "status": "BLOCKED",
            "error": str(exc),
            "pages": page_manifest["pages"],
            "candidate_written": False,
        }
        _write_json(report_path, report)
        return report

    _write_json(candidate_path, candidate)
    _write_json(report_path, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--category", action="append", dest="categories")
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    parser.add_argument("--base-url", default="https://poe2db.tw")
    args = parser.parse_args()
    report = run_audit(
        categories=args.categories or ["Daggers"],
        candidate_path=args.candidate,
        report_path=args.report,
        snapshot_dir=args.snapshot_dir,
        base_url=args.base_url,
    )
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 2 if report["status"] == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
