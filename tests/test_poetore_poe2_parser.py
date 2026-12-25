from __future__ import annotations

import csv
from dataclasses import replace
import json
from pathlib import Path

import pytest

from src.poetore.models import ItemModifier
from src.poetore.poe2 import parser as poe2_parser
from src.poetore.poe2.metadata import resolve_stat_line_candidates, stat_entries
from src.poetore.poe2.parser import Poe2ItemParseError, TRADE_CATEGORY_BY_CATEGORY, parse_item_text
from src.poetore.poe2.trade import build_search_query, poe2_trade_filters
from src.poetore.poe2.fixture_loader import load_real_copy_rows
from src.poetore.trade import unresolved_modifier_warnings


FIXTURES = Path(__file__).parent / "fixtures" / "poe2" / "minimal_items.json"
PHASE6_FIXTURES = Path(__file__).parent / "fixtures" / "poe2" / "phase6_special_items_ja.json"
AMBIGUOUS_BASE_FIXTURES = (
    Path(__file__).parent / "fixtures" / "poe2" / "ambiguous_bases_bilingual.json"
)
REAL_COPY_FIXTURES = Path(__file__).parent / "fixtures" / "poe2" / "real_copy_bilingual.csv"
VAAL_SIPHONER_FIXTURE = Path(__file__).parent / "fixtures" / "poe2" / "vaal_siphoner_ja.txt"
DOUBLE_CORRUPTED_GEM_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "whirling_assault_double_corrupted_ja.txt"
)
CONSTRICTING_COMMAND_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "constricting_command_ja.txt"
)
SKYSLIVER_FIXTURE = Path(__file__).parent / "fixtures" / "poe2" / "skysliver_ja.txt"
PILLAR_CORRUPT_ENHANCEMENT_FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "poe2"
    / "pillar_corrupt_enhancement_attack_speed_ja.txt"
)
PORTENT_AMULET_BLINK_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "rare_portent_amulet_blink_ja.txt"
)
INGENUITY_SIGNED_CHARGES_FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "poe2"
    / "ingenuity_signed_charm_charges_ja.txt"
)
SPECTRAL_KRIS_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "rare_spectral_kris_ja.txt"
)
NULL_TRAP_FIXTURE = Path(__file__).parent / "fixtures" / "poe2" / "null_trap_ja.txt"
BONEMELD_FIXTURE = Path(__file__).parent / "fixtures" / "poe2" / "bonemeld_ja.txt"
AEGIS_AURORA_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "aegis_aurora_ja.txt"
)
CAGED_MAMMOTH_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "caged_mammoth_ja.txt"
)
PALE_SOVEREIGNS_DEMAND_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "pale_sovereigns_demand_ja.txt"
)
ORNATE_LONGSWORD_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "rare_ornate_longsword_ja.txt"
)
UNIQUE_REVIEWED = json.loads(
    (Path(__file__).parents[1] / "scripts" / "poetore-poe2-unique-reviewed-overrides.json")
    .read_text(encoding="utf-8")
)
REVIEWED_UNIQUE_CASES = tuple(
    row for row in UNIQUE_REVIEWED["audited_unique_pairs"]
    if row["decision"] in {"ADOPT_IDENTITY", "REVIEW_BASE_CATEGORY"}
)
UNIQUE_BASE_CLASS = {
    "Amulet": "Amulets", "Belt": "Belts", "Body Armour": "Body Armours",
    "Boots": "Boots", "Bow": "Bows", "Buckler": "Bucklers",
    "Crossbow": "Crossbows", "Dagger": "Daggers", "Gloves": "Gloves",
    "Helmet": "Helmets", "Jewel": "Jewels", "One Hand Sword": "One Hand Swords",
    "Quiver": "Quivers", "Ring": "Rings", "Sceptre": "Sceptres",
    "Shield": "Shields", "Targe": "Targes", "CrestShield": "Crest Shields",
    "Spear": "Spears", "Staff": "Staves",
    "Two Hand Sword": "Two Hand Swords", "Wand": "Wands",
    "Warstaff": "Quarterstaves",
}

KEEPER_OF_THE_ARC_JA = """アイテムクラス: 兜
レアリティ: ユニーク
弧の守りて
スピリットボーンの冠
--------
アーマー: 476 (augmented)
エナジーシールド: 138 (augmented)
--------
装備条件：レベル 62, 36 筋力, 36 知性
--------
アイテムレベル: 81
--------
{ ユニークモッド — アーマー, エナジーシールド }
アーマーおよびエナジーシールドが272(240-340)%増加する
{ ユニークモッド }
5秒ごとに変化する:
ヒットから受けるダメージが40%低下する
受ける継続ダメージが40%低下する
{ ユニークモッド — ライフ }
毎秒17.8(15-25)のライフを自動回復する
{ ユニークモッド — マナ }
マナ自動回復レートが24(15-25)%増加する
--------
カルグールの神官たちは証明できぬ約束ではなく、
数字や計算により信仰心を集める。
"""


def test_japanese_vaal_siphoner_builds_currency_search_query():
    item = parse_item_text(VAAL_SIPHONER_FIXTURE.read_text(encoding="utf-8"))
    payload = build_search_query(item)

    assert item.category == "currency"
    assert item.rarity == "currency"
    assert item.name == "Vaal Siphoner"
    assert item.base_type == "Vaal Siphoner"
    assert payload["query"]["type"] == "Vaal Siphoner"
    assert payload["query"]["filters"]["type_filters"]["filters"]["category"] == {
        "option": "currency",
    }


def test_japanese_caged_mammoth_resolves_unique_identity_and_all_mods():
    item = parse_item_text(CAGED_MAMMOTH_FIXTURE.read_text(encoding="utf-8"))
    filters = poe2_trade_filters(item)
    query = build_search_query(item, stat_filters=filters)["query"]

    assert (item.name, item.base_type, item.category) == (
        "Caged Mammoth", "Titan Mitts", "gloves",
    )
    assert len(item.modifiers) == 6
    assert unresolved_modifier_warnings(item, filters) == ()
    assert query["name"] == "Caged Mammoth"
    assert query["type"] == "Titan Mitts"
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "armour.gloves",
    }


def test_japanese_pale_sovereigns_demand_resolves_all_affinity_mods():
    item = parse_item_text(
        PALE_SOVEREIGNS_DEMAND_FIXTURE.read_text(encoding="utf-8")
    )
    filters = poe2_trade_filters(item)
    selected = tuple(replace(row, enabled=True) for row in filters)
    query = build_search_query(item, stat_filters=selected)["query"]
    expected = {
        "explicit.stat_1867001943|7",
        "explicit.stat_3850797892|52",
    }

    assert (item.name, item.base_type, item.category) == (
        "Pale Sovereign's Demand", "Diamond", "jewel",
    )
    assert {modifier.stat_id for modifier in item.modifiers} == expected
    assert unresolved_modifier_warnings(item, filters) == ()
    assert query["name"] == "Pale Sovereign's Demand"
    assert {
        row["id"]
        for group in query["stats"]
        for row in group["filters"]
    } == expected


@pytest.mark.parametrize(
    ("item_class", "base_name"),
    [("Two Hand Swords", "Montante"), ("両手剣", "マンタンテ")],
)
def test_v0165_montante_bilingual_identity_reaches_trade_query(
    item_class, base_name,
):
    item = parse_item_text(
        f"アイテムクラス: {item_class}\nレアリティ: レア\n試験用\n"
        f"{base_name}\n--------\nアイテムレベル: 70\n"
    )
    payload = build_search_query(item)

    assert (item.base_type, item.category) == ("Montante", "two_sword")
    assert payload["query"]["type"] == "Montante"
    assert payload["query"]["filters"]["type_filters"]["filters"]["category"] == {
        "option": "weapon.twosword",
    }


def test_reported_sable_edge_japanese_identity_reaches_trade_query():
    item = parse_item_text(
        "アイテムクラス: 両手剣\n"
        "レアリティ: ユニーク\n"
        "漆黒の刃\n"
        "強欲の刃\n"
        "--------\n"
        "アイテムレベル: 65\n"
    )
    payload = build_search_query(item)["query"]

    assert (item.name, item.base_type, item.category) == (
        "Sable Edge", "Covetous Blade", "two_sword",
    )
    assert payload["name"] == "Sable Edge"
    assert payload["type"] == "Covetous Blade"
    assert payload["filters"]["type_filters"]["filters"]["category"] == {
        "option": "weapon.twosword",
    }


@pytest.mark.parametrize(
    ("item_class", "ja_name", "ja_base", "name", "base", "category"),
    [
        ("短剣", "ベルムンドの災厄", "翼の短剣", "Belmund's Bane", "Winged Dagger", "dagger"),
        ("ライフフラスコ", "血の揺りかご", "貧血のフラスコ", "Cradle of Blood", "Anemic Flask", "life_flask"),
        ("手袋", "キルジョイ", "ルーンマスターのバックル付きのラップ", "Killjoy", "Runemastered Buckled Wraps", "gloves"),
        ("靴", "サンダーステップ", "ルーンマスターのスタッドブーツ", "Thunderstep", "Runemastered Studded Boots", "boots"),
        ("鎧", "ゼルフィのセラーペ", "ルーンマスターの苦痛のジャケット", "Zerphi's Serape", "Runemastered Torment Jacket", "body_armour"),
    ],
)
def test_current_official_unique_identities_reach_trade_query(
    item_class, ja_name, ja_base, name, base, category,
):
    item = parse_item_text(
        f"アイテムクラス: {item_class}\n"
        f"レアリティ: ユニーク\n{ja_name}\n{ja_base}\n"
        "--------\nアイテムレベル: 65\n"
    )
    payload = build_search_query(item)["query"]

    assert (item.name, item.base_type, item.category) == (name, base, category)
    assert payload["name"] == name
    assert payload["type"] == base


def test_v0165_hazard_and_herald_rune_stats_reach_trade_query():
    item = parse_item_text("""アイテムクラス: 鎧
レアリティ: レア
試験用
革のベスト
--------
ソケット: S S
--------
アイテムレベル: 70
--------
全てのハザードスキルジェムのレベル +1 (rune)
全てのヘラルドスキルジェムのレベル +1 (rune)
""")
    rows = poe2_trade_filters(item)
    expected = {"rune.stat_1078570138", "rune.stat_776287420"}

    assert {modifier.stat_id for modifier in item.modifiers} == expected
    assert expected <= {row.stat_id for row in rows}
    selected = tuple(
        replace(row, enabled=True) if row.stat_id in expected else row
        for row in rows
    )
    payload = build_search_query(item, stat_filters=selected)
    sent = {
        row["id"]
        for group in payload["query"]["stats"]
        for row in group["filters"]
    }
    assert expected <= sent


def test_japanese_double_corrupted_gem_preserves_corrupted_state():
    item = parse_item_text(DOUBLE_CORRUPTED_GEM_FIXTURE.read_text(encoding="utf-8"))

    assert item.category == "active_gem"
    assert item.base_type == "Whirling Assault"
    assert "corrupted" in item.flags
    assert not [modifier for modifier in item.modifiers if not modifier.ref]


def test_jewel_scoped_stat_match_does_not_replace_general_item_stat():
    text = "敵を倒した時にマナの1%を回復する"

    jewel = resolve_stat_line_candidates(
        text, "explicit", item_category="jewel",
    )
    general = resolve_stat_line_candidates(
        text, "explicit", item_category="ring",
    )

    assert jewel[0][0]["id"] == "explicit.stat_1604736568"
    assert general[0][0]["id"] == "explicit.stat_1030153674"


