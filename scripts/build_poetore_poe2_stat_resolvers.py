from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path


EE2_REPOSITORY = "Kvan7/Exiled-Exchange-2"
EXPECTED_GROUP_COUNT = 47
EXPECTED_STRATEGIES = {
    "select": 30,
    "trivial-merge": 14,
    "filter": 1,
    "only-type": 1,
    "with-ref": 1,
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _revision(root: Path) -> str:
    top = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"], text=True,
    ).strip()
    revision = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True,
    ).strip()
    if Path(top).resolve() != root.resolve():
        raise ValueError("EE2 root must be a Git checkout root")
    return revision


def _official_entries(path: Path) -> dict[str, dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = {}
    for group in payload.get("result", ()):
        for row in group.get("entries", ()):
            stat_id = str(row.get("id") or "")
            if stat_id:
                rows[stat_id] = row
    return rows


def build_resolvers(
    ee2_root: Path,
    stats_en: Path,
    stats_ja: Path,
    existing_index: Path,
    *,
    expected_revision: str,
) -> dict:
    revision = _revision(ee2_root)
    if revision != expected_revision:
        raise ValueError(
            f"EE2 revision {revision} does not match {expected_revision}"
        )
    source = ee2_root / "renderer/public/data/en/stats.ndjson"
    groups = []
    strategies: dict[str, int] = {}
    all_ids: set[str] = set()
    for line_number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
        row = json.loads(line)
        resolve = row.get("resolve")
        if not resolve:
            continue
        strategy = str(resolve.get("strat") or "")
        strategies[strategy] = strategies.get(strategy, 0) + 1
        members = []
        for stat in row.get("stats") or ():
            ids = {
                str(kind): [str(stat_id) for stat_id in stat_ids or ()]
                for kind, stat_ids in ((stat.get("trade") or {}).get("ids") or {}).items()
                if stat_ids
            }
            all_ids.update(stat_id for stat_ids in ids.values() for stat_id in stat_ids)
            members.append({
                "internal_id": str(stat.get("id") or ""),
                "ref": str(stat.get("ref") or ""),
                "trade_ids": ids,
            })
        groups.append({
            "ordinal": len(groups) + 1,
            "source_line": line_number,
            "strategy": strategy,
            **({"test": resolve["test"]} if "test" in resolve else {}),
            "members": members,
        })
    if len(groups) != EXPECTED_GROUP_COUNT or strategies != EXPECTED_STRATEGIES:
        raise ValueError(
            f"unexpected EE2 resolver inventory: groups={len(groups)}, "
            f"strategies={strategies}"
        )

    official_en = _official_entries(stats_en)
    official_ja = _official_entries(stats_ja)
    live_ids = all_ids & official_en.keys() & official_ja.keys()
    existing = {
        str(row.get("id") or "")
        for row in json.loads(existing_index.read_text(encoding="utf-8")).get("entries", ())
    }
    missing_ids = sorted(live_ids - existing)
    stat_entries = []
    for stat_id in missing_ids:
        en = official_en[stat_id]
        ja = official_ja[stat_id]
        if en.get("type") != ja.get("type"):
            raise ValueError(f"official type mismatch: {stat_id}")
        stat_entries.append({
            "id": stat_id,
            "type": str(en.get("type") or stat_id.split(".", 1)[0]),
            "text": {"en": str(en["text"]), "ja": str(ja["text"])},
        })
    return {
        "schema_version": 1,
        "source": {
            "repository": EE2_REPOSITORY,
            "revision": revision,
            "component": "all duplicate Stat resolver groups",
            "official_stats": {
                "en_sha256": _sha256(stats_en),
                "ja_sha256": _sha256(stats_ja),
            },
            "selection": {
                "group_count": len(groups),
                "strategy_counts": strategies,
                "referenced_trade_id_count": len(all_ids),
                "current_official_trade_id_count": len(live_ids),
                "added_stat_id_count": len(stat_entries),
            },
        },
        "groups": groups,
        "stat_entries": stat_entries,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ee2-root", type=Path, required=True)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--stats-en", type=Path, required=True)
    parser.add_argument("--stats-ja", type=Path, required=True)
    parser.add_argument("--existing-index", type=Path, required=True)
    args = parser.parse_args()
    payload = build_resolvers(
        args.ee2_root,
        args.stats_en,
        args.stats_ja,
        args.existing_index,
        expected_revision=args.expected_revision,
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
