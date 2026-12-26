from __future__ import annotations

from collections import Counter

import pytest

from src.poetore.poe2.metadata import (
    resolve_stat_group_candidates,
    resolve_stat_line_candidates,
    stat_entries,
    stat_resolver_payload,
)
from src.poetore.poe2.parser import parse_item_text
from src.poetore.poe2.trade import build_search_query, poe2_trade_filters


_CATEGORY_CONTEXT = {
    "ARMOUR": ("body_armour", "Test Armour"),
    "WEAPON": ("one_sword", "Test Sword"),
    "Sanctum Relic": ("relic", "Test Relic"),
    "Amulet": ("amulet", "Test Amulet"),
    "Belt": ("belt", "Test Belt"),
    "Body Armour": ("body_armour", "Test Armour"),
    "Gloves": ("gloves", "Test Gloves"),
    "Boots": ("boots", "Test Boots"),
    "Flask": ("life_flask", "Test Flask"),
    "Charm": ("charm", "Test Charm"),
    "Focus": ("focus", "Test Focus"),
    "Staff": ("staff", "Test Staff"),
    "Wand": ("wand", "Test Wand"),
    "Overseer Tablet": ("tablet", "Overseer Tablet"),
    "Sceptre": ("sceptre", "Test Sceptre"),
    "Shield": ("shield", "Test Shield"),
    "TowerAugment": ("tablet", "Test Tablet"),
    "Two Hand Mace": ("two_mace", "Test Mace"),
    "Jewel": ("jewel", "Test Jewel"),
}

_IDENTITY_CATEGORY = {
    "body_armour": "Body Armour", "boots": "Boots", "gloves": "Gloves",
    "focus": "Focus", "staff": "Staff", "wand": "Wand",
    "sceptre": "Sceptre", "shield": "Shield", "two_mace": "Two Hand Mace",
    "amulet": "Amulet", "belt": "Belt", "ring": "Ring",
    "life_flask": "Flask", "mana_flask": "Flask",
    "charm": "Charm", "jewel": "Jewel", "relic": "Relic",
    "tablet": "TowerAugment", "one_sword": "One Hand Sword",
}


def _rows_for_namespace(group: dict, namespace: str):
    rows = []
    for member in group["members"]:
        ids = member["trade_ids"].get(namespace) or ()
        if ids:
            rows.append(({"id": ids[0], "type": namespace}, (10.0,)))
    return tuple(rows)


def _context(expected):
    if expected == "Unique":
        return "ring", "unique", "Test Unique", "Test Ring"
    category, base_type = _CATEGORY_CONTEXT.get(expected, ("ring", "Test Ring"))
    return category, "rare", "Test Unique", base_type


def test_fixed_resolver_inventory_covers_all_47_ee2_groups_and_live_ids():
    payload = stat_resolver_payload()
    assert len(payload["groups"]) == 47
    assert Counter(row["strategy"] for row in payload["groups"]) == {
        "select": 30,
        "trivial-merge": 14,
        "filter": 1,
        "only-type": 1,
        "with-ref": 1,
    }
    assert payload["source"]["selection"] == {
        "group_count": 47,
        "strategy_counts": {
            "filter": 1, "only-type": 1, "select": 30,
            "trivial-merge": 14, "with-ref": 1,
        },
        "referenced_trade_id_count": 272,
        "current_official_trade_id_count": 271,
        "added_stat_id_count": 17,
    }
    bundled = {str(row["id"]) for row in stat_entries()}
    assert all(row["id"] in bundled for row in payload["stat_entries"])


def test_all_current_official_resolver_stat_texts_match_in_english_and_japanese():
    entries = {str(row["id"]): row for row in stat_entries()}
    checked = []
    for group in stat_resolver_payload()["groups"]:
        for member in group["members"]:
            for stat_ids in member["trade_ids"].values():
                for stat_id in stat_ids:
                    entry = entries.get(stat_id)
                    if entry is None or entry.get("type") == "pseudo":
                        continue
                    for language, template in entry["text"].items():
                        text = str(template).replace("#", "10")
                        rows = resolve_stat_line_candidates(text, entry["type"])
                        assert stat_id in {
                            str(row[0].get("id") or "") for row in rows
                        }, (group["ordinal"], stat_id, language, text)
                        checked.append((stat_id, language))
    assert len(checked) == 540