def test_constricting_command_resolves_fewer_surrounded_enemies_as_negative_stat():
    item = parse_item_text(CONSTRICTING_COMMAND_FIXTURE.read_text(encoding="utf-8"))

    surrounded = next(
        modifier for modifier in item.modifiers
        if modifier.stat_id == "explicit.stat_2267564181"
    )
    assert item.name == "Constricting Command"
    assert surrounded.values == (-3.0,)
    assert surrounded.better == -1
    assert (surrounded.roll_min, surrounded.roll_max) == (-4.0, -2.0)
    assert not [modifier for modifier in item.modifiers if not modifier.stat_id]

    row = next(
        row for row in poe2_trade_filters(item)
        if row.stat_id == "explicit.stat_2267564181"
    )
    assert row.enabled
    assert row.min_value is None
    assert row.max_value == -3.0


def test_keeper_of_the_arc_resolves_alternating_multiline_stat():
    item = parse_item_text(KEEPER_OF_THE_ARC_JA)

    alternating = next(
        modifier for modifier in item.modifiers
        if modifier.stat_id == "explicit.stat_258955603"
    )
    assert alternating.text == (
        "5秒ごとに変化する:\n"
        "ヒットから受けるダメージが40%低下する\n"
        "受ける継続ダメージが40%低下する"
    )
    assert alternating.values == (-40.0, -40.0)
    assert not [modifier for modifier in item.modifiers if not modifier.stat_id]


def _fixtures():
    return json.loads(FIXTURES.read_text(encoding="utf-8"))["fixtures"]


def _phase6_fixtures():
    return json.loads(PHASE6_FIXTURES.read_text(encoding="utf-8"))["fixtures"]


def _ambiguous_base_fixtures():
    return json.loads(AMBIGUOUS_BASE_FIXTURES.read_text(encoding="utf-8"))["fixtures"]


def _real_copy_fixtures():
    return load_real_copy_rows(REAL_COPY_FIXTURES)


def _real_copy(fixture_id):
    return next(row for row in _real_copy_fixtures() if row["fixture_id"] == fixture_id)


def test_real_copy_fixture_file_references_are_resolved_and_sandboxed(tmp_path):
    fixture = tmp_path / "copy.txt"
    fixture.write_text("Item Class: Belts\nRarity: Unique\nMageblood\nUtility Belt\n", encoding="utf-8")
    csv_source = tmp_path / "fixtures.csv"
    csv_source.write_text(
        "fixture_id,日本語設定の詳細コピー全文,英語設定の詳細コピー全文\n"
        "FX,@copy.txt,@copy.txt\n", encoding="utf-8",
    )
    rows = load_real_copy_rows(csv_source)
    assert rows[0]["日本語設定の詳細コピー全文"].startswith("Item Class: Belts")
    csv_source.write_text(
        "fixture_id,日本語設定の詳細コピー全文,英語設定の詳細コピー全文\n"
        "FX,@../outside.txt,@copy.txt\n", encoding="utf-8",
    )
    with pytest.raises(ValueError, match="不正なfixture参照"):
        load_real_copy_rows(csv_source)


def test_new_user_captured_special_pairs_preserve_state_stats_and_values():
    fixtures = {row["fixture_id"]: row for row in _real_copy_fixtures()}
    expected = {
        "FX019": ("Anvil Maul", {"crafted", "desecrated", "sanctified"}, {
            "implicit.stat_1503146834", "explicit.stat_9187492", "explicit.stat_53386210",
        }),
        "FX024": ("Ornate Ringmail", {"mirrored"}, {"explicit.stat_3032590688"}),
        "FX026": ("Utility Belt", set(), {
            "implicit.stat_1416292992", "explicit.stat_264262054|3",
            "explicit.stat_264262054|11", "explicit.stat_264262054|4",
            "explicit.stat_264262054|8",
        }),
        "FX027": ("Time-Lost Diamond", {"corrupted"}, {
            "explicit.stat_2948688907", "explicit.stat_2217513089",
        }),
        "FX028": ("Gold Ring", set(), {
            "explicit.stat_3372524247", "explicit.stat_4220027924",
            "explicit.stat_1671376347",
        }),
    }
    for fixture_id, (base_type, flags, expected_ids) in expected.items():
        parsed = [parse_item_text(fixtures[fixture_id][column]) for column in (
            "日本語設定の詳細コピー全文", "英語設定の詳細コピー全文",
        )]
        assert all(item.base_type == base_type for item in parsed)
        assert [set(item.flags) for item in parsed] == [flags, flags]
        assert all(not [modifier for modifier in item.modifiers if not modifier.ref] for item in parsed)
        filter_ids = [
            {row.stat_id for row in poe2_trade_filters(item)} for item in parsed
        ]
        assert expected_ids <= filter_ids[0] == filter_ids[1]

    sanctified = parse_item_text(fixtures["FX019"]["日本語設定の詳細コピー全文"])
    sanctified_rows = {row.stat_id: row for row in poe2_trade_filters(sanctified)}
    assert sanctified_rows["explicit.stat_709508406"].read_value == 118.5
    assert sanctified_rows["explicit.stat_9187492"].read_value == 4
    assert "property.state.sanctified" not in sanctified_rows

    ventor = parse_item_text(fixtures["FX028"]["英語設定の詳細コピー全文"])
    ventor_rows = {row.stat_id: row for row in poe2_trade_filters(ventor)}
    assert [ventor_rows[stat_id].read_value for stat_id in (
        "explicit.stat_3372524247", "explicit.stat_4220027924",
        "explicit.stat_1671376347",
    )] == [-22, -21, -2]

    for fixture_id, state in (
        ("FX019", "sanctified"),
        ("FX024", "mirrored"),
        ("FX027", "corrupted"),
    ):
        item = parse_item_text(fixtures[fixture_id]["日本語設定の詳細コピー全文"])
        rows = poe2_trade_filters(item)
        assert all(row.stat_id != f"property.state.{state}" for row in rows)


@pytest.mark.parametrize(
    "fixture",
    tuple(
        row for row in _real_copy_fixtures()
        if row["日本語設定の詳細コピー全文"].strip()
        and not row["日本語設定の詳細コピー全文"].startswith("ちょっと一旦保留")
        and row["fixture_id"] != "FX008"
    ),
    ids=lambda row: row["fixture_id"],
)
def test_user_captured_real_copy_pairs_resolve_to_same_identity(fixture):
    ja = parse_item_text(fixture["日本語設定の詳細コピー全文"])
    en = parse_item_text(fixture["英語設定の詳細コピー全文"])
    assert (ja.base_type, ja.category, ja.rarity) == (en.base_type, en.category, en.rarity)


def test_meta_gem_without_item_class_uses_metadata_identity_like_ee2():
    fixture = _real_copy("FX007")
    for language in ("日本語設定の詳細コピー全文", "英語設定の詳細コピー全文"):
        item = parse_item_text(fixture[language])
        assert (item.base_type, item.category, item.modifiers) == ("Blasphemy", "meta_gem", ())
        without_meta = fixture[language].replace("メタ", "永続").replace("Meta", "Persistent")
        without_meta_item = parse_item_text(without_meta)
        assert (without_meta_item.base_type, without_meta_item.category) == (
            "Blasphemy", "meta_gem",
        )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("ブラスファミー\n--------\nメタ", "rarity未取得"),
        ("レアリティ: 未知\nブラスファミー", "rarity未対応: 未知"),
        ("レアリティ: ジェム\n--------\nメタ", "identity未取得"),
        ("レアリティ: レア\nテスト品", "item class未取得"),
        (
            "レアリティ: ジェム\nアーク\n--------\nスペル, メタ",
            "identity種別不一致",
        ),
    ],
)
def test_poe2_header_parse_errors_identify_the_missing_stage(text, message):
    with pytest.raises(Poe2ItemParseError, match=message):
        parse_item_text(text)


def test_gem_prose_is_not_reported_as_unresolved_item_modifiers():
    for fixture_id in ("FX005", "FX006", "FX007"):
        fixture = _real_copy(fixture_id)
        assert parse_item_text(fixture["日本語設定の詳細コピー全文"]).modifiers == ()
        assert parse_item_text(fixture["英語設定の詳細コピー全文"]).modifiers == ()


@pytest.mark.parametrize("name", (
    "高貴なオーブ", "高貴なオーブ (上級)", "高貴なオーブ (完全)",
    "宝飾職人のオーブ (見習い)", "宝飾職人のオーブ (上級)",
    "宝飾職人のオーブ (完全)", "カオスオーブ", "カオスオーブ (上級)",
    "カオスオーブ (完全)", "王者のオーブ", "王者のオーブ (上級)",
    "王者のオーブ (完全)",
))
def test_currency_description_prose_is_not_reported_as_unresolved_modifiers(name):
    item = parse_item_text(
        "アイテムクラス: スタック可能カレンシー\n"
        "レアリティ: カレンシー\n"
        f"{name}\n"
        "--------\n"
        "スタック数: 2,152/20\n"
        "--------\n"
        "レアアイテムを1個の新しいランダムなモッドで強化する。\n"
        "--------\n"
        "このアイテムを右クリックした後、レアアイテムをクリックして使用する。"
        "レアアイテムは最大で6個のランダムなモッドを持つことができる。\n"
    )

    assert item.category == "currency"
    assert item.modifiers == ()


def test_charm_properties_and_searchable_mods_resolve_equally_in_both_languages():
    charm = _real_copy("FX009")
    charm_items = [parse_item_text(charm[key]) for key in (
        "日本語設定の詳細コピー全文", "英語設定の詳細コピー全文",
    )]
    assert [len(item.modifiers) for item in charm_items] == [2, 2]
    assert all(any(mod.stat_id == "implicit.stat_1691862754" for mod in item.modifiers) for item in charm_items)
    assert all(any(
        mod.stat_id == "explicit.stat_388617051" and mod.values == (-20.0,)
        for mod in item.modifiers
    ) for item in charm_items)
    assert all(item.properties["持続時間"] == "3" for item in charm_items)
    assert all(item.properties["使用チャージ"] == "32" for item in charm_items)
    assert all(item.properties["最大チャージ"] == "40" for item in charm_items)
    assert all(item.properties["現在チャージ"] == "0" for item in charm_items)
    assert all(item.properties["効果"] for item in charm_items)
    for item in charm_items:
        payload = build_search_query(item, stat_filters=poe2_trade_filters(item))
        sent_ids = {
            row["id"]
            for group in payload["query"]["stats"]
            for row in group["filters"]
        }
        assert sent_ids == {"implicit.stat_1691862754", "explicit.stat_388617051"}
        charge_filter = next(
            row
            for group in payload["query"]["stats"]
            for row in group["filters"]
            if row["id"] == "explicit.stat_388617051"
        )
        assert charge_filter["value"] == {"max": -20.0}


@pytest.mark.parametrize(
    ("duration_line", "expected"),
    [
        ("3.20 (augmented)秒間持続", "3.20"),
        ("Lasts 3.30 (augmented) Seconds", "3.30"),
    ],
)
def test_charm_augmented_duration_is_property_not_unresolved_modifier(
    duration_line, expected,
):
    item = parse_item_text(
        "アイテムクラス: チャーム\n"
        "レアリティ: ユニーク\n"
        "ベイラの苦悶\n"
        "消火のチャーム\n"
        "--------\n"
        f"{duration_line}\n"
        "使用時に40中30チャージを消費\n"
        "現在0チャージ\n"
        "発火への完全無効化を付与する\n"
        "--------\n"
        "アイテムレベル: 81\n"
    )
    assert item.properties["持続時間"] == expected
    assert item.modifiers == ()


