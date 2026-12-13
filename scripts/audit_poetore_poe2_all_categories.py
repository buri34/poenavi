"""現行Trade2全カテゴリとPoENavi identityの差分をレビュー用JSONへ固定する。"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

USER_AGENT = "PoENavi/poetore-poe2-all-category-audit (github.com/buri34/poenavi)"

POE2DB_PAGE_CATEGORIES = {
    "Foci": "Focus",
    "Bucklers": "Buckler",
    "Body_Armours": "Body Armour",
    "Helmets": "Helmet",
    "Gloves": "Gloves",
    "Boots": "Boots",
    "Quivers": "Quiver",
    "Bows": "Bow",
    "Crossbows": "Crossbow",
    "Spears": "Spear",
    "Flails": "Flail",
    "Staves": "Staff",
    "Quarterstaves": "Warstaff",
    "Wands": "Wand",
    "Sceptres": "Sceptre",
    "One_Hand_Maces": "One Hand Mace",
    "Two_Hand_Maces": "Two Hand Mace",
    "One_Hand_Swords": "One Hand Sword",
    "Two_Hand_Swords": "Two Hand Sword",
    "One_Hand_Axes": "One Hand Axe",
    "Two_Hand_Axes": "Two Hand Axe",
    "Daggers": "Dagger",
    "Traps": "Trap",
    "Talismans": "Talisman",
    "Rings": "Ring",
    "Amulets": "Amulet",
    "Belts": "Belt",
    "Skill_Gems": "Active Skill Gem",
    "Support_Gems": "Support Skill Gem",
    "Meta_Gems": "MetaSkillGem",
}

# PoE2DBの表示が現行公式Trade2日本語より古い3件。現行公式値だけを採用する。
OFFICIAL_JA_OVERRIDES = {
    "Overclad Armour": "重装のアーマー",
    "Runeforged Reckoner Jacket": "ルーンフォージの審判者のジャケット",
    "Runeforged Umbral Garb": "ルーンフォージの影の服",
    "Prospero's Coin": "プロスペロのコイン",
    "Hinekora's Will": "ヒネコラの意志",
}

HELD_IDENTITIES = {
    "Heavy Projectiles II": "日本語公式名がHeavy Projectiles Iと同じ「重量投射物 I」",
    "Pinned": "削除済み残骸として既存Gem全体監査で除外済み",
}

IDENTITY_ALIAS_UPDATES = (
    ("Cabalist Helm", "秘教の兜", "秘教の冠"),
    ("Dark Blade", "ダークブレード", "闇の刃"),
    ("Enlightened Robe", "悟りのローブ", "覚者のローブ"),
    ("Grand Cuisses", "大いなる腿当て", "大いなる脛当て"),
    ("Jade Amulet", "ヒスイのアミュレット", "翡翠のアミュレット"),
    ("Jade Club", "ヒスイの棍棒", "翡翠の棍棒"),
    ("Jade Tiara", "ヒスイのティアラ", "翡翠のティアラ"),
    (
        "Runeforged Jade Tiara",
        "ルーンフォージのヒスイのティアラ",
        "ルーンフォージの翡翠のティアラ",
    ),
    (
        "Runemastered Jade Tiara",
        "ルーンマスターのヒスイのティアラ",
        "ルーンマスターの翡翠のティアラ",
    ),
    ("Regalia Longsword", "レガリアロングソード", "王家のロングソード"),
    (
        "Runemastered Grand Cuisses",
        "ルーンマスターの大いなる腿当て",
        "ルーンマスターの大いなる脛当て",
    ),
)


class _Poe2DbParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, str, str]] = []
        self._anchor: tuple[str, str] | None = None
        self._anchor_text: list[str] = []
        self._in_title = False
        self._title_text: list[str] = []

    @property
    def title(self) -> str:
        return "".join(self._title_text).split(" - PoE2DB", 1)[0].strip()

    def handle_starttag(self, tag: str, attrs) -> None:
        values = dict(attrs)
        if tag == "a" and "whiteitem" in values.get("class", "").split():
            self._anchor = (values.get("href", ""), values.get("class", ""))
            self._anchor_text = []
        elif tag == "title":
            self._in_title = True

    def handle_data(self, data: str) -> None:
        if self._anchor is not None:
            self._anchor_text.append(data)
        if self._in_title:
            self._title_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._anchor is not None:
            text = " ".join("".join(self._anchor_text).split())
            if text:
                self.rows.append((*self._anchor, text))
            self._anchor = None
            self._anchor_text = []
        elif tag == "title":
            self._in_title = False


def parse_poe2db(blob: bytes) -> _Poe2DbParser:
    parser = _Poe2DbParser()
    parser.feed(blob.decode("utf-8", "replace"))
    return parser


def _sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _fetch(url: str) -> tuple[bytes, str]:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=60) as response:
        return response.read(), response.geturl()


def _known_names(entries: list[dict], namespace: str, language: str = "en") -> set[str]:
    names: set[str] = set()
    for entry in entries:
        if entry.get("namespace") != namespace:
            continue
        if name := str((entry.get("names") or {}).get(language, "")).strip():
            names.add(name)
        names.update(
            str(alias).strip()
            for alias in (entry.get("aliases") or {}).get(language, ())
            if str(alias).strip()
        )
    return names


def _official_missing(items_en: dict, identity_entries: list[dict]) -> list[dict]:
    item_names = _known_names(identity_entries, "ITEM")
    gem_names = _known_names(identity_entries, "GEM")
    unique_names = _known_names(identity_entries, "UNIQUE")
    missing = []
    for group in items_en.get("result", ()):
        group_id = str(group.get("id", ""))
        known_types = item_names | gem_names if group_id == "gem" else item_names
        types = {
            str(row.get("type", "")).strip()
            for row in group.get("entries", ())
            if str(row.get("type", "")).strip()
        }
        names = {
            str(row.get("name", "")).strip()
            for row in group.get("entries", ())
            if str(row.get("name", "")).strip()
        }
        missing.extend(
            {"kind": "type", "group": group_id, "name": name}
            for name in sorted(types - known_types)
        )
        missing.extend(
            {"kind": "unique", "group": group_id, "name": name}
            for name in sorted(names - unique_names)
        )
    return missing


def _official_values(items: dict, field: str) -> set[str]:
    return {
        str(row.get(field, "")).strip()
        for group in items.get("result", ())
        for row in group.get("entries", ())
        if str(row.get(field, "")).strip()
    }


def _valid_alias_baseline(target: dict | None, current: str, previous: str) -> bool:
    if target is None:
        return False
    target_name = (target.get("names") or {}).get("ja")
    target_aliases = (target.get("aliases") or {}).get("ja", ())
    return target_name == previous or (
        target_name == current and previous in target_aliases
    )


def _category_for_fallback(candidate: dict, css_class: str) -> str:
    name = candidate["name"]
    if candidate["kind"] == "unique":
        return ""
    if candidate["group"] == "gem":
        return "Support Skill Gem"
    if candidate["group"] == "currency":
        return "SoulCore" if "SoulCore" in css_class else "Currency"
    if name == "Prospero's Coin":
        return "Coin"
    if candidate["group"] == "armour":
        return "Shield"
    raise ValueError(f"fallback category is unknown: {candidate}")


def _unique_base(items_en: dict, unique_name: str) -> str:
    matches = [
        str(row.get("type", "")).strip()
        for group in items_en.get("result", ())
        for row in group.get("entries", ())
        if str(row.get("name", "")).strip() == unique_name
    ]
    if len(set(matches)) != 1:
        raise ValueError(f"unique base is ambiguous: {unique_name} / {matches}")
    return matches[0]


def build_review(
    items_en: dict,
    items_ja: dict,
    identity: dict,
    *,
    fetch: Callable[[str], tuple[bytes, str]] = _fetch,
    verified_at: str | None = None,
) -> dict:
    source_records: dict[str, dict] = {}

    def recorded_fetch(url: str) -> tuple[bytes, str]:
        blob, final_url = fetch(url)
        source_records[final_url] = {"url": final_url, "sha256": _sha256(blob), "bytes": len(blob)}
        return blob, final_url

    mapped: dict[str, dict] = {}
    for page, category in POE2DB_PAGE_CATEGORIES.items():
        rows = {}
        for language in ("us", "jp"):
            blob, _ = recorded_fetch(f"https://poe2db.tw/{language}/{page}")
            parsed = parse_poe2db(blob)
            rows[language] = {
                href: {"class": css_class, "name": name}
                for href, css_class, name in parsed.rows
            }
        for href in rows["us"].keys() & rows["jp"].keys():
            english = rows["us"][href]
            mapped.setdefault(english["name"], {
                "ja": rows["jp"][href]["name"],
                "category": category,
                "poe2db_path": href,
            })

    missing = _official_missing(items_en, list(identity.get("entries", ())))
    official_ja_types = _official_values(items_ja, "type")
    official_ja_names = _official_values(items_ja, "name")
    adopted = []
    held = []
    unresolved = []
    for candidate in missing:
        name = candidate["name"]
        if reason := HELD_IDENTITIES.get(name):
            held.append({**candidate, "decision": "hold", "reason": reason})
            continue
        resolved = mapped.get(name)
        if name == "Hinekora's Will":
            # This newly listed Unique is not yet present in PoE2DB. The
            # official EN/JA accessory arrays have equal length and the same
            # surrounding Hinekora's Sight / Heartbound Loop anchors.
            resolved = {
                "ja": OFFICIAL_JA_OVERRIDES[name],
                "category": "",
                "poe2db_path": "official-trade2-bilingual-anchored",
            }
        if resolved is None:
            path = quote(name.replace("'", "").replace(" ", "_"), safe="_")
            en_blob, final_en_url = recorded_fetch(f"https://poe2db.tw/us/{path}")
            path = urlparse(final_en_url).path.removeprefix("/us/")
            ja_blob, _ = recorded_fetch(f"https://poe2db.tw/jp/{path}")
            en_page = parse_poe2db(en_blob)
            ja_page = parse_poe2db(ja_blob)
            css_class = next(
                (css for _href, css, text in en_page.rows if text == name), ""
            )
            if en_page.title.replace("_", " ") != name or not ja_page.title:
                unresolved.append({**candidate, "reason": "PoE2DB title mismatch"})
                continue
            resolved = {
                "ja": ja_page.title,
                "category": _category_for_fallback(candidate, css_class),
                "poe2db_path": path,
            }
        japanese = OFFICIAL_JA_OVERRIDES.get(name, resolved["ja"])
        official_values = official_ja_names if candidate["kind"] == "unique" else official_ja_types
        if japanese not in official_values:
            unresolved.append({
                **candidate,
                "reason": "Japanese identity is absent from current official Trade2",
                "candidate_ja": japanese,
            })
            continue
        if candidate["kind"] == "unique":
            entry = {
                "namespace": "UNIQUE",
                "ref_name": name,
                "names": {"en": name, "ja": japanese},
                "base_ref": _unique_base(items_en, name),
            }
        else:
            namespace = "GEM" if candidate["group"] == "gem" else "ITEM"
            entry = {
                "namespace": namespace,
                "ref_name": name,
                "names": {"en": name, "ja": japanese},
                "category": resolved["category"],
            }
        adopted.append({**candidate, "entry": entry, "poe2db_path": resolved["poe2db_path"]})

    aliases = []
    official_ja_all = official_ja_types | official_ja_names
    local_by_ref = {
        (row.get("namespace"), row.get("ref_name")): row
        for row in identity.get("entries", ())
    }
    for ref_name, current, previous in IDENTITY_ALIAS_UPDATES:
        target = local_by_ref.get(("ITEM", ref_name))
        if not _valid_alias_baseline(target, current, previous):
            raise ValueError(f"alias baseline mismatch: {ref_name}")
        if current not in official_ja_all:
            raise ValueError(f"alias current name is absent from official Trade2: {ref_name}")
        aliases.append({
            "namespace": "ITEM",
            "ref_name": ref_name,
            "names": {"ja": current},
            "preserve_as_aliases": {"ja": [previous]},
        })

    if unresolved:
        raise ValueError(f"unresolved identity candidates: {unresolved}")
    entries = sorted(
        (row["entry"] for row in adopted),
        key=lambda row: (row["namespace"], row["ref_name"], row.get("base_ref", "")),
    )
    return {
        "schema_version": 1,
        "source": {
            "verified_at": verified_at or datetime.now(UTC).isoformat(),
            "official": {
                "items_en": {"url": "https://www.pathofexile.com/api/trade2/data/items"},
                "items_ja": {"url": "https://jp.pathofexile.com/api/trade2/data/items"},
            },
            "poe2db": {
                "provider": "PoE2DB bilingual category and identity pages",
                "sources": sorted(source_records.values(), key=lambda row: row["url"]),
            },
            "alignment": {
                "official_missing_count": len(missing),
                "adopted_count": len(entries),
                "held_count": len(held),
                "alias_update_count": len(aliases),
                "adopted_by_group": dict(sorted(Counter(row["group"] for row in adopted).items())),
            },
        },
        "identity_entries": entries,
        "identity_alias_updates": aliases,
        "held_identities": sorted(held, key=lambda row: (row["group"], row["name"])),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--items-en", type=Path, required=True)
    parser.add_argument("--items-ja", type=Path, required=True)
    parser.add_argument("--identity-index", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    items_en_blob = args.items_en.read_bytes()
    items_ja_blob = args.items_ja.read_bytes()
    review = build_review(
        json.loads(items_en_blob),
        json.loads(items_ja_blob),
        json.loads(args.identity_index.read_text(encoding="utf-8")),
    )
    review["source"]["official"]["items_en"]["sha256"] = _sha256(items_en_blob)
    review["source"]["official"]["items_ja"]["sha256"] = _sha256(items_ja_blob)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(review["source"]["alignment"], ensure_ascii=False, indent=2))
    print(f"review: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