@pytest.mark.parametrize("group", stat_resolver_payload()["groups"], ids=lambda g: f"group-{g['ordinal']}")
def test_every_resolver_group_executes_every_reviewed_branch(group):
    strategy = group["strategy"]
    if strategy == "trivial-merge":
        namespaces = {
            namespace
            for member in group["members"]
            for namespace in member["trade_ids"]
        }
        exercised = False
        for namespace in namespaces:
            rows = _rows_for_namespace(group, namespace)
            if not rows:
                continue
            resolution = resolve_stat_group_candidates(
                rows, item_category="ring", identity_category="Ring",
                rarity="rare", ref_name=None,
                modifier_type=namespace, base_type="Test Ring",
            )
            assert resolution is not None
            selected, alternatives = resolution
            assert selected == rows[0]
            assert alternatives == tuple(row[0]["id"] for row in rows[1:])
            exercised = True
        assert exercised
        return

    tests = group["test"]
    for index, expected in enumerate(tests):
        member = group["members"][index]
        for namespace in member["trade_ids"]:
            rows = _rows_for_namespace(group, namespace)
            if not rows:
                continue
            if strategy == "only-type" and isinstance(expected, dict):
                if namespace not in expected:
                    continue
                expected_category = expected[namespace]
            else:
                expected_category = expected
            category, rarity, ref_name, base_type = _context(expected_category)
            if strategy == "with-ref":
                ref_name = expected
            resolution = resolve_stat_group_candidates(
                rows,
                item_category=category,
                identity_category=_IDENTITY_CATEGORY.get(category),
                rarity=rarity,
                ref_name=ref_name,
                modifier_type="augment" if namespace == "rune" else namespace,
                base_type=base_type,
            )
            assert resolution is not None
            selected, alternatives = resolution
            assert alternatives == ()
            if strategy == "filter" and expected is None:
                # Filter fallbacks are tried in source order; exact text matching
                # narrows these to one candidate before the resolver in production.
                continue
            assert selected is not None
            assert selected[0]["id"] in member["trade_ids"][namespace]


@pytest.mark.parametrize(("language", "label", "expected_id"), (
    ("en", "Grants Skill: Level 19 Lightning Bolt", "skill.unique_breach_lightning_bolt"),
    ("ja", "スキルを付与: レベル19 ライトニングボルト", "skill.unique_breach_lightning_bolt"),
))
def test_amulet_lightning_bolt_uses_category_specific_trade_id(language, label, expected_id):
    labels = (
        ("Item Class: Amulets", "Rarity: Rare", "Solar Pendant", "Portent Amulet")
        if language == "en" else
        ("アイテムクラス: アミュレット", "レアリティ: レア", "太陽のペンダント", "前兆のアミュレット")
    )
    item = parse_item_text("\n".join((*labels, "--------", label)))
    skill = next(modifier for modifier in item.modifiers if modifier.kind == "skill")
    assert skill.stat_id == expected_id


@pytest.mark.parametrize(("category", "text", "expected_id"), (
    ("life_flask", "25% increased Duration", "explicit.stat_1256719186"),
    ("mana_flask", "持続時間が25%増加する", "explicit.stat_1256719186"),
    ("charm", "25% increased Duration", "explicit.stat_2541588185"),
    ("charm", "持続時間が25%増加する", "explicit.stat_2541588185"),
))
def test_duration_suffix_is_restored_from_item_category(category, text, expected_id):
    rows = resolve_stat_line_candidates(
        text, "explicit", item_category=category,
    )
    selected, alternatives = resolve_stat_group_candidates(
        rows, item_category=category,
        identity_category=_IDENTITY_CATEGORY.get(category),
        rarity="rare", ref_name=None,
        modifier_type="explicit", base_type=f"Test {category}",
    )
    assert selected[0]["id"] == expected_id
    assert alternatives == ()


@pytest.mark.parametrize(("header", "text"), (
    (
        "Item Class: Life Flasks\nRarity: Magic\nConcentrated Ultimate Life Flask",
        "25% increased Duration",
    ),
    (
        "アイテムクラス: マナフラスコ\nレアリティ: マジック\n濃縮された 究極のマナフラスコ",
        "持続時間が25%増加する",
    ),
))
def test_flask_parser_passes_identity_category_to_common_resolver(header, text):
    item = parse_item_text(
        f"{header}\n--------\nアイテムレベル: 80\n--------\n"
        f"{{ サフィックスモッド }}\n{text}"
    )
    modifier = next(row for row in item.modifiers if row.stat_id)
    assert modifier.stat_id == "explicit.stat_1256719186"


def test_shield_only_selection_does_not_treat_targe_as_shield():
    group = next(
        row for row in stat_resolver_payload()["groups"]
        if row.get("test") == ["Shield", None]
    )
    rows = _rows_for_namespace(group, "explicit")
    shield, _alternatives = resolve_stat_group_candidates(
        rows, item_category="shield", identity_category="Shield", rarity="rare",
        ref_name=None, modifier_type="explicit", base_type="Test Shield",
    )
    targe, _alternatives = resolve_stat_group_candidates(
        rows, item_category="shield", identity_category="Targe", rarity="rare",
        ref_name=None, modifier_type="explicit", base_type="Test Targe",
    )
    assert shield[0]["id"] in group["members"][0]["trade_ids"]["explicit"]
    assert targe[0]["id"] in group["members"][1]["trade_ids"]["explicit"]


def test_trivial_merge_sends_same_namespace_ids_as_one_or_group():
    item = parse_item_text("""Item Class: Staves
Rarity: Rare
Ashen Staff
--------
Item Level: 80
--------
Grants Skill: Level 20 Storm Caster""")
    modifier = next(modifier for modifier in item.modifiers if modifier.kind == "skill")
    assert modifier.stat_ids == (
        "skill.byrnabas_tornado_cold",
        "skill.byrnabas_tornado_lightning",
    )
    rows = poe2_trade_filters(item)
    payload = build_search_query(item, stat_filters=rows)["query"]
    group = next(row for row in payload["stats"] if row["type"] == "count")
    assert group["value"] == {"min": 1}
    assert [row["id"] for row in group["filters"]] == list(modifier.stat_ids)