def test_life_flask_properties_are_consumed_like_ee2_and_affixes_stay_searchable():
    text = (
        Path(__file__).parent / "fixtures" / "poe2" / "magic_life_flask_ja.txt"
    ).read_text(encoding="utf-8")
    items = [
        parse_item_text(text),
        parse_item_text(
            text.replace(
                "3秒間かけて1877 (augmented)のライフを回復",
                "Recovers 1877 (augmented) Life over 3 Seconds",
            ).replace(
                "使用時に75中10チャージを消費",
                "Consumes 10 of 75 Charges on use",
            ).replace("現在75チャージ", "Currently has 75 Charges")
        ),
    ]

    for item in items:
        assert (item.base_type, item.category, item.item_level) == (
            "Ultimate Life Flask", "life_flask", 78,
        )
        assert item.properties["回復量"] == "1877"
        assert item.properties["回復時間"] == "3"
        assert item.properties["使用チャージ"] == "10"
        assert item.properties["最大チャージ"] == "75"
        assert item.properties["現在チャージ"] == "75"
        assert len(item.modifiers) == 2
        assert all(modifier.stat_id for modifier in item.modifiers)
        assert {modifier.text for modifier in item.modifiers} == {
            "回復量が70(66-70)%増加する",
            "毎秒チャージを0.20獲得する",
        }


def test_unique_life_flask_augmented_properties_are_not_unresolved_modifiers():
    item = parse_item_text(
        "アイテムクラス: ライフフラスコ\n"
        "レアリティ: ユニーク\n"
        "好機\n"
        "究極のライフフラスコ\n"
        "--------\n"
        "5.30 (augmented)秒間かけて1978 (augmented)のライフを回復\n"
        "使用時に75中3 (augmented)チャージを消費\n"
        "現在0チャージ\n"
        "--------\n"
        "装備条件：レベル 60\n"
        "--------\n"
        "アイテムレベル: 84\n"
        "--------\n"
        "{ ユニークモッド — ライフ }\n"
        "未リザーブライフがフルになった時でも効果は取り除かれない\n"
        "{ ユニークモッド }\n"
        "手動で使用できなくなる — スケールできない値\n"
        "{ ユニークモッド }\n"
        "完璧なタイミングでスキルを放った時に使用される — スケールできない値\n"
        "{ ユニークモッド }\n"
        "効果中はスキルの完全なタイミングの幅が109(80-120)%長くなる\n"
        "{ ユニークモッド }\n"
        "回復量が115(100-150)%増加する\n"
        "{ ユニークモッド }\n"
        "回復レートが43(50-25)%減少する\n"
        "{ ユニークモッド }\n"
        "使用に必要なチャージ量が61(75-50)%減少する\n"
    )

    assert (item.name, item.base_type, item.category) == (
        "Opportunity", "Ultimate Life Flask", "life_flask",
    )
    assert item.properties["回復量"] == "1978"
    assert item.properties["回復時間"] == "5.30"
    assert item.properties["使用チャージ"] == "3"
    assert item.properties["最大チャージ"] == "75"
    assert item.properties["現在チャージ"] == "0"
    assert all("秒間かけて" not in modifier.text for modifier in item.modifiers)
    assert all("チャージを消費" not in modifier.text for modifier in item.modifiers)
    assert all(modifier.stat_id for modifier in item.modifiers)


def test_wombgift_hiveblood_cost_is_property_not_search_modifier_like_ee2():
    text = (
        Path(__file__).parent / "fixtures" / "poe2" / "signet_wombgift_ja.txt"
    ).read_text(encoding="utf-8")
    item = parse_item_text(text)

    assert (item.base_type, item.category, item.item_level) == (
        "Signet Wombgift", "wombgift", 80,
    )
    assert item.properties["必要ハイヴブラッド"] == "1023"
    assert item.modifiers == ()


def test_timelost_unscalable_suffixes_resolve_equally_in_both_languages():

    jewel = _real_copy("FX014")
    jewel_items = [parse_item_text(jewel[key]) for key in (
        "日本語設定の詳細コピー全文", "英語設定の詳細コピー全文",
    )]
    assert all(len(item.modifiers) == 5 for item in jewel_items)
    assert all(sum(not mod.stat_id for mod in item.modifiers) == 0 for item in jewel_items)
    assert all({"crafted", "desecrated"}.issubset(item.flags) for item in jewel_items)


@pytest.mark.parametrize("fixture_id", ("FX001", "FX003", "FX010", "FX022", "FX023"))
def test_real_copy_previously_unresolved_numeric_lines_are_resolved(fixture_id):
    fixture = _real_copy(fixture_id)
    for language in ("日本語設定の詳細コピー全文", "英語設定の詳細コピー全文"):
        item = parse_item_text(fixture[language])
        assert all(mod.stat_id for mod in item.modifiers), [
            mod.text for mod in item.modifiers if not mod.stat_id
        ]
    if fixture_id == "FX010":
        ja = parse_item_text(fixture["日本語設定の詳細コピー全文"])
        en = parse_item_text(fixture["英語設定の詳細コピー全文"])
        assert ja.properties["残り使用回数"] == en.properties["残り使用回数"] == "10"


def test_runemastered_and_unidentified_unique_are_preserved_as_distinct_states():
    runemastered = parse_item_text(_real_copy("FX022")["英語設定の詳細コピー全文"])
    assert "runemastered" in runemastered.flags
    assert "runeforged" not in runemastered.flags
    evasion = next(mod for mod in runemastered.modifiers if "Evasion Rating" in (mod.ref or ""))
    assert evasion.stat_id == "explicit.stat_124859000"

    unidentified = _real_copy("FX025")
    for language in ("日本語設定の詳細コピー全文", "英語設定の詳細コピー全文"):
        item = parse_item_text(unidentified[language])
        assert (item.name, item.base_type, item.category) == ("", "Nettle Talisman", "talisman")
        assert "unidentified" in item.flags


def test_japanese_unidentified_tier_state_is_parsed_with_its_tier():
    item = parse_item_text("""アイテムクラス: 弓
レアリティ: マジック
ウォーボウ
--------
物理ダメージ: 46-77
クリティカルヒット率: 5.00%
秒間アタック回数: 1.10
--------
装備条件：41 筋力, 153 (unmet) 器用さ
--------
アイテムレベル: 81
--------
{ 暗黙モッド }
品質の最大値 +20%
投射物の範囲が50%減少する
--------
未鑑定 (ティア2)""")

    assert item.base_type == "Warbow"
    assert "unidentified" in item.flags
    assert item.unidentified_tier == 2


def test_redbeak_low_life_unique_mods_resolve_to_current_official_stats():
    item = parse_item_text("""アイテムクラス: 片手剣
レアリティ: ユニーク
レッドビーク
ショートソード
--------
アイテムレベル: 41
--------
{ ユニークモッド — 物理 }
13(13-16)から24(21-24)の物理ダメージを追加する
{ ユニークモッド — クリティカル }
クリティカルヒット率 +5%
{ ユニークモッド — アタック, スピード }
アタックスピードが10%増加する
{ ユニークモッド }
過去20秒間に低ライフ状態になっていれば低ライフ状態であると見なされる
{ ユニークモッド — ダメージ }
低ライフ時にダメージが100%増加する""")

    by_id = {modifier.stat_id: modifier for modifier in item.modifiers}
    assert by_id["explicit.stat_2808883319"].values == (20.0,)
    assert by_id["explicit.stat_1513447578"].values == (100.0,)
    assert all(modifier.stat_id for modifier in item.modifiers)
    assert unresolved_modifier_warnings(item, poe2_trade_filters(item)) == ()


@pytest.mark.parametrize("fixture", _fixtures(), ids=lambda row: row["id"])
def test_parse_minimal_poe2_fixtures(fixture):
    item = parse_item_text(fixture["text"])
    expected = fixture["expected"]
    assert item.name == expected["name"]
    assert item.base_type == expected["base_type"]
    assert item.category == expected["category"]
    assert item.item_level == expected.get("item_level")
    assert TRADE_CATEGORY_BY_CATEGORY[item.category] == expected["trade_category"]


TRAP_BASES = (
    ("Basket Trap", "籠のトラップ"),
    ("Lead Trap", "鉛のトラップ"),
    ("Heavy Trap", "ヘビートラップ"),
    ("Medallion Trap", "メダリオントラップ"),
    ("Clockwork Trap", "ぜんまい仕掛けのトラップ"),
    ("Mechanised Trap", "メカナイズドトラップ"),
    ("Refined Trap", "洗練されたトラップ"),
    ("Masterwork Trap", "傑作のトラップ"),
    ("Clay Trap", "粘土のトラップ"),
    ("Clamping Trap", "締め付けのトラップ"),
    ("Jaw Trap", "ジョートラップ"),
    ("Urn Trap", "壺のトラップ"),
    ("Amphora Trap", "アンフォラトラップ"),
    ("Brazier Trap", "火鉢のトラップ"),
    ("Arsonist's Trap", "アーソニストトラップ"),
    ("Bladed Trap", "刃のトラップ"),
    ("Lethal Trap", "リーサルトラップ"),
    ("Spike Trap", "棘のトラップ"),
    ("Conduit Trap", "導管のトラップ"),
    ("Voltaic Trap", "ヴォルタイックトラップ"),
    ("Snare Trap", "罠のトラップ"),
    ("Hook Trap", "フックトラップ"),
)


@pytest.mark.parametrize(("english", "japanese"), TRAP_BASES)
def test_all_official_trap_bases_resolve_bilingually(english, japanese):
    for item_class, base in (("Traps", english), ("トラップ", japanese)):
        item = parse_item_text(
            f"アイテムクラス: {item_class}\nレアリティ: ノーマル\n{base}\n--------\n"
        )
        assert (item.base_type, item.category) == (english, "trap")
        assert TRADE_CATEGORY_BY_CATEGORY[item.category] == "weapon.trap"


def test_user_captured_rare_clockwork_trap_resolves_all_trade_stats():
    text = (
        Path(__file__).parent / "fixtures" / "poe2" / "rare_clockwork_trap_ja.txt"
    ).read_text(encoding="utf-8")
    item = parse_item_text(text)

    assert (item.base_type, item.category, item.item_level) == (
        "Clockwork Trap", "trap", 61,
    )
    assert len(item.modifiers) == 8
    assert all(modifier.stat_id for modifier in item.modifiers)
    assert any(
        modifier.stat_id == "implicit.stat_4001105802"
        for modifier in item.modifiers
    )


DAGGER_BASES = (
    ("Glass Shank", "ガラスの短剣"),
    ("Crone Knife", "老婆のナイフ"),
    ("Simple Dagger", "簡素な短剣"),
    ("Skinning Knife", "剥ぎ取りナイフ"),
    ("Moon Dagger", "月の短剣"),
    ("Engraved Knife", "彫刻のナイフ"),
    ("Obsidian Dagger", "黒曜石の短剣"),
    ("Bloodletting Dagger", "瀉血の短剣"),
    ("Mail Breaker", "メイルブレイカー"),
    ("Phantom Kris", "ファントムクリス"),
    ("Parrying Dagger", "受け流しの短剣"),
    ("Charged Dirk", "チャージダーク"),
    ("Cinquedea", "チンクエディア"),
    ("Hexed Blade", "呪詛の刃"),
    ("Honed Dagger", "研ぎ澄まされた短剣"),
    ("Crescent Dagger", "三日月の短剣"),
    ("Ornate Knife", "華美なナイフ"),
    ("Midnight Dirk", "ミッドナイトダーク"),
    ("Ritual Dagger", "儀式の短剣"),
    ("Plate Piercer", "鎧貫き"),
    ("Spectral Kris", "幽霊のクリス"),
    ("Storm Dagger", "ストームダガー"),
)


@pytest.mark.parametrize(("english", "japanese"), DAGGER_BASES)
def test_all_current_official_dagger_bases_resolve_bilingually(english, japanese):
    for item_class, base in (("Daggers", english), ("短剣", japanese)):
        item = parse_item_text(
            f"アイテムクラス: {item_class}\nレアリティ: ノーマル\n{base}\n--------\n"
        )
        assert (item.base_type, item.category) == (english, "dagger")
        assert TRADE_CATEGORY_BY_CATEGORY[item.category] == "weapon.dagger"


def test_user_captured_rare_spectral_kris_resolves_all_trade_stats():
    item = parse_item_text(SPECTRAL_KRIS_FIXTURE.read_text(encoding="utf-8"))

    assert (item.base_type, item.category, item.item_level) == (
        "Spectral Kris", "dagger", 76,
    )
    assert len(item.modifiers) == 8
    assert all(modifier.stat_id for modifier in item.modifiers)
    assert any(
        modifier.stat_id == "implicit.stat_1953405407"
        for modifier in item.modifiers
    )
    query = build_search_query(item, stat_filters=poe2_trade_filters(item))["query"]
    assert query["type"] == "Spectral Kris"
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "weapon.dagger",
    }


@pytest.mark.parametrize(
    ("line", "stat_id"),
    (
        ("奇襲ストライクはルナリスの加護を受ける", "implicit.stat_1353356489"),
        ("この武器による奇襲ヒットのダメージは幸運になる", "implicit.stat_3868391335"),
        ("この武器による奇襲ヒットは出血を付与する", "implicit.stat_1811733220"),
        ("Ambushing Hits with this weapon inflict Bleeding", "implicit.stat_1811733220"),
        (
            "この武器による奇襲ヒットはヒット時に与えたダメージの"
            "27(21-37)%と同量の穢れた血を付与する",
            "implicit.stat_435806025",
        ),
        (
            "Ambushing Hits with this Weapon inflict Corrupted Blood on Hit "
            "equal to 27(21-37)% of Damage dealt",
            "implicit.stat_435806025",
        ),
        (
            "与えたダメージの36(21-37)%と同量の穢れた血を付与する",
            "implicit.stat_435806025",
        ),
        ("この武器による奇襲ヒットは1500のアーマーを破壊する", "implicit.stat_1964837119"),
        ("ダークネスの最大数 +7(5-7)", "implicit.stat_1953405407"),
        ("この武器で付与した串刺しは帯電串刺しになる", "implicit.stat_1978912280"),
        ("ヒット時に串刺しを追加で1回取り出す", "implicit.stat_1540359657"),
    ),
)
def test_current_official_dagger_implicits_resolve_to_trade_ids(line, stat_id):
    candidates = resolve_stat_line_candidates(line, "implicit", item_category="dagger")
    assert any(row["id"] == stat_id for row, _values in candidates)


@pytest.mark.parametrize(
    "line",
    (
        "奇襲ヒットはダメージの31(30-50)%と同量の穢れた血を付与する",
        "Ambushing Hits inflict Corrupted Blood equal to 31(30-50)% of Damage",
    ),
)
@pytest.mark.parametrize(
    ("preferred_type", "stat_id"),
    (
        ("explicit", "explicit.stat_2530234429"),
        ("fractured", "fractured.stat_2530234429"),
    ),
)
def test_dagger_corrupting_explicit_detailed_copy_resolves_to_trade_id(
    line, preferred_type, stat_id,
):
    candidates = resolve_stat_line_candidates(
        line, preferred_type, item_category="dagger",
    )
    assert [(row["id"], values) for row, values in candidates] == [
        (stat_id, ()),
    ]


def test_short_corrupting_copy_is_not_guessed_without_dagger_modifier_context():
    line = "与えたダメージの36(21-37)%と同量の穢れた血を付与する"
    assert resolve_stat_line_candidates(line, "implicit") == ()
    assert resolve_stat_line_candidates(line, "explicit", item_category="dagger") == ()


def test_user_captured_dagger_corrupting_lines_resolve_without_metadata_warning():
    item = parse_item_text("""アイテムクラス: 短剣
レアリティ: レア
強風のエッジ
儀式の短剣
--------
物理ダメージ: 53-139 (augmented)
元素ダメージ: 63-106 (fire), 4-167 (lightning)
クリティカルヒット率: 16.00%
秒間アタック回数: 2.13 (augmented)
--------
装備条件：レベル 78, 100 器用さ, 80 知性
--------
アイテムレベル: 80
--------
{ 暗黙モッド }
この武器による奇襲ヒットはヒット時に
与えたダメージの36(21-37)%と同量の穢れた血を付与する
--------
{ プレフィックスモッド「感電する」 (ティア: 2) — ダメージ, 元素, 雷, アタック }
4(1-10)から167(157-196)の雷ダメージを追加する
{ プレフィックスモッド「暴虐な」 (ティア: 2) — ダメージ, 物理, アタック }
物理ダメージが163(155-169)%増加する
{ 冒涜 プレフィックスモッド「火葬する」 (ティア: 2) — ダメージ, 元素, 火, アタック }
63(62-85)から106(101-129)の火ダメージを追加する
{ フラクチャー サフィックスモッド 「血の」 (ティア: 1) }
奇襲ヒットはダメージの31(30-50)%と同量の穢れた血を付与する
{ サフィックスモッド 「吸血鬼の」 (ティア: 1) — ライフ, 物理, アタック }
物理ダメージの9.11(9-9.9)%をライフとしてリーチする
{ クラフト サフィックスモッド 「汚名の」 (ティア: 2) — アタック, スピード }
アタックスピードが25(23-25)%増加する
--------
フラクチャーアイテム
""")

    assert [(mod.kind, mod.stat_id) for mod in item.modifiers] == [
        ("implicit", "implicit.stat_435806025"),
        ("explicit", "explicit.stat_3336890334"),
        ("explicit", "explicit.stat_1509134228"),
        ("desecrated", "desecrated.stat_709508406"),
        ("fractured", "fractured.stat_2530234429"),
        ("explicit", "explicit.stat_55876295"),
        ("crafted", "crafted.stat_210067635"),
    ]
    filters = poe2_trade_filters(item)
    assert unresolved_modifier_warnings(item, filters) == ()
    enabled = tuple(replace(row, enabled=True) for row in filters)
    payload = build_search_query(item, stat_filters=enabled)["query"]
    assert {
        row["id"]
        for group in payload["stats"]
        for row in group["filters"]
    } >= {"implicit.stat_435806025", "explicit.stat_2530234429"}


@pytest.mark.parametrize(
    ("base", "line", "stat_id"),
    (
        ("三日月の短剣", "奇襲ストライクはルナリスの加護を受ける", "implicit.stat_1353356489"),
        ("華美なナイフ", "この武器による奇襲ヒットのダメージは幸運になる", "implicit.stat_3868391335"),
        ("ミッドナイトダーク", "この武器による奇襲ヒットは出血を付与する", "implicit.stat_1811733220"),
        (
            "儀式の短剣",
            "この武器による奇襲ヒットはヒット時に与えたダメージの"
            "27(21-37)%と同量の穢れた血を付与する",
            "implicit.stat_435806025",
        ),
        ("鎧貫き", "この武器による奇襲ヒットは1500(1500-2000)のアーマーを破壊する", "implicit.stat_1964837119"),
        ("幽霊のクリス", "ダークネスの最大数 +7(5-7)", "implicit.stat_1953405407"),
        ("ストームダガー", "この武器で付与した串刺しは帯電串刺しになる", "implicit.stat_1978912280"),
        ("チンクエディア", "ヒット時に串刺しを追加で1回取り出す", "implicit.stat_1540359657"),
    ),
)
def test_dagger_base_implicit_lines_resolve_in_full_item_copy(base, line, stat_id):
    item = parse_item_text(
        "アイテムクラス: 短剣\nレアリティ: ノーマル\n"
        f"{base}\n--------\n{{ 暗黙モッド }}\n{line}\n"
    )
    assert [(row.kind, row.stat_id) for row in item.modifiers] == [
        ("implicit", stat_id),
    ]


def test_bilingual_pairs_resolve_to_same_trade_identity():
    by_pair = {}
    for fixture in _fixtures():
        item = parse_item_text(fixture["text"])
        identity = (item.base_type, item.category, TRADE_CATEGORY_BY_CATEGORY[item.category])
        by_pair.setdefault(fixture["pair"], set()).add(identity)
    assert all(len(values) == 1 for values in by_pair.values())


@pytest.mark.parametrize("fixture", _ambiguous_base_fixtures(), ids=lambda row: row["id"])
@pytest.mark.parametrize("language", ("ja", "en"))
def test_user_captured_bilingual_ambiguous_bases_resolve_exactly(fixture, language):
    item = parse_item_text(fixture[language])
    assert item.base_type == fixture["expected_base_type"]
    assert item.category in {"body_armour", "boots", "gloves", "helmet"}


def test_ambiguous_localized_base_without_discriminator_is_not_guessed():
    text = (
        "アイテムクラス: 靴\nレアリティ: レア\nテスト品\n要塞のサバトン\n"
        "--------\nアイテムレベル: 80\n"
    )
    with pytest.raises(Poe2ItemParseError, match="base identity曖昧"):
        parse_item_text(text)


def test_ornate_longsword_uses_bejewelled_stat_to_resolve_localized_collision():
    item = parse_item_text(ORNATE_LONGSWORD_FIXTURE.read_text(encoding="utf-8"))

    assert item.base_type == "Ornate Longsword"
    assert item.category == "two_sword"
    assert [(row.kind, row.stat_id) for row in item.modifiers] == [
        ("implicit", "implicit.stat_3776010149"),
    ]
    query = build_search_query(item, stat_filters=poe2_trade_filters(item))["query"]
    assert query["type"] == "Ornate Longsword"


def test_flourished_longsword_uses_parry_stat_to_resolve_localized_collision():
    item = parse_item_text(
        "アイテムクラス: 両手剣\nレアリティ: ノーマル\n装飾のロングソード\n"
        "--------\nスキルを付与: パリィ\n"
    )

    assert item.base_type == "Flourished Longsword"
    assert [(row.kind, row.stat_id) for row in item.modifiers] == [
        ("skill", "skill.parry"),
    ]
    assert build_search_query(item)["query"]["type"] == "Flourished Longsword"


@pytest.mark.parametrize("fixture", _phase6_fixtures(), ids=lambda row: row["id"])
def test_phase6_special_categories_resolve_to_trade_identity(fixture):
    item = parse_item_text(fixture["text"])
    assert item.base_type == fixture["base_type"]
    assert item.category == fixture["category"]
    assert TRADE_CATEGORY_BY_CATEGORY[item.category] == fixture["trade_category"]
    if "name" in fixture:
        assert item.name == fixture["name"]


def test_phase6_relic_trial_and_timelost_properties_are_preserved():
    fixtures = {row["id"]: parse_item_text(row["text"]) for row in _phase6_fixtures()}
    relic = fixtures["sanctum_relic"]
    assert [(mod.kind, mod.stat_id, mod.values) for mod in relic.modifiers] == [
        ("sanctum", "sanctum.stat_4057192895", (5.0,)),
    ]
    assert fixtures["djinn_barya"].properties == {"エリアレベル": "80", "試練数": "3"}
    assert fixtures["inscribed_ultimatum"].properties["Ultimatum Hint"] == "Deadly"
    assert fixtures["timelost_jewel"].properties["半径"] == "大"
    assert fixtures["normal_tablet"].properties["残り使用回数"] == "10"


def test_magic_relic_prefix_and_suffix_use_sanctum_stat_namespace():
    item = parse_item_text("""アイテムクラス: レリック
レアリティ: マジック
補強された 浸漬の 壷のレリック
--------
アイテムレベル: 62
--------
{ プレフィックスモッド「補強された」 (ティア: 4) }
アーマー、回避力およびエナジーシールドが21(20-29)%増加する
{ サフィックスモッド 「浸漬の」 (ティア: 3) }
モンスターは7(7-8)%の確率で二倍の神聖な水をドロップする
--------
セケマの試練開始時にこのアイテムをレリックの祭壇に置く""")

    assert item.category == "relic"
    assert len(item.modifiers) == 2
    assert all(mod.kind == "sanctum" for mod in item.modifiers)
    assert all(mod.stat_id.startswith("sanctum.") for mod in item.modifiers)


def test_poe2_roll_ranges_are_averaged_and_only_safe_ranges_get_better_direction():
    spear = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "rare_spear_ja.txt").read_text(
            encoding="utf-8"
        )
    )
    flat = next(mod for mod in spear.modifiers if mod.stat_id == "explicit.stat_1940865751")
    assert (flat.roll_min, flat.roll_max, flat.better) == (28.5, 42.0, 1)

    assert [
        modifier.affix for modifier in spear.modifiers
        if modifier.kind == "explicit"
    ] == [
        "prefix", "prefix", "suffix",
    ]

    text = """アイテムクラス: ウェイストーン
レアリティ: マジック
減退する ウェイストーン (ティア15)
--------
アイテムレベル: 81
--------
{ サフィックスモッド }
モンスターがクリティカルヒットから受ける追加ダメージが28(26-30)%減少する
"""
    reduced = parse_item_text(text).modifiers[0]
    assert (reduced.roll_min, reduced.roll_max, reduced.better) == (26.0, 30.0, None)


def test_waystone_players_cooldown_recovery_reduction_uses_negated_trade_stat():
    item = parse_item_text("""アイテムクラス: ウェイストーン
レアリティ: レア
埋もれた方向
ウェイストーン (ティア15)
--------
アイテムレベル: 82
--------
{ サフィックスモッド 「疲労の」 (ティア: 1) }
全てのプレイヤーのクールダウン解消レートが27(30-25)%低下する
""")
    modifier = item.modifiers[0]
    assert modifier.stat_id == "explicit.stat_941368244"
    assert modifier.values == (-27.0,)
    assert (modifier.roll_min, modifier.roll_max, modifier.better) == (-30.0, -25.0, -1)
    filters = poe2_trade_filters(item)
    cooldown_filter = next(
        row for row in filters if row.stat_id == "explicit.stat_941368244"
    )
    assert not cooldown_filter.enabled
    enabled_filters = tuple(
        replace(row, enabled=True) if row is cooldown_filter else row
        for row in filters
    )
    payload = build_search_query(item, stat_filters=enabled_filters)
    sent = next(
        row
        for group in payload["query"]["stats"]
        for row in group["filters"]
        if row["id"] == "explicit.stat_941368244"
    )
    assert sent["value"] == {"max": -27.0}


def test_poe2_standalone_rune_line_counts_one_installed_augment():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "phase45_sceptre_ja.txt").read_text(
            encoding="utf-8"
        )
    )
    assert item.augment_count == 1


def test_two_identical_runes_collapsed_into_one_line_count_as_two_augments():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2"
         / "rare_body_armour_two_identical_runes_ja.txt").read_text(encoding="utf-8")
    )
    assert item.properties["ソケット"] == "S S"
    assert item.augment_count == 2
    augment = next(modifier for modifier in item.modifiers if modifier.kind == "augment")
    assert augment.stat_id == "rune.stat_3523867985"
    assert augment.values == (36.0,)


def test_different_augments_collapsed_into_one_section_count_separately(monkeypatch):
    monkeypatch.setattr(poe2_parser, "augment_entries", lambda: (
        {
            "ref_name": "First Rune",
            "effects": ({
                "categories": ["Body Armour"],
                "text": {"en": "# to maximum Life"},
                "values": [10],
                "trade_ids": ["rune.first"],
            },),
        },
        {
            "ref_name": "Second Rune",
            "effects": ({
                "categories": ["Body Armour"],
                "text": {"en": "# to maximum Mana"},
                "values": [20],
                "trade_ids": ["rune.second"],
            },),
        },
    ))
    modifiers = [
        ItemModifier("+10 to maximum Life", (10.0,), "augment", stat_id="rune.first"),
        ItemModifier("+20 to maximum Mana", (20.0,), "augment", stat_id="rune.second"),
    ]

    assert poe2_parser._aggregate_augment_count(modifiers, "body_armour", 2) == 2


def test_bonded_support_stats_do_not_consume_augment_sockets(monkeypatch):
    monkeypatch.setattr(poe2_parser, "augment_entries", lambda: ({
        "ref_name": "Bonded Helper",
        "effects": ({
            "categories": ["Body Armour"],
            "text": {"en": "Bonded: #% reduced Chill Duration on you"},
            "values": [20],
            "trade_ids": ["rune.stat_2174462855"],
        },),
    },))
    modifiers = [ItemModifier(
        "Bonded: 20% reduced Chill Duration on you", (20.0,), "augment",
        stat_id="rune.stat_2174462855",
    )]

    assert poe2_parser._aggregate_augment_count(modifiers, "body_armour", 2) == 0


def test_one_multi_stat_augment_counts_once(monkeypatch):
    monkeypatch.setattr(poe2_parser, "augment_entries", lambda: ({
        "ref_name": "Dual Rune",
        "effects": (
            {
                "categories": ["Body Armour"],
                "text": {"en": "# to maximum Life"},
                "values": [10],
                "trade_ids": ["rune.first"],
            },
            {
                "categories": ["Body Armour"],
                "text": {"en": "# to maximum Mana"},
                "values": [20],
                "trade_ids": ["rune.second"],
            },
        ),
    },))
    modifiers = [
        ItemModifier("+10 to maximum Life", (10.0,), "augment", stat_id="rune.first"),
        ItemModifier("+20 to maximum Mana", (20.0,), "augment", stat_id="rune.second"),
    ]

    assert poe2_parser._aggregate_augment_count(modifiers, "body_armour", 2) == 1


def test_augment_inference_stops_when_candidate_count_exceeds_eight(monkeypatch):
    entries = tuple({
        "ref_name": f"Candidate {index}",
        "effects": ({
            "categories": ["Body Armour"],
            "text": {"en": "# to maximum Life"},
            "values": [index],
            "trade_ids": [f"rune.{index}"],
        },),
    } for index in range(1, 10))
    monkeypatch.setattr(poe2_parser, "augment_entries", lambda: entries)
    modifiers = [
        ItemModifier(str(index), (float(index),), "augment", stat_id=f"rune.{index}")
        for index in range(1, 10)
    ]

    assert poe2_parser._aggregate_augment_count(modifiers, "body_armour", 9) == 0


def test_augment_inference_does_not_search_combinations_longer_than_six(monkeypatch):
    monkeypatch.setattr(poe2_parser, "augment_entries", lambda: ({
        "ref_name": "Repeatable Rune",
        "effects": ({
            "categories": ["Body Armour"],
            "text": {"en": "# to maximum Life"},
            "values": [1],
            "trade_ids": ["rune.life"],
        },),
    },))
    modifiers = [
        ItemModifier("+7 to maximum Life", (7.0,), "augment", stat_id="rune.life")
    ]

    assert poe2_parser._aggregate_augment_count(modifiers, "body_armour", 7) == 0


def test_real_multi_stat_augment_lines_in_one_section_count_once():
    item = parse_item_text("""Item Class: Boots
Rarity: Rare
Test Pace
Rawhide Boots
--------
Sockets: S S
--------
Item Level: 80
--------
20% increased Curse Duration (rune)
20% increased Poison Duration (rune)
""")

    assert item.augment_count == 1
    assert {modifier.stat_id for modifier in item.modifiers} == {
        "rune.stat_3824372849",
        "rune.stat_2011656677",
    }


def test_real_different_augment_lines_in_one_section_count_separately():
    item = parse_item_text("""Item Class: Body Armours
Rarity: Rare
Test Shelter
Leather Vest
--------
Sockets: S S
--------
Item Level: 80
--------
+45 to maximum Life (rune)
+14% to Fire Resistance (rune)
""")

    assert item.augment_count == 2
    assert {modifier.stat_id for modifier in item.modifiers} == {
        "rune.stat_3299347043",
        "rune.stat_3372524247",
    }


def test_poe2_standalone_rune_prefers_augment_stat_over_same_text_explicit():
    item = parse_item_text("""アイテムクラス: 靴
レアリティ: レア
巨大な靴底
ダガーフットシューズ
--------
ソケット: S
--------
アイテムレベル: 82
--------
プレイヤーのスピードは減速の影響を受けない (rune)
""")
    assert item.augment_count == 1
    assert len(item.modifiers) == 1
    modifier = item.modifiers[0]
    assert (modifier.kind, modifier.stat_id) == ("augment", "rune.stat_50721145")
    rows = poe2_trade_filters(item)
    assert [(row.kind, row.stat_id) for row in rows if row.stat_id.endswith("50721145")] == [
        ("augment", "rune.stat_50721145"),
    ]
    assert not next(row for row in rows if row.stat_id == "rune.stat_50721145").enabled
    payload = build_search_query(item, stat_filters=rows)
    sent_ids = {
        row["id"]
        for group in payload["query"]["stats"]
        for row in group["filters"]
    }
    assert "rune.stat_50721145" not in sent_ids
    assert "explicit.stat_50721145" not in sent_ids


def test_unknown_base_is_not_silently_guessed():
    with pytest.raises(Poe2ItemParseError, match="base identity未解決"):
        parse_item_text("Item Class: Bows\nRarity: Rare\nTest Name\nUnknown Bow\n")


@pytest.mark.parametrize(
    ("localized_base", "expected_base"),
    [
        ("監視者の弓", "Warden Bow"),
        ("ルーンフォージの監視者の弓", "Runeforged Warden Bow"),
    ],
)
def test_ironbound_resolves_both_legacy_and_runeforged_bases(
    localized_base, expected_base,
):
    item = parse_item_text(
        "アイテムクラス: 弓\nレアリティ: ユニーク\nアイアンバウンド\n"
        f"{localized_base}\n--------\nアイテムレベル: 80\n"
    )

    assert item.name == "Ironbound"
    assert item.base_type == expected_base


@pytest.mark.parametrize(
    ("item_class", "affixed_name", "expected_base", "expected_category"),
    [
        ("Focus", "Pulsing Antler Focus", "Antler Focus", "focus"),
        ("Two Hand Mace", "Reaver's Temple Maul of Stunning", "Temple Maul", "two_mace"),
        ("指輪", "火炎の アメジストの指輪", "Amethyst Ring", "ring"),
        ("鎧", "幻術の スリップストライクベスト", "Slipstrike Vest", "body_armour"),
    ],
)
def test_magic_items_extract_longest_category_matching_base_from_affixed_name(
    item_class, affixed_name, expected_base, expected_category,
):
    item = parse_item_text(
        f"アイテムクラス: {item_class}\n"
        f"レアリティ: マジック\n{affixed_name}\n--------\nアイテムレベル: 80\n"
    )

    assert item.base_type == expected_base
    assert item.category == expected_category
    assert affixed_name not in item.base_type


@pytest.mark.parametrize(
    ("item_class", "rare_name", "localized_base", "expected_base"),
    [
        ("スピア", "崇高なエッジ", "飛翔のスピア", "Soaring Spear"),
        ("鎧", "災いのカーテン", "スリップストライクベスト", "Slipstrike Vest"),
        ("指輪", "大渦の環", "アメジストの指輪", "Amethyst Ring"),
    ],
)
def test_rare_items_keep_generated_name_separate_from_exact_base_line(
    item_class, rare_name, localized_base, expected_base,
):
    item = parse_item_text(
        f"アイテムクラス: {item_class}\nレアリティ: レア\n"
        f"{rare_name}\n{localized_base}\n--------\nアイテムレベル: 80\n"
    )

    assert item.name == rare_name
    assert item.base_type == expected_base


def test_rare_properties_and_resolved_mod_are_kept_for_editable_trade_filters():
    text = (
        "Item Class: Bows\nRarity: Rare\nTest Name\nRider Bow\n--------\n"
        "Quality: +20%\nPhysical Damage: 12-34\n--------\nItem Level: 80\n--------\n"
        "123 to maximum Life\n999 unrecognised power\n"
    )
    item = parse_item_text(text)
    assert item.properties["Quality"] == "+20%"
    assert item.modifiers[0].stat_id == "explicit.stat_3299347043"
    assert item.modifiers[0].values == (123.0,)
    assert item.modifiers[1].stat_id is None
    assert item.modifiers[1].text == "999 unrecognised power"


def test_reported_japanese_mageblood_resolves_all_searchable_mods():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "mageblood_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    assert item.name == "Mageblood"
    assert item.base_type == "Utility Belt"
    assert item.category == "belt"
    assert item.properties["装備条件"] == "レベル 55"
    assert len(item.modifiers) == 7
    assert all(mod.stat_id for mod in item.modifiers)
    assert [mod.stat_id for mod in item.modifiers[2:6]] == [
        "explicit.stat_264262054|3", "explicit.stat_264262054|11",
        "explicit.stat_264262054|4", "explicit.stat_264262054|8",
    ]
    assert item.modifiers[1].values == (2.0,)
    assert item.modifiers[-1].values == (43.0,)


def test_reported_japanese_rare_gloves_resolve_chaos_and_desecrated_mods():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "rare_gloves_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    assert item.base_type == "Grand Bracers"
    assert item.category == "gloves"
    assert len(item.modifiers) == 7
    assert all(mod.stat_id for mod in item.modifiers)
    chaos = next(mod for mod in item.modifiers if mod.text.startswith("混沌耐性"))
    assert chaos.stat_id == "explicit.stat_2923486259"
    assert chaos.values == (15.0,)
    cold = next(mod for mod in item.modifiers if "冷気ダメージ" in mod.text)
    assert cold.stat_id.startswith("desecrated.")
    attack_speed = next(mod for mod in item.modifiers if "アタックスピード" in mod.text)
    assert attack_speed.stat_id == "explicit.stat_681332047"


def test_reported_japanese_rare_spear_keeps_quality_and_both_flat_damage_values():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "rare_spear_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    assert item.base_type == "Soaring Spear"
    assert item.category == "spear"
    assert item.properties["品質"] == "+20% (augmented)"
    flat = next(mod for mod in item.modifiers if "物理ダメージを追加" in mod.text)
    assert flat.stat_id == "explicit.stat_1940865751"
    assert flat.values == (25.0, 39.0)
    fractured = next(mod for mod in item.modifiers if "アタックスピードが28" in mod.text)
    assert fractured.kind == "fractured"
    assert fractured.tier == 1
    assert "fractured" in item.flags
    crafted_accuracy = next(mod for mod in item.modifiers if mod.text.startswith("命中力"))
    assert crafted_accuracy.tier is None
    assert crafted_accuracy.stat_id == "crafted.stat_803737631"
    crafted_speed = next(mod for mod in item.modifiers if "アタックスピードが8" in mod.text)
    assert crafted_speed.stat_id == "crafted.stat_210067635"


def test_reported_unique_skysliver_prefers_local_attack_speed():
    item = parse_item_text(SKYSLIVER_FIXTURE.read_text(encoding="utf-8"))
    attack_speed = next(mod for mod in item.modifiers if "アタックスピード" in mod.text)

    assert item.category == "spear"
    assert item.rarity == "unique"
    assert attack_speed.stat_id == "explicit.stat_210067635"
    assert attack_speed.values == (16.0,)


def test_reported_corrupt_enhancement_prefers_local_enchant_attack_speed():
    item = parse_item_text(
        PILLAR_CORRUPT_ENHANCEMENT_FIXTURE.read_text(encoding="utf-8")
    )
    attack_speed = next(
        mod
        for mod in item.modifiers
        if mod.text == "アタックスピードが7(6-8)%増加する"
    )

    assert item.name == "Pillar of the Caged God"
    assert item.base_type == "Long Quarterstaff"
    assert attack_speed.kind == "enchant"
    assert attack_speed.stat_id == "enchant.stat_210067635"
    assert attack_speed.values == (7.0,)
    assert (attack_speed.roll_min, attack_speed.roll_max) == (6.0, 8.0)
    trade_filter = next(
        row
        for row in poe2_trade_filters(item)
        if row.stat_id == "enchant.stat_210067635"
    )
    assert trade_filter.kind == "enchant"
    assert trade_filter.read_value == 7.0


def test_reported_ingenuity_resolves_negative_charges_used_roll():
    item = parse_item_text(
        INGENUITY_SIGNED_CHARGES_FIXTURE.read_text(encoding="utf-8")
    )
    charges_used = next(
        mod for mod in item.modifiers if "使用チャージ" in mod.text
    )

    assert item.name == "Ingenuity"
    assert charges_used.kind == "explicit"
    assert charges_used.stat_id == "explicit.stat_1570770415"
    assert charges_used.values == (-9.0,)
    assert (charges_used.roll_min, charges_used.roll_max) == (-10.0, 10.0)
    assert unresolved_modifier_warnings(item) == ()
    trade_filter = next(
        row
        for row in poe2_trade_filters(item)
        if row.stat_id == "explicit.stat_1570770415"
    )
    assert trade_filter.read_value == -9.0


@pytest.mark.parametrize(
    "line",
    (
        "チャームの使用チャージが9%増加する",
        "9% increased Charm Charges used",
    ),
)
def test_signed_charm_charges_used_increased_direction_maps_to_negative_trade_value(
    line,
):
    candidates = resolve_stat_line_candidates(line, "explicit")

    assert candidates[0][0]["id"] == "explicit.stat_1570770415"
    assert candidates[0][1] == (-9.0,)


def test_reported_portent_amulet_uses_trade_indexed_blink_stat():
    item = parse_item_text(PORTENT_AMULET_BLINK_FIXTURE.read_text(encoding="utf-8"))

    blink = next(modifier for modifier in item.modifiers if modifier.kind == "skill")
    assert (blink.stat_id, blink.values) == ("skill.blink_reservation", (19.0,))

    filters = poe2_trade_filters(item)
    skill_filters = [row for row in filters if row.kind == "skill"]
    assert len(skill_filters) == 1
    blink_filter = skill_filters[0]
    assert (blink_filter.stat_id, blink_filter.min_value, blink_filter.enabled) == (
        "skill.blink_reservation", 19.0, True,
    )

    payload = build_search_query(item, stat_filters=filters)["query"]
    sent_ids = {
        row["id"]
        for group in payload["stats"]
        for row in group["filters"]
    }
    assert "skill.blink_reservation" in sent_ids
    assert "skill.blink" not in sent_ids


def test_weapon_rune_prefers_local_attack_speed():
    item = parse_item_text("""アイテムクラス: クォータースタッフ
レアリティ: レア
試験用の柱
ロングクォータースタッフ
--------
ソケット: S
--------
アイテムレベル: 81
--------
アタックスピードが7%増加する (rune)
""")
    attack_speed = item.modifiers[0]

    assert attack_speed.kind == "augment"
    assert attack_speed.stat_id == "rune.stat_210067635"
    assert attack_speed.values == (7.0,)


def test_weapon_implicit_prefers_local_culling_strike():
    item = parse_item_text("""アイテムクラス: クォータースタッフ
レアリティ: ノーマル
ロングクォータースタッフ
--------
{ 暗黙モッド }
カリングストライク
""")
    culling_strike = item.modifiers[0]

    assert culling_strike.kind == "implicit"
    assert culling_strike.stat_id == "implicit.stat_1574531783"


def test_every_bundled_local_stat_type_enables_local_scope_matching():
    local_types = {
        str(entry.get("type"))
        for entry in stat_entries()
        if str((entry.get("text") or {}).get("en", "")).endswith(" (Local)")
    }

    assert local_types <= poe2_parser._LOCAL_STAT_LINE_KINDS


@pytest.mark.parametrize("category", sorted(poe2_parser._WEAPON_LOCAL_AFFIX_CATEGORIES))
def test_every_weapon_category_prefers_local_attack_properties(category):
    global_entry = {
        "id": "explicit.stat_681332047",
        "text": {"en": "#% increased Attack Speed"},
    }
    local_entry = {
        "id": "explicit.stat_210067635",
        "text": {"en": "#% increased Attack Speed (Local)"},
    }

    selected, values = poe2_parser._select_scoped_stat_candidate(
        ((global_entry, (16.0,)), (local_entry, (16.0,))),
        category,
        "explicit",
    )

    assert selected["id"] == "explicit.stat_210067635"
    assert values == (16.0,)


def test_audited_crossbow_accuracy_keeps_local_scope_when_both_ids_have_results():
    fixture = _real_copy("FX001")
    for language in ("日本語設定の詳細コピー全文", "英語設定の詳細コピー全文"):
        item = parse_item_text(fixture[language])
        accuracy = next(
            mod for mod in item.modifiers if "命中" in mod.text or "Accuracy" in mod.text
        )
        assert accuracy.stat_id == "explicit.stat_691932474"


@pytest.mark.parametrize(
    "text",
    (
        """アイテムクラス: 手袋
レアリティ: ノーマル
規格外の 磨かれた弓籠手
--------
回避力: 170
--------
装備条件：レベル 80, 101 器用さ
--------
ソケット: S S
--------
アイテムレベル: 82""",
        """Item Class: Gloves
Rarity: Normal
Exceptional Polished Bracers
--------
Evasion Rating: 170
--------
Requires: Level 80, 101 Dex
--------
Sockets: S S
--------
Item Level: 82""",
    ),
)
def test_reported_exceptional_normal_base_is_normalized_for_trade2(text):
    item = parse_item_text(text)
    assert item.rarity == "normal"
    assert item.category == "gloves"
    assert item.base_type == "Polished Bracers"
    assert item.item_level == 82
    assert "exceptional" in item.flags

    filters = poe2_trade_filters(item)
    augment_sockets = next(
        row for row in filters if row.stat_id == "property.augment_sockets"
    )
    assert augment_sockets.enabled
    assert augment_sockets.min_value == 2

    query = build_search_query(item, stat_filters=filters)["query"]
    assert query["type"] == "Polished Bracers"
    assert query["filters"]["type_filters"]["filters"]["rarity"]["option"] == "normal"
    assert query["filters"]["equipment_filters"]["filters"]["rune_sockets"] == {
        "min": 2,
    }


@pytest.mark.parametrize(
    ("base_type", "needle", "expected_id"),
    (
        ("Swathed Cap", "Accuracy", "explicit.stat_803737631"),
        ("Runeforged Swathed Cap", "Accuracy", "explicit.stat_803737631"),
        ("Runemastered Fine Bracers", "Evasion Rating", "explicit.stat_124859000"),
        ("Runemastered Spined Bracers", "Evasion Rating", "explicit.stat_124859000"),
    ),
)
def test_audited_ambiguous_base_stats_use_confirmed_scope(base_type, needle, expected_id):
    fixture = next(
        row for row in _ambiguous_base_fixtures()
        if row["expected_base_type"] == base_type
    )
    for language in ("ja", "en"):
        item = parse_item_text(fixture[language])
        matching = [
            mod for mod in item.modifiers
            if needle in (mod.ref or "") and mod.stat_id in {
                "explicit.stat_803737631", "explicit.stat_691932474",
                "explicit.stat_124859000", "explicit.stat_2106365538",
            }
        ]
        assert matching and all(mod.stat_id == expected_id for mod in matching)


def test_reported_japanese_rare_body_armour_prefers_local_evasion_stats():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "rare_body_armour_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    increased = [mod for mod in item.modifiers if mod.text.startswith("回避力が")]
    assert [(mod.stat_id, mod.values) for mod in increased] == [
        ("explicit.stat_124859000", (105.0,)),
        ("explicit.stat_124859000", (40.0,)),
    ]
    assert all(not mod.stat_ids for mod in increased)
    deflection = next(mod for mod in item.modifiers if "受け流し力" in mod.text)
    assert deflection.stat_id == "explicit.stat_3033371881"
    assert deflection.values == (17.0,)
    assert {"augment", "desecrated", "crafted", "corrupted"} <= set(item.flags)


def test_elemental_damage_recouped_as_life_is_not_reported_unresolved():
    fixture = Path(__file__).parent / "fixtures" / "poe2" / "rare_body_armour_ja.txt"
    text = fixture.read_text(encoding="utf-8").replace(
        "--------\nコラプト状態",
        "{ サフィックスモッド — 元素, ライフ }\n"
        "受けた元素ダメージの16(15-20)%をライフとして回収する\n"
        "--------\nコラプト状態",
    )

    item = parse_item_text(text)
    modifier = next(
        mod for mod in item.modifiers
        if mod.stat_id == "explicit.stat_3348123876"
    )

    assert modifier.values == (16.0,)
    assert unresolved_modifier_warnings(item, poe2_trade_filters(item)) == ()


def test_sanctified_affix_name_does_not_mark_plain_item_as_sanctified():
    text = (
        Path(__file__).parent
        / "fixtures"
        / "poe2"
        / "sanctified_affix_name_body_armour_ja.txt"
    ).read_text(encoding="utf-8")

    item = parse_item_text(text)

    assert "sanctified" not in item.flags
    sanctified_affix = next(
        mod for mod in item.modifiers if mod.text.startswith("アーマー +119")
    )
    assert sanctified_affix.kind == "explicit"
    assert sanctified_affix.affix == "prefix"


def test_phase45_sceptre_parses_spirit_augment_sockets_and_sanctified_state():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "phase45_sceptre_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    assert item.category == "sceptre"
    assert item.properties["スピリット"] == "100"
    assert item.properties["ソケット"] == "S S"
    assert {"augment", "sanctified"} <= set(item.flags)
    augment = next(mod for mod in item.modifiers if mod.kind == "augment")
    assert augment.stat_id and augment.stat_id.startswith("rune.")


def test_phase45_waystone_parses_all_dedicated_properties():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "phase45_waystone_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    assert item.category == "waystone"
    assert item.base_type == "Waystone (Tier 15)"
    assert item.properties["ウェイストーンティア"] == "15"
    assert item.properties["復活が利用可能"] == "3"
    assert item.properties["モンスターパックサイズ"] == "+42%"


def test_reported_magic_waystone_extracts_affixed_base_and_resolves_all_mods():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "magic_waystone_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    assert item.rarity == "magic"
    assert item.category == "waystone"
    assert item.base_type == "Waystone (Tier 15)"
    assert item.properties["復活が利用可能"] == "4 (augmented)"
    assert item.properties["パックサイズ"] == "+16% (augmented)"
    assert item.properties["ウェイストーンドロップ確率"] == "+30% (augmented)"
    assert [(mod.stat_id, mod.values) for mod in item.modifiers] == [
        ("explicit.stat_2753083623", (224.0,)),
        ("explicit.stat_57326096", (25.0,)),
        ("explicit.stat_3477720557", ()),
    ]
    assert all(mod.confidence == 1.0 for mod in item.modifiers)


def test_reported_rare_waystone_keeps_affix_name_separate_from_trade_base():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "rare_waystone_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)

    assert item.rarity == "rare"
    assert item.category == "waystone"
    assert item.name == "先祖の突撃"
    assert item.base_type == "Waystone (Tier 15)"


def test_reported_waystone_keeps_item_rarity_as_searchable_property():
    item = parse_item_text("""アイテムクラス: ウェイストーン
レアリティ: レア
恐るべき辺境
ウェイストーン (ティア3)
--------
復活が利用可能: 2 (augmented)
アイテムレアリティ: +29% (augmented)
モンスターレアリティ: +18% (augmented)
ウェイストーンドロップ確率: +55% (augmented)
--------
アイテムレベル: 70
""")

    assert item.properties["アイテムレアリティ"] == "+29% (augmented)"


def test_reported_breach_tablet_resolves_uses_and_variable_rare_monster_line():
    item = parse_item_text("""アイテムクラス: 石板
レアリティ: レア
虚無に触れられし命令
ブリーチの石板
--------
アイテムレベル: 80
--------
{ 暗黙モッド }
マップに異世界からのブリーチを追加する
残り使用可能回数 10回
--------
{ サフィックスモッド 「侵略の」 (ティア: 1) }
マップの不安定なブリーチは安定化した後レアモンスターが追加で3(1-3)体スポーンする
""")

    assert item.properties["残り使用回数"] == "10"
    assert [(mod.stat_id, mod.values, mod.confidence) for mod in item.modifiers] == [
        ("explicit.stat_3762913035", (), 1.0),
    ]


def test_reported_ritual_tablet_resolves_variable_additional_rerolls():
    item = parse_item_text("""アイテムクラス: 石板
レアリティ: レア
神話の扇動
リチュアルの石板
--------
アイテムレベル: 80
--------
{ 暗黙モッド }
マップにリチュアルの祭壇を追加する
残り使用回数 10回
--------
{ プレフィックスモッド「高い」 (ティア: 1) }
マップでの獲得経験値が18(12-18)%増加する
{ プレフィックスモッド「溢れる」 (ティア: 1) }
マップのモンスターレアリティが20(15-20)%増加する
{ サフィックスモッド 「教義の」 (ティア: 1) }
マップのリチュアルの祭壇で恩寵のリロールでコストとして消費するトリビュートが28(30-20)%減少する
{ サフィックスモッド 「祈願の」 (ティア: 1) }
マップのリチュアルの祭壇は恩寵を追加で3(1-3)回リロールできる
--------
自身のマップデバイスで使用してマップにモッドを追加できる。""")

    rerolls = next(
        mod for mod in item.modifiers if mod.stat_id == "explicit.stat_120737942"
    )
    assert (rerolls.values, rerolls.roll_min, rerolls.roll_max) == (
        (3.0,), 1.0, 3.0,
    )
    assert (rerolls.affix, rerolls.tier) == ("suffix", 1)
    assert unresolved_modifier_warnings(item, poe2_trade_filters(item)) == ()


def test_phase45_runemastered_base_and_desecrated_state_are_not_collapsed():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "phase45_runemastered_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    assert item.base_type == "Runemastered Vaal Cuirass"
    assert {"runemastered", "desecrated", "fractured"} <= set(item.flags)
    assert "runeforged" not in item.flags
    desecrated = next(mod for mod in item.modifiers if mod.kind == "desecrated")
    assert desecrated.stat_id == "desecrated.stat_2923486259"


def test_japanese_enhancement_anointment_uses_enchant_trade_stat():
    item = parse_item_text("""アイテムクラス: アミュレット
レアリティ: レア
恐るべきスカラベ
前兆のアミュレット
--------
装備条件：レベル 64
--------
アイテムレベル: 82
--------
{ エンハンス }
ソーマタージー発生装置 を割り当てる — スケールできない値
--------
{ 暗黙モッド }
サフィックスモッド -1個
""")

    anointment = next(
        modifier for modifier in item.modifiers
        if modifier.stat_id == "enchant.stat_2954116742|56666"
    )
    assert anointment.kind == "enchant"
    assert anointment.stat_id == "enchant.stat_2954116742|56666"
    filters = poe2_trade_filters(item)
    trade_filter = next(
        row for row in filters
        if row.stat_id == "enchant.stat_2954116742|56666"
    )
    assert trade_filter.kind == "enchant"
    assert trade_filter.stat_id == "enchant.stat_2954116742|56666"


@pytest.mark.parametrize(
    "fixture",
    json.loads(
        (Path(__file__).parent / "fixtures" / "poe2" / "phase45_augment_items_ja.json").read_text(
            encoding="utf-8"
        )
    )["fixtures"],
    ids=lambda row: row["id"],
)
def test_phase45_standalone_rune_and_soul_core_categories(fixture):
    item = parse_item_text(fixture["text"])
    assert item.category == fixture["category"]
    assert item.base_type == fixture["base_type"]
    assert TRADE_CATEGORY_BY_CATEGORY[item.category] == fixture["trade_category"]


def test_phase45_gem_identity_and_socket_property():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "phase45_gem_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    assert item.rarity == "gem"
    assert item.base_type == "Arc"
    assert item.category == "active_gem"
    assert item.properties["ソケット"] == "S S"


def test_null_trap_resolves_from_reviewed_current_official_gem_identity():
    item = parse_item_text(NULL_TRAP_FIXTURE.read_text(encoding="utf-8"))

    assert item.rarity == "gem"
    assert item.base_type == "Null Trap"
    assert item.category == "active_gem"
    assert item.properties["ソケット"] == "G G G G"


def test_user_captured_bonemeld_resolves_identity_stats_and_trade_query():
    item = parse_item_text(BONEMELD_FIXTURE.read_text(encoding="utf-8"))

    assert (item.name, item.base_type, item.category, item.item_level) == (
        "Bonemeld", "Gold Amulet", "amulet", 72,
    )
    assert len(item.modifiers) == 6
    by_id = {modifier.stat_id: modifier for modifier in item.modifiers}
    assert set(by_id) == {
        "implicit.stat_3917489142",
        "explicit.stat_2162097452",
        "explicit.stat_1379411836",
        "explicit.stat_931878318",
        "explicit.stat_2639966148",
        "explicit.stat_2831903641",
    }
    assert by_id["explicit.stat_2639966148"].values == (-46.0,)
    assert (
        by_id["explicit.stat_2639966148"].roll_min,
        by_id["explicit.stat_2639966148"].roll_max,
    ) == (-50.0, -30.0)

    payload = build_search_query(item, stat_filters=poe2_trade_filters(item))["query"]
    assert (payload["name"], payload["type"]) == ("Bonemeld", "Gold Amulet")
    assert payload["filters"]["type_filters"]["filters"]["category"] == {
        "option": "accessory.amulet",
    }


def test_user_captured_aegis_aurora_resolves_current_recovery_stat_and_trade_query():
    item = parse_item_text(AEGIS_AURORA_FIXTURE.read_text(encoding="utf-8"))

    assert (item.name, item.base_type, item.category, item.item_level) == (
        "Aegis Aurora", "Deified Crest Shield", "shield", 75,
    )
    assert len(item.modifiers) == 5
    by_id = {modifier.stat_id: modifier for modifier in item.modifiers}
    assert set(by_id) == {
        "skill.shield_block",
        "explicit.stat_3321629045",
        "explicit.stat_3676141501",
        "explicit.stat_2901986750",
        "explicit.stat_1574714713",
    }
    assert by_id["explicit.stat_1574714713"].values == (2.0,)

    rows = tuple(
        replace(row, enabled=True)
        if row.stat_id == "explicit.stat_1574714713" else row
        for row in poe2_trade_filters(item)
    )
    payload = build_search_query(item, stat_filters=rows)["query"]
    assert (payload["name"], payload["type"]) == (
        "Aegis Aurora", "Deified Crest Shield",
    )
    payload_ids = {
        row["id"]
        for row in payload["stats"][0]["filters"]
    }
    assert "explicit.stat_1574714713" in payload_ids


@pytest.mark.parametrize(
    "reviewed", REVIEWED_UNIQUE_CASES,
    ids=lambda row: f"{row['en']}::{row['base_en']}",
)
def test_all_reviewed_new_uniques_resolve_japanese_identity_and_trade_payload(reviewed):
    base_candidates = poe2_parser.resolve_identity_candidates(
        reviewed["base_ja"], "ITEM",
    )
    base = next(
        row for row in base_candidates if row["ref_name"] == reviewed["base_en"]
    )
    item_class = UNIQUE_BASE_CLASS[base["category"]]
    item = parse_item_text(
        f"アイテムクラス: {item_class}\nレアリティ: ユニーク\n"
        f"{reviewed['ja']}\n{reviewed['base_ja']}\n--------\n"
        "アイテムレベル: 70\n"
    )
    payload = build_search_query(item)["query"]

    assert (item.name, item.base_type) == (reviewed["en"], reviewed["base_en"])
    assert (payload["name"], payload["type"]) == (
        reviewed["en"], reviewed["base_en"],
    )


def test_v101_reviewed_uniques_resolve_japanese_identity_and_trade_payload():
    reviewed = json.loads(
        (
            Path(__file__).parents[1]
            / "scripts"
            / "poetore-poe2-v101-reviewed-overrides.json"
        ).read_text(encoding="utf-8")
    )
    uniques = [
        row for row in reviewed["identity_entries"]
        if row["namespace"] == "UNIQUE"
    ]

    assert len(uniques) == 4
    for unique in uniques:
        base_candidates = poe2_parser.resolve_identity_candidates(
            next(
                row["names"]["ja"]
                for row in reviewed["identity_entries"]
                if row["namespace"] == "ITEM"
                and row["ref_name"] == unique["base_ref"]
            ),
            "ITEM",
        )
        base = next(
            row for row in base_candidates
            if row["ref_name"] == unique["base_ref"]
        )
        item = parse_item_text(
            f"アイテムクラス: {UNIQUE_BASE_CLASS[base['category']]}\n"
            f"レアリティ: ユニーク\n{unique['names']['ja']}\n"
            f"{base['names']['ja']}\n--------\nアイテムレベル: 70\n"
        )
        payload = build_search_query(item)["query"]

        assert (item.name, item.base_type) == (
            unique["ref_name"], unique["base_ref"],
        )
        assert (payload["name"], payload["type"]) == (
            unique["ref_name"], unique["base_ref"],
        )


@pytest.mark.parametrize("marker", ["\ufeff", "\u200b", "\u2060", "\u202a", "\x00"])
def test_real_meta_gem_without_item_class_accepts_windows_leading_marker(marker):
    item = parse_item_text(marker + """レアリティ: ジェム
ブラスファミー
--------
バフ, 永続, 範囲効果, オーラ, メタ
レベル: 10
--------
装備条件：レベル 36, 65 知性
--------
ソケット: G G
--------
ソケットされたすべての呪いスキルをオーラに変化させる。
""")
    assert item.category == "meta_gem"
    assert item.base_type == "Blasphemy"
    assert item.properties["ソケット"] == "G G"
def test_real_uncut_skill_gem_is_exchange_identity_without_description_mods():
    import csv
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures" / "poe2" / "real_copy_bilingual.csv"
    with fixture.open(encoding="utf-8-sig", newline="") as stream:
        row = next(row for row in csv.DictReader(stream) if row["収集対象"] == "Uncut Gem")
    for column in ("日本語設定の詳細コピー全文", "英語設定の詳細コピー全文"):
        item = parse_item_text(row[column])
        assert item.name == "Uncut Skill Gem (Level 18)"
        assert item.base_type == "Uncut Skill Gem (Level 18)"
        assert item.category == "uncut_gem"
        assert item.modifiers == ()


@pytest.mark.parametrize(
    ("item_class", "base_type", "category"),
    [
        ("Life Flasks", "Ultimate Life Flask", "life_flask"),
        ("Mana Flasks", "Ultimate Mana Flask", "mana_flask"),
        ("Wombgifts", "Ornate Wombgift", "wombgift"),
        ("Map Fragments", "Simulacrum", "map_fragment"),
        ("Pinnacle Keys", "Ancient Crisis Fragment", "pinnacle_key"),
        ("Vault Keys", "Zarokh's Reliquary Key: Against the Darkness", "vault_key"),
        ("Expedition Logbooks", "Expedition Logbook", "expedition_logbook"),
        ("Breachstones", "Breachstone", "breachstone"),
    ],
)
def test_special_trade_and_exchange_categories_resolve_from_identity(
    item_class, base_type, category,
):
    item = parse_item_text(
        f"Item Class: {item_class}\nRarity: Normal\n{base_type}\n--------\n"
    )
    assert (item.base_type, item.category) == (base_type, category)


@pytest.mark.parametrize(
    ("item_class", "localized_name", "base_type"),
    [
        ("Omens", "Aldur's Saga", "Aldur's Saga"),
        ("Omens", "Medved's Saga", "Medved's Saga"),
        ("Omens", "Olroth's Saga", "Olroth's Saga"),
        ("Omens", "Uhtred's Saga", "Uhtred's Saga"),
        ("お告げ", "ヴォラナの叙事詩", "Vorana's Saga"),
    ],
)
def test_expedition_sagas_parse_as_exchange_currency(item_class, localized_name, base_type):
    item = parse_item_text(
        f"Item Class: {item_class}\nRarity: Currency\n{localized_name}\n"
        "--------\nStack Size: 1/10\n"
    )

    assert (item.name, item.base_type, item.category) == (base_type, base_type, "currency")


def test_normal_map_fragment_help_text_is_not_an_unresolved_modifier_like_ee2():
    text = (
        Path(__file__).parent / "fixtures" / "poe2" / "simulacrum_ja.txt"
    ).read_text(encoding="utf-8")
    item = parse_item_text(text)

    assert (item.base_type, item.category, item.rarity) == (
        "Simulacrum", "map_fragment", "normal",
    )
    assert item.modifiers == ()


def test_magic_poe2_flask_resolves_affixed_name_to_base():
    item = parse_item_text(
        "Item Class: Life Flasks\nRarity: Magic\nHealthy Ultimate Life Flask\n"
        "--------\nQuality: +20%\n"
    )
    assert (item.base_type, item.category) == ("Ultimate Life Flask", "life_flask")


def test_reported_magic_embroidered_boots_resolve_base_mods_and_trade_query():
    item = parse_item_text("""アイテムクラス: 靴
レアリティ: マジック
蜃気楼の 雷雨の 刺繍入りブーツ
--------
品質: +12% (augmented)
回避力: 459 (augmented)
--------
装備条件：レベル 61, 81 器用さ
--------
アイテムレベル: 76
--------
{ プレフィックスモッド「蜃気楼の」 (ティア: 1) — 回避力 }
回避力が96(92-100)%増加する
{ サフィックスモッド 「雷雨の」 (ティア: 4) — 元素, 雷, 耐性 }
雷耐性 +29(26-30)%
""")

    assert (item.base_type, item.category, item.rarity) == (
        "Embroidered Boots", "boots", "magic",
    )
    assert {modifier.stat_id for modifier in item.modifiers} == {
        "explicit.stat_124859000",
        "explicit.stat_1671376347",
    }
    query = build_search_query(item)["query"]
    assert query["type"] == "Embroidered Boots"
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "armour.boots",
    }


def test_prosperos_coin_uses_generic_accessory_trade_category():
    item = parse_item_text(
        "アイテムクラス: コイン\nレアリティ: マジック\n"
        "プロスペロのコイン\n--------\nアイテムレベル: 1\n"
    )

    assert (item.base_type, item.category, item.rarity) == (
        "Prospero's Coin", "coin", "magic",
    )
    query = build_search_query(item)["query"]
    assert query["type"] == "Prospero's Coin"
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "accessory",
    }


def test_every_reviewed_all_category_identity_resolves_to_its_canonical_base():
    reviewed = json.loads(
        (
            Path(__file__).parents[1]
            / "scripts"
            / "poetore-poe2-all-category-reviewed-overrides.json"
        ).read_text(encoding="utf-8")
    )

    for row in reviewed["identity_entries"]:
        if row["namespace"] == "UNIQUE":
            text = (
                f"Item Class: Amulets\nRarity: Unique\n{row['names']['en']}\n"
                f"{row['base_ref']}\n"
            )
            expected_base = row["base_ref"]
        else:
            category = row["category"]
            item_class = category if category.endswith("s") else f"{category}s"
            rarity = "Gem" if row["namespace"] == "GEM" else "Normal"
            text = (
                f"Item Class: {item_class}\nRarity: {rarity}\n"
                f"{row['names']['en']}\n"
            )
            expected_base = row["ref_name"]

        expected_base = {
            "Crimson Copper": "Sanguar Resin",
            "Crimson Leather": "Sanguar Thread",
            "Crimson Silver": "Sanguar Oil",
        }.get(row["ref_name"], expected_base)
        assert parse_item_text(text).base_type == expected_base, row["ref_name"]


def test_heart_of_the_well_preserves_unrevealed_desecrated_slots():
    item = parse_item_text("""Item Class: Jewels
Rarity: Unique
Heart of the Well
Diamond
--------
Item Level: 73
--------
{ Prefix Modifier "Veiled" }
Desecrated Prefix
{ Prefix Modifier "Veiled" }
Desecrated Prefix
{ Suffix Modifier "Veiled" }
Desecrated Suffix
{ Suffix Modifier "Veiled" }
Desecrated Suffix
{ Suffix Modifier "Veiled" }
Desecrated Suffix
""")

    assert item.unrevealed_mod_count == 5
    assert {"desecrated", "veiled"}.issubset(item.flags)
