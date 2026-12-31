from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest

from src.poetore.poe2 import build_search_query, fetch_listings, parse_item_text, search_items
from src.poetore.poe2 import trade as poe2_trade
from src.poetore.poe2.trade import fetch_additional_prices
from src.poetore.poe2.trade import (
    _stat_groups_from_filters, available_pc_leagues, build_web_trade_url,
    augment_socket_edit_counts, available_virtual_augments, default_pc_league,
    empty_augment_socket_count,
    poe2_chaos_dps, poe2_search_filters, poe2_trade_filters, search_prices,
    search_prices_authenticated, trade_stat_value,
    virtual_augment_choice_label, virtual_augment_filters,
)
from src.poetore.models import ItemModifier, ParsedItem
from src.poetore.trade import (
    PRESET_BASE, PRESET_FINISHED, TradeApiError, TradeSearchCancelled,
    TradeStatFilter,
    apply_search_range, unresolved_modifier_warnings,
)


FIXTURES = Path(__file__).parent / "fixtures" / "poe2" / "minimal_items.json"
PHASE6_FIXTURES = Path(__file__).parent / "fixtures" / "poe2" / "phase6_special_items_ja.json"
AMBIGUOUS_BASE_FIXTURES = (
    Path(__file__).parent / "fixtures" / "poe2" / "ambiguous_bases_bilingual.json"
)
MANA_ON_KILL_JEWEL_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "rare_sapphire_mana_on_kill_ja.txt"
)
NULL_TRAP_FIXTURE = Path(__file__).parent / "fixtures" / "poe2" / "null_trap_ja.txt"
LOCAL_CRIT_DAGGER_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "rare_dagger_local_critical_chance_ja.txt"
)
CHERNOBOGS_PILLAR_FIXTURE = (
    Path(__file__).parent / "fixtures" / "poe2" / "chernobogs_pillar_ja.txt"
)
GEM_REVIEWED_OVERRIDES = (
    Path(__file__).parents[1] / "scripts" / "poetore-poe2-gem-reviewed-overrides.json"
)


def _range_row(
    *,
    stat_id: str = "explicit.test",
    ref: str = "# test",
    value: float = 100,
    minimum: float | None = None,
    maximum: float | None = None,
    roll_min: float | None = 80,
    roll_max: float | None = 120,
    better: int | None = 1,
    kind: str = "explicit",
    tier: int | None = None,
    inverted: bool = False,
) -> TradeStatFilter:
    return TradeStatFilter(
        stat_id, ref, value if minimum is None else minimum, kind, True,
        maximum, ref=ref, read_value=value, roll_min=roll_min,
        roll_max=roll_max, better=better, tier=tier, inverted=inverted,
        provenance_tags=(("fractured",) if kind == "fractured" else ()),
    )


def test_ee2_range_keeps_charm_slot_count_exact():
    item = ParsedItem("Belts", "rare", "", "Test Belt", "belt")
    row = _range_row(ref="Has # Charm Slot", value=2, roll_min=1, roll_max=3)

    ranged = apply_search_range((row,), 20, item, poe2_rules=True)

    assert (ranged[0].min_value, ranged[0].max_value) == (2, None)


@pytest.mark.parametrize(
    ("value", "percent", "expected"),
    (
        (3, 10, 3),
        (10, 10, 10),
        (3, 50, 3),
        (2, 50, 2),
    ),
)
def test_ee2_range_keeps_discrete_skill_levels_exact(
    value, percent, expected,
):
    item = ParsedItem("Amulets", "rare", "", "Test Amulet", "amulet")
    row = _range_row(
        stat_id="explicit.stat_2162097452",
        ref="# to Level of all Minion Skills",
        value=value,
        roll_min=1,
        roll_max=3,
        tier=1,
    )

    ranged = apply_search_range((row,), percent, item, poe2_rules=True)

    assert (ranged[0].min_value, ranged[0].max_value) == (expected, None)
    assert _stat_groups_from_filters(ranged)[0]["filters"] == [{
        "id": "explicit.stat_2162097452",
        "value": {"min": expected},
    }]


def test_ee2_range_keeps_actual_mageblood_charm_slots_exact():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "mageblood_ja.txt").read_text(
            encoding="utf-8"
        )
    )

    ranged = apply_search_range(
        poe2_trade_filters(item), 20, item, poe2_rules=True,
    )
    charm_slots = next(row for row in ranged if row.ref == "Has # Charm Slot")

    assert (charm_slots.min_value, charm_slots.max_value) == (2, None)


def test_ee2_range_freezes_unmodifiable_sanctified_magic_item():
    item = ParsedItem(
        "Amulets", "magic", "", "Test Amulet", "amulet",
        flags=("sanctified",),
    )
    row = _range_row(value=100)

    ranged = apply_search_range((row,), 20, item, poe2_rules=True)

    assert (ranged[0].min_value, ranged[0].max_value) == (100, None)


@pytest.mark.parametrize(
    "item,row",
    (
        (
            ParsedItem("Belts", "unique", "", "Test Belt", "belt"),
            _range_row(value=120),
        ),
        (
            ParsedItem("Jewels", "magic", "", "Test Jewel", "jewel"),
            _range_row(value=120),
        ),
        (
            ParsedItem("Jewels", "magic", "", "Test Abyss Jewel", "abyss_jewel"),
            replace(_range_row(value=80, better=-1), min_value=None, max_value=80),
        ),
        (
            ParsedItem("Spear", "rare", "", "Test Spear", "weapon"),
            _range_row(value=120, kind="fractured", tier=1),
        ),
    ),
)
def test_ee2_range_freezes_perfect_rolls_for_selected_item_kinds(item, row):
    ranged = apply_search_range((row,), 20, item, poe2_rules=True)

    expected = (
        (None, row.read_value) if row.better == -1
        else (row.read_value, None)
    )
    assert (ranged[0].min_value, ranged[0].max_value) == expected


def test_ee2_range_does_not_freeze_nonperfect_selected_roll():
    item = ParsedItem("Belts", "unique", "", "Test Belt", "belt")
    row = _range_row(value=100)

    ranged = apply_search_range((row,), 20, item, poe2_rules=True)

    assert (ranged[0].min_value, ranged[0].max_value) == (92, None)


def test_ee2_range_keeps_not_comparable_stat_exact():
    item = ParsedItem("Jewels", "rare", "", "Test Jewel", "jewel")
    row = _range_row(value=12345, roll_min=1, roll_max=99999, better=0)

    ranged = apply_search_range((row,), 20, item, poe2_rules=True)

    assert (ranged[0].min_value, ranged[0].max_value) == (12345, 12345)


def test_ee2_base_range_keeps_all_tablet_mods_exact():
    item = ParsedItem("Tablets", "magic", "", "Test Tablet", "tablet")
    row = _range_row(value=90, roll_min=80, roll_max=100)

    ranged = apply_search_range(
        (row,), 20, item, poe2_rules=True, preset=PRESET_BASE,
    )

    assert (ranged[0].min_value, ranged[0].max_value) == (90, None)


def test_ee2_finished_range_keeps_tolerance_for_nonperfect_tablet_mod():
    item = ParsedItem("Tablets", "magic", "", "Test Tablet", "tablet")
    row = _range_row(value=90, roll_min=80, roll_max=100)

    ranged = apply_search_range(
        (row,), 20, item, poe2_rules=True, preset=PRESET_FINISHED,
    )

    assert (ranged[0].min_value, ranged[0].max_value) == (72, None)


def test_ee2_range_applies_tolerance_before_trade_inversion():
    item = ParsedItem("Utility Flasks", "magic", "", "Test Flask", "flask")
    row = replace(
        _range_row(
            stat_id="explicit.inverted", value=38,
            roll_min=33, roll_max=38, better=-1, inverted=True,
        ),
        min_value=None, max_value=38,
    )

    ranged = apply_search_range((row,), 20, item, poe2_rules=True)
    assert (ranged[0].min_value, ranged[0].max_value) == (None, 46)
    assert _stat_groups_from_filters(ranged)[0]["filters"] == [{
        "id": "explicit.inverted", "value": {"min": -46},
    }]


def test_ee2_range_inverts_property_bounds_only_when_building_query():
    item = ParsedItem("Crossbows", "magic", "", "Test Crossbow", "crossbow")
    row = replace(
        _range_row(
            stat_id="property.reload_time", value=38,
            roll_min=33, roll_max=38, better=-1, inverted=True,
            kind="property",
        ),
        min_value=None, max_value=38,
    )

    ranged = apply_search_range((row,), 20, item, poe2_rules=True)
    query = build_search_query(item, stat_filters=ranged)

    assert (ranged[0].min_value, ranged[0].max_value) == (None, 46)
    assert query["query"]["filters"]["equipment_filters"]["filters"][
        "reload_time"
    ] == {"min": -46}


def test_ee2_base_range_intentionally_keeps_full_user_tolerance():
    item = ParsedItem("Spear", "rare", "", "Test Spear", "weapon")
    row = _range_row(value=100)

    ranged = apply_search_range(
        (row,), 20, item, poe2_rules=True, preset=PRESET_BASE,
    )

    assert ranged[0].min_value == 80


def test_tier_minimum_uses_detailed_copy_roll_floor_end_to_end():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "rare_body_armour_ja.txt")
        .read_text(encoding="utf-8")
    )
    ranged = apply_search_range(
        poe2_trade_filters(item, preset=PRESET_FINISHED),
        10,
        item,
        poe2_rules=True,
        preset=PRESET_FINISHED,
        tier_minimum=True,
    )
    chaos_resistance = next(
        row for row in ranged if row.stat_id == "explicit.stat_2923486259"
    )

    assert chaos_resistance.read_value == 21
    assert (chaos_resistance.tier, chaos_resistance.roll_min) == (2, 20)
    assert chaos_resistance.min_value == 20


def _unique_fixture():
    rows = json.loads(FIXTURES.read_text(encoding="utf-8"))["fixtures"]
    return next(row for row in rows if row["id"] == "unique_focus_en")


def _web_payload(url: str) -> dict:
    encoded = parse_qs(urlparse(url).query)["q"][0]
    return json.loads(unquote(encoded))


HEROIC_TRAGEDY_JA = """アイテムクラス: ジュエル
レアリティ: ユニーク
英雄の悲劇
タイムレスジュエル
--------
個数制限: ヒストリック1つのみ
半径: 特大
--------
アイテムレベル: 81
--------
{ ユニークモッド }
ヒストリック — スケールできない値
オルロスの一族が行った歌にするにふさわしい偉業4050(100-8000)個を刻む
範囲内のパッシブはカルグールに征服される — スケールできない値
--------
彼らは自分たちを勇敢で献身的だと思っていたが、
その勇敢さが彼らの玄関にやってくる破滅となった。
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。
--------"""


def _undying_hate_ja(person: str, seed: int) -> str:
    return f"""アイテムクラス: ジュエル
レアリティ: ユニーク
不死の憎しみ
タイムレスジュエル
--------
個数制限: ヒストリック1つのみ
半径: 特大
--------
アイテムレベル: 86
--------
{{ ユニークモッド }}
ヒストリック — スケールできない値
{person}(アマナム-ウラマン)に捧げるために{seed}(79-30977)体の魂を穢しそれを讃える
範囲内のパッシブはアビスに征服される
冒涜するとこのアイテムは不安定になる — スケールできない値
--------
彼らは必要に駆られていると信じていたが、
その必死さが彼らを怪物とした。
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。
4回冒涜できる
冒涜することによりアイテムが不安定になります
--------"""


def test_heroic_tragedy_defaults_olroth_seed_to_exact_range():
    item = parse_item_text(HEROIC_TRAGEDY_JA)
    rows = apply_search_range(poe2_trade_filters(item), 50, item)
    seed = next(row for row in rows if row.stat_id == "explicit.stat_3418580811|23")

    assert seed.enabled is True
    assert seed.exact is True
    assert seed.min_value == 4050
    assert seed.max_value == 4050
    assert unresolved_modifier_warnings(item, rows) == ()
    assert {
        "id": "explicit.stat_3418580811|23",
        "value": {"min": 4050.0, "max": 4050.0},
    } in build_search_query(item, stat_filters=rows)["query"]["stats"][0]["filters"]


@pytest.mark.parametrize(
    "person,seed,stat_id",
    (
        ("アマナム", 7913, "explicit.stat_3418580811|24"),
        ("クーラマク", 16373, "explicit.stat_3418580811|25"),
        ("クルガル", 23405, "explicit.stat_3418580811|26"),
        ("テクロッド", 12007, "explicit.stat_3418580811|27"),
        ("ウラマン", 30901, "explicit.stat_3418580811|28"),
    ),
)
def test_undying_hate_people_resolve_to_exact_seed(person, seed, stat_id):
    item = parse_item_text(_undying_hate_ja(person, seed))
    rows = apply_search_range(poe2_trade_filters(item), 50, item)
    seed_row = next(row for row in rows if row.stat_id == stat_id)

    assert seed_row.enabled is True
    assert seed_row.exact is True
    assert seed_row.min_value == seed
    assert seed_row.max_value == seed
    assert unresolved_modifier_warnings(item, rows) == ()
    assert {
        "id": stat_id,
        "value": {"min": float(seed), "max": float(seed)},
    } in build_search_query(item, stat_filters=rows)["query"]["stats"][0]["filters"]


@pytest.mark.parametrize(
    "fixture",
    json.loads(AMBIGUOUS_BASE_FIXTURES.read_text(encoding="utf-8"))["fixtures"],
    ids=lambda row: row["id"],
)
def test_user_captured_ambiguous_bases_send_exact_trade2_type(fixture):
    for language in ("ja", "en"):
        item = parse_item_text(fixture[language])
        assert build_search_query(item)["query"]["type"] == fixture["expected_base_type"]
    japanese_item = parse_item_text(fixture["ja"])
    payload = build_search_query(japanese_item)
    localized_query = _web_payload(
        build_web_trade_url(japanese_item, "Standard", payload, "query-id")
    )["query"]
    assert localized_query["type"] == fixture["expected_ja_base_type"]


def test_unique_query_contains_only_minimal_identity_filters():
    item = parse_item_text(_unique_fixture()["text"])
    payload = build_search_query(item)
    query = payload["query"]
    assert query["name"] == "The Eternal Spark"
    assert query["type"] == "Crystal Focus"
    assert query["filters"] == {
        "type_filters": {"filters": {
            "category": {"option": "armour.focus"},
        }}
    }
    assert query["stats"] == [{"type": "and", "filters": []}]


def test_duplicate_japanese_unique_name_is_disambiguated_by_base_type():
    item = parse_item_text("""アイテムクラス: 兜
レアリティ: ユニーク
アッツィリの軽蔑
金のサークレット
--------
エナジーシールド: 62
--------
アイテムレベル: 78
--------
最大マナ +87(60-100)
見つかるアイテムのレアリティが15(10-20)%増加する
最大ライフの11(10-15)%を追加の最大エナジーシールドとして獲得する
受けたダメージの10%がエナジーシールドをバイパスする""")
    payload = build_search_query(item)

    assert (item.name, item.base_type, item.category) == (
        "Atziri's Disdain", "Gold Circlet", "helmet",
    )
    assert payload["query"]["name"] == "Atziri's Disdain"
    assert payload["query"]["type"] == "Gold Circlet"
    web_query = _web_payload(
        build_web_trade_url(item, "Forbidden Rites", payload, "query-id")
    )["query"]
    assert web_query["name"] == "アッツィリの軽蔑"
    assert web_query["type"] == "金のサークレット"


def test_same_stat_on_prefix_and_suffix_is_combined_into_one_trade_filter():
    item = parse_item_text("""アイテムクラス: 指輪
レアリティ: レア
ゴーレムの握り
プリズムの指輪
--------
装備条件：レベル 52
--------
アイテムレベル: 81
--------
{ 暗黙モッド — 元素, 火, 冷気, 雷, 耐性 }
全ての元素耐性 +9(7-10)%
--------
{ プレフィックスモッド「貯蔵者の」 (ティア: 1) — ドロップ }
見つかるアイテムのレアリティが18(16-19)%増加する
{ プレフィックスモッド「青鋼の」 (ティア: 4) — マナ }
最大マナ +124(105-124)
{ プレフィックスモッド「降雹する」 (ティア: 2) — ダメージ, 元素, 冷気 }
冷気ダメージが26(23-26)%増加する
{ サフィックスモッド 「考古学の」 (ティア: 1) — ドロップ }
見つかるアイテムのレアリティが17(15-18)%増加する""")

    rows = poe2_trade_filters(item)
    rarity_rows = [row for row in rows if row.stat_id == "explicit.stat_3917489142"]
    assert len(rarity_rows) == 1
    assert (
        rarity_rows[0].text,
        rarity_rows[0].min_value,
        rarity_rows[0].read_value,
        rarity_rows[0].roll_min,
        rarity_rows[0].roll_max,
        rarity_rows[0].generation,
    ) == (
        "見つかるアイテムのレアリティが35%増加する",
        35.0, 35.0, 31.0, 37.0, "prefix_suffix",
    )

    selected = tuple(
        replace(row, enabled=row is rarity_rows[0]) for row in rows
    )
    sent = build_search_query(item, stat_filters=selected)["query"]["stats"][0]["filters"]
    assert sent == [{"id": "explicit.stat_3917489142", "value": {"min": 35.0}}]


def test_expedition_tablet_surpassing_duplicate_mod_resolves_to_current_trade_stat():
    item = parse_item_text("""アイテムクラス: 石板
レアリティ: マジック
結晶化した 双子の エクスペディションの石板
--------
アイテムレベル: 82
--------
{ 暗黙モッド }
マップにカルグールのエクスペディションを追加する
残り使用可能回数 10回
--------
{ プレフィックスモッド「結晶化した」 (ティア: 1) }
マップにエッセンスが追加で1個出現する — スケールできない値
{ サフィックスモッド 「双子の」 (ティア: 1) }
マップのエクスペディションは+36(30-40)%の超過可能確率でルーニックモンスターを複製する
--------
自身のマップデバイスで使用してマップにモッドを追加できる。""")

    assert all(mod.stat_id for mod in item.modifiers), [
        mod.text for mod in item.modifiers if not mod.stat_id
    ]
    duplicate = next(
        mod for mod in item.modifiers if mod.stat_id == "explicit.stat_779964546"
    )
    assert (duplicate.values, duplicate.roll_min, duplicate.roll_max) == (
        (36.0,), 30.0, 40.0,
    )

    rows = poe2_trade_filters(item)
    duplicate_row = next(
        row for row in rows if row.stat_id == "explicit.stat_779964546"
    )
    selected = tuple(replace(row, enabled=row is duplicate_row) for row in rows)
    sent = build_search_query(item, stat_filters=selected)["query"]["stats"][0]["filters"]
    assert sent == [{"id": "explicit.stat_779964546", "value": {"min": 36.0}}]


def test_ritual_tablet_additional_rerolls_are_sent_as_numeric_trade_filter():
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
{ サフィックスモッド 「祈願の」 (ティア: 1) }
マップのリチュアルの祭壇は恩寵を追加で3(1-3)回リロールできる
""")

    rows = poe2_trade_filters(item)
    rerolls = next(row for row in rows if row.stat_id == "explicit.stat_120737942")
    assert (rerolls.read_value, rerolls.roll_min, rerolls.roll_max) == (
        3.0, 1.0, 3.0,
    )
    selected = tuple(replace(row, enabled=row is rerolls) for row in rows)
    sent = build_search_query(item, stat_filters=selected)["query"]["stats"][0]["filters"]
    assert sent == [{"id": "explicit.stat_120737942", "value": {"min": 3.0}}]


def test_ritual_tablet_gold_found_copy_alias_resolves_without_metadata_warning():
    item = parse_item_text("""アイテムクラス: 石板
レアリティ: レア
金色の祭儀
リチュアルの石板
--------
アイテムレベル: 82
--------
{ 暗黙モッド }
マップにリチュアルの祭壇を追加する
残り使用回数 10回
--------
{ プレフィックスモッド「黄金の」 (ティア: 1) }
マップで見つかるゴールドが31(25-35)%追加する
""")

    gold = next(
        mod for mod in item.modifiers
        if mod.stat_id == "explicit.stat_1276056105"
    )
    assert (gold.values, gold.roll_min, gold.roll_max) == (
        (31.0,), 25.0, 35.0,
    )

    rows = poe2_trade_filters(item)
    gold_row = next(
        row for row in rows if row.stat_id == "explicit.stat_1276056105"
    )
    assert (gold_row.read_value, gold_row.roll_min, gold_row.roll_max) == (
        31.0, 25.0, 35.0,
    )
    assert unresolved_modifier_warnings(item, rows) == ()

    selected = tuple(replace(row, enabled=row is gold_row) for row in rows)
    sent = build_search_query(item, stat_filters=selected)["query"]["stats"][0]["filters"]
    assert sent == [{"id": "explicit.stat_1276056105", "value": {"min": 31.0}}]


def test_expedition_tablet_english_vaal_relic_mod_resolves_in_japanese_copy():
    item = parse_item_text("""アイテムクラス: 石板
レアリティ: レア
神無き秘所
エクスペディションの石板
--------
アイテムレベル: 82
--------
{ 暗黙モッド }
マップにカルグールのエクスペディションを追加する
残り使用可能回数 10回
--------
{ プレフィックスモッド「高い」 (ティア: 1) }
マップでの獲得経験値が12(12-18)%増加する
{ プレフィックスモッド「収集家の」 (ティア: 1) }
マップで見つかるアイテムのレアリティが11(8-12)%増加する
{ サフィックスモッド 「古物研究家の」 (ティア: 1) }
マップにストロングボックスが追加で1個出現する
{ サフィックスモッド 「過去の」 (ティア: 1) }
Expeditions contain 1 Vaal Relic in Map
--------
自身のマップデバイスで使用してマップにモッドを追加できる。""")

    assert all(mod.stat_id for mod in item.modifiers), [
        mod.text for mod in item.modifiers if not mod.stat_id
    ]
    vaal_relic = next(
        mod for mod in item.modifiers if mod.stat_id == "explicit.stat_2852112245"
    )
    assert vaal_relic.values == ()

    rows = poe2_trade_filters(item)
    vaal_relic_row = next(
        row for row in rows if row.stat_id == "explicit.stat_2852112245"
    )
    selected = tuple(replace(row, enabled=row is vaal_relic_row) for row in rows)
    sent = build_search_query(item, stat_filters=selected)["query"]["stats"][0]["filters"]
    assert sent == [{"id": "explicit.stat_2852112245"}]


def test_expedition_tablet_rare_chest_roll_resolves_to_boolean_trade_stat():
    item = parse_item_text("""アイテムクラス: 石板
レアリティ: レア
埋もれた記録
エクスペディションの石板
--------
アイテムレベル: 82
--------
{ 暗黙モッド }
マップにカルグールのエクスペディションを追加する
残り使用可能回数 10回
--------
{ サフィックスモッド 「宝探しの」 (ティア: 1) }
マップにレアのチェストが追加で3(2-3)個出現する
""")

    modifier = next(
        mod for mod in item.modifiers if mod.stat_id == "explicit.stat_231864447"
    )
    assert modifier.values == ()
    assert (modifier.roll_min, modifier.roll_max) == (2.0, 3.0)

    rows = poe2_trade_filters(item)
    selected = tuple(replace(row, enabled=row.stat_id == modifier.stat_id) for row in rows)
    sent = build_search_query(item, stat_filters=selected)["query"]["stats"][0]["filters"]
    assert sent == [{"id": "explicit.stat_231864447"}]


def test_tablet_rarity_override_can_select_magic_or_rare_exactly():
    item = parse_item_text("""アイテムクラス: 石板
レアリティ: レア
埋もれた記録
エクスペディションの石板
--------
アイテムレベル: 82
--------
{ 暗黙モッド }
マップにカルグールのエクスペディションを追加する
残り使用可能回数 10回
""")

    for selected in ("magic", "rare"):
        query = build_search_query(item, rarity_override=selected)["query"]
        assert query["filters"]["type_filters"]["filters"]["rarity"] == {
            "option": selected,
        }


def test_jewel_prefers_jewel_scoped_mana_on_kill_stat_in_trade_query():
    item = parse_item_text(MANA_ON_KILL_JEWEL_FIXTURE.read_text(encoding="utf-8"))
    filters = poe2_trade_filters(item)
    payload = build_search_query(item, stat_filters=filters)
    stat_ids = {
        row["id"] for row in payload["query"]["stats"][0]["filters"]
    }

    assert item.category == "jewel"
    assert {modifier.stat_id for modifier in item.modifiers} == {
        "explicit.stat_3417711605",
        "explicit.stat_1604736568",
        "explicit.stat_3668351662",
    }
    assert "explicit.stat_1604736568" in stat_ids
    assert "explicit.stat_1030153674" not in stat_ids


def test_unidentified_unique_searches_base_with_unique_and_unidentified_filters():
    item = ParsedItem(
        item_class="Talismans", rarity="unique", name="", base_type="Nettle Talisman",
        category="talisman", flags=("unidentified",),
    )
    payload = build_search_query(item, stat_filters=poe2_trade_filters(item))
    query = payload["query"]
    assert query["type"] == "Nettle Talisman"
    assert "name" not in query
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "unique"}
    assert query["filters"]["misc_filters"]["filters"]["identified"] == {"option": "false"}
    web_query = _web_payload(
        build_web_trade_url(item, "Standard", payload, "query-id")
    )["query"]
    assert web_query["type"] == "イラクサのタリスマン"
    assert "name" not in web_query


@pytest.mark.parametrize("state", ["crafted", "fractured", "desecrated"])
def test_special_mod_provenance_does_not_create_a_dedicated_state_row(state):
    item = ParsedItem(
        item_class="Gloves", rarity="rare", name="Test", base_type="Grand Bracers",
        category="gloves", flags=(state,),
    )
    assert not any(
        row.stat_id == f"property.state.{state}"
        for row in poe2_trade_filters(item)
    )
    query = build_search_query(item, stat_filters=poe2_trade_filters(item))
    misc = query["query"]["filters"].get("misc_filters", {}).get("filters", {})
    assert {"crafted", "fractured_item", "desecrated"}.isdisjoint(misc)


@pytest.mark.parametrize("kind", ["crafted", "fractured", "desecrated"])
def test_finished_preset_uses_explicit_counterpart_for_special_mod_like_ee2(kind):
    item = ParsedItem(
        item_class="Gloves", rarity="rare", name="Test", base_type="Grand Bracers",
        category="gloves", flags=(kind,), modifiers=(
            ItemModifier(
                "Chaos Resistance", (21.0,), kind=kind,
                stat_id=f"{kind}.stat_2923486259",
            ),
        ),
    )
    rows = poe2_trade_filters(item)
    direct = next(row for row in rows if row.text == "Chaos Resistance")
    assert (direct.stat_id, direct.kind, direct.enabled) == (
        "explicit.stat_2923486259", "explicit", False,
    )
    assert direct.provenance_tags == (kind,)
    selected = tuple(
        replace(row, enabled=True) if row is direct else row
        for row in rows
    )
    sent = build_search_query(item, stat_filters=selected)["query"]["stats"][0]["filters"]
    assert sent == [{"id": "explicit.stat_2923486259", "value": {"min": 21.0}}]


def test_finished_preset_keeps_special_stat_without_explicit_counterpart():
    item = ParsedItem(
        item_class="Gloves", rarity="rare", name="Test", base_type="Grand Bracers",
        category="gloves", flags=("desecrated",), modifiers=(
            ItemModifier("Special", (12.0,), kind="desecrated", stat_id="desecrated.missing"),
        ),
    )
    direct = next(row for row in poe2_trade_filters(item) if row.text == "Special")
    assert (direct.stat_id, direct.kind, direct.enabled) == (
        "desecrated.missing", "desecrated", False,
    )
    assert direct.provenance_tags == ("desecrated",)


@pytest.mark.parametrize("kind", ["crafted", "fractured", "desecrated"])
@pytest.mark.parametrize("immutable_state", ["corrupted", "mirrored", "sanctified"])
def test_base_keeps_provenance_but_finished_normalizes_immutable_items(
    kind, immutable_state,
):
    modifier = ItemModifier(
        "Chaos Resistance", (21.0,), kind=kind,
        stat_id=f"{kind}.stat_2923486259",
    )
    item = ParsedItem(
        item_class="Gloves", rarity="rare", name="Test", base_type="Grand Bracers",
        category="gloves", flags=(kind,), modifiers=(modifier,),
    )
    base = next(row for row in poe2_trade_filters(item, preset=PRESET_BASE) if row.kind != "state")
    assert base.stat_id == f"{kind}.stat_2923486259"
    immutable = replace(item, flags=(kind, immutable_state))
    finished = next(
        row for row in poe2_trade_filters(immutable)
        if row.text == "Chaos Resistance"
    )
    assert finished.stat_id == "explicit.stat_2923486259"


def test_base_enables_fractured_but_not_crafted_or_desecrated_mods():
    item = ParsedItem(
        item_class="Spears", rarity="rare", name="Test", base_type="Soaring Spear",
        category="spear", modifiers=(
            ItemModifier("Crafted", (8,), kind="crafted", stat_id="crafted.one"),
            ItemModifier("Fractured", (28,), kind="fractured", stat_id="fractured.two"),
            ItemModifier("Desecrated", (12,), kind="desecrated", stat_id="desecrated.three"),
        ),
    )
    rows = poe2_trade_filters(item, preset=PRESET_BASE)
    assert {row.kind: row.enabled for row in rows} == {
        "crafted": False, "fractured": True, "desecrated": False,
    }


@pytest.mark.parametrize(("rarity", "modifier_count", "expected_tiers"), [
    ("magic", 2, {1, 2}),
    ("rare", 4, set()),
    ("rare", 5, set()),
])
def test_base_normal_explicit_defaults_keep_magic_and_hide_rare(
    rarity, modifier_count, expected_tiers,
):
    modifiers = tuple(
        ItemModifier(
            f"Explicit T{index}", (index,), kind="explicit", tier=index,
            stat_id=f"explicit.stat_{index}",
        )
        for index in range(1, modifier_count + 1)
    )
    item = ParsedItem(
        item_class="Spears", rarity=rarity, name="Test", base_type="Soaring Spear",
        category="spear", modifiers=modifiers,
    )
    explicit_rows = [
        row for row in poe2_trade_filters(item, preset=PRESET_BASE)
        if row.kind == "explicit"
    ]
    assert {row.tier for row in explicit_rows} == (
        set(range(1, modifier_count + 1)) if rarity == "magic" else set()
    )
    assert {row.tier for row in explicit_rows if row.enabled} == expected_tiers


@pytest.mark.parametrize(("rarity", "kind", "element", "tier", "direct_on", "total_on"), [
    ("magic", "explicit", "Cold", 2, False, True),
    ("magic", "explicit", "Fire", 1, False, True),
    ("magic", "explicit", "Lightning", 3, False, False),
    ("magic", "explicit", "Cold", None, False, False),
    ("magic", "explicit", "Chaos", 2, True, None),
    ("magic", "fractured", "Cold", 2, True, None),
    ("rare", "explicit", "Cold", 2, None, None),
])
def test_base_magic_elemental_resistance_replaces_default_direct_filter(
    rarity, kind, element, tier, direct_on, total_on,
):
    stat_id = f"{kind}.stat_test"
    total_id = "pseudo.pseudo_total_elemental_resistance"
    item = ParsedItem(
        item_class="Rings", rarity=rarity, name="Test", base_type="Ruby Ring",
        category="ring",
        modifiers=(ItemModifier(
            f"+30% to {element} Resistance", (30,), kind=kind,
            stat_id=stat_id, ref=f"#% to {element} Resistance", tier=tier,
        ),),
    )
    rows = poe2_trade_filters(item, preset=PRESET_BASE)
    by_id = {row.stat_id: row for row in rows}
    for row_id, expected in ((stat_id, direct_on), (total_id, total_on)):
        if expected is None:
            assert row_id not in by_id
        else:
            assert by_id[row_id].enabled is expected
    payload = build_search_query(item, stat_filters=rows)
    sent = payload["query"]["stats"][0]["filters"]
    assert {row["id"] for row in sent} == {
        row_id for row_id, enabled in ((stat_id, direct_on), (total_id, total_on))
        if enabled
    }
    if total_on:
        assert sent[0]["value"]["min"] == 30
        assert by_id[total_id].tier is None


def test_poe2_empty_affixes_are_editable_and_crafted_mod_is_occupied():
    modifiers = tuple(
        ItemModifier(
            f"Prefix {index}", kind="explicit", affix="prefix", group=index,
            stat_id=f"explicit.prefix_{index}",
        )
        for index in range(2)
    ) + tuple(
        ItemModifier(
            f"Suffix {index}", kind="explicit", affix="suffix", group=100 + index,
            stat_id=f"explicit.suffix_{index}",
        )
        for index in range(1)
    ) + (ItemModifier(
        "Crafted Suffix", kind="crafted", affix="suffix", group=200,
        stat_id="crafted.suffix",
    ),)
    item = ParsedItem(
        item_class="Rings", rarity="rare", name="Test", base_type="Ruby Ring",
        category="ring", item_level=85, modifiers=modifiers,
    )

    finished = next(
        row for row in poe2_trade_filters(item, preset=PRESET_FINISHED)
        if row.kind == "craft"
    )
    base = next(
        row for row in poe2_trade_filters(item, preset=PRESET_BASE)
        if row.kind == "craft"
    )

    assert (finished.stat_id, finished.min_value, finished.max_value, finished.enabled) == (
        "pseudo.pseudo_number_of_empty_affix_mods", 2.0, None, False,
    )
    assert (base.stat_id, base.min_value, base.max_value, base.enabled) == (
        "pseudo.pseudo_number_of_empty_affix_mods", 2.0, None, True,
    )
    assert base.stat_choices == (
        ("pseudo.pseudo_number_of_empty_affix_mods", "任意", 2.0),
        ("pseudo.pseudo_number_of_empty_prefix_mods", "プレフィックス", 1.0),
        ("pseudo.pseudo_number_of_empty_suffix_mods", "サフィックス", 1.0),
    )

    finished_query = build_search_query(
        item, stat_filters=poe2_trade_filters(item, preset=PRESET_FINISHED),
    )["query"]
    base_query = build_search_query(
        item, stat_filters=poe2_trade_filters(item, preset=PRESET_BASE),
    )["query"]
    assert finished_query["stats"][0]["filters"] == []
    assert base_query["stats"][0]["filters"] == [{
        "id": "pseudo.pseudo_number_of_empty_affix_mods",
        "value": {"min": 2.0},
    }]


def test_poe2_empty_affix_defaults_to_other_side_when_prefixes_are_full():
    modifiers = tuple(
        ItemModifier(
            f"Prefix {index}", kind="explicit", affix="prefix", group=index,
            stat_id=f"explicit.prefix_{index}",
        )
        for index in range(3)
    ) + (ItemModifier(
        "Suffix", kind="explicit", affix="suffix", group=100,
        stat_id="explicit.suffix",
    ),)
    item = ParsedItem(
        item_class="Rings", rarity="rare", name="Test", base_type="Ruby Ring",
        category="ring", item_level=85, modifiers=modifiers,
    )

    row = next(
        row for row in poe2_trade_filters(item, preset=PRESET_BASE)
        if row.kind == "craft"
    )
    assert (row.stat_id, row.min_value) == (
        "pseudo.pseudo_number_of_empty_suffix_mods", 2.0,
    )
    assert row.stat_choices == (
        ("pseudo.pseudo_number_of_empty_affix_mods", "任意", 2.0),
        ("pseudo.pseudo_number_of_empty_suffix_mods", "サフィックス", 2.0),
    )


def test_poe2_empty_affix_uses_jewel_and_special_modifier_limits():
    jewel = ParsedItem(
        item_class="Jewels", rarity="rare", name="Test", base_type="Ruby",
        category="jewel", modifiers=(
            ItemModifier(
                "Prefix", kind="explicit", affix="prefix", group=1,
                stat_id="explicit.prefix",
            ),
            ItemModifier(
                "Suffix", kind="explicit", affix="suffix", group=2,
                stat_id="explicit.suffix",
            ),
        ),
    )
    jewel_row = next(
        row for row in poe2_trade_filters(jewel, preset=PRESET_BASE)
        if row.kind == "craft"
    )
    assert (jewel_row.stat_id, jewel_row.min_value) == (
        "pseudo.pseudo_number_of_empty_affix_mods", 2.0,
    )

    special = replace(jewel, category="ring", modifiers=(
        *jewel.modifiers,
        ItemModifier(
            "Additional Prefix", (1,), kind="implicit",
            ref="# Prefix Modifier allowed", stat_id="implicit.limit",
        ),
    ))
    special_row = next(
        row for row in poe2_trade_filters(special, preset=PRESET_BASE)
        if row.kind == "craft"
    )
    assert special_row.stat_choices == (
        ("pseudo.pseudo_number_of_empty_affix_mods", "任意", 5.0),
        ("pseudo.pseudo_number_of_empty_prefix_mods", "プレフィックス", 3.0),
        ("pseudo.pseudo_number_of_empty_suffix_mods", "サフィックス", 2.0),
    )


def test_reported_rare_spear_base_enables_fractured_mod_and_empty_affix():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "rare_spear_ja.txt").read_text(
            encoding="utf-8"
        )
    )
    rows = poe2_trade_filters(item, preset=PRESET_BASE)
    direct_rows = [row for row in rows if row.kind != "state"]
    assert {row.kind for row in direct_rows} == {"craft", "crafted", "fractured", "property"}
    socket, = [row for row in direct_rows if row.kind == "property"]
    assert socket.stat_id == "property.augment_sockets"
    assert not socket.enabled
    assert [row.text for row in direct_rows if row.enabled] == [
        "アタックスピードが28(26-28)%増加する",
        "空きMod数",
    ]


def test_reported_rare_boots_hide_normal_explicit_mods_in_base_search():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "rare_boots_compound_prefix_ja.txt").read_text(
            encoding="utf-8"
        )
    )
    assert len(item.modifiers) == 5
    assert len({modifier.group for modifier in item.modifiers}) == 4

    rows = [
        row for row in poe2_trade_filters(item, preset=PRESET_BASE)
        if row.kind == "explicit"
    ]
    assert rows == []


def test_finished_preset_merges_natural_and_normalized_special_sources():
    item = ParsedItem(
        item_class="Gloves", rarity="rare", name="Test", base_type="Grand Bracers",
        category="gloves", flags=("crafted",), modifiers=(
            ItemModifier("Chaos Resistance", (15.0,), stat_id="explicit.stat_2923486259"),
            ItemModifier(
                "Crafted Chaos Resistance", (6.0,), kind="crafted",
                stat_id="crafted.stat_2923486259",
            ),
        ),
    )
    rows = [row for row in poe2_trade_filters(item) if row.stat_id == "explicit.stat_2923486259"]
    assert len(rows) == 1
    assert (rows[0].min_value, rows[0].read_value, rows[0].enabled) == (21.0, 21.0, False)
    assert rows[0].provenance_tags == ("crafted",)


def test_finished_preset_preserves_each_special_origin_when_rows_are_merged():
    item = ParsedItem(
        item_class="Gloves", rarity="rare", name="Test", base_type="Grand Bracers",
        category="gloves", flags=("crafted", "fractured"), modifiers=(
            ItemModifier(
                "Crafted Chaos Resistance", (6.0,), kind="crafted",
                stat_id="crafted.stat_2923486259",
            ),
            ItemModifier(
                "Fractured Chaos Resistance", (15.0,), kind="fractured",
                stat_id="fractured.stat_2923486259",
            ),
        ),
    )
    row = next(
        row for row in poe2_trade_filters(item)
        if row.stat_id == "explicit.stat_2923486259"
    )
    assert row.provenance_tags == ("crafted", "fractured")


def test_mock_search_and_fetch_complete_the_minimal_vertical_slice():
    item = parse_item_text(_unique_fixture()["text"])
    payload = build_search_query(item)
    seen = []

    def fake_request(request):
        seen.append(request)
        if request.get_method() == "POST":
            assert json.loads(request.data) == payload
            return {"id": "query-id", "total": 1, "result": ["listing-id"]}
        return {"result": [{"id": "listing-id", "item": {"name": item.name}}]}

    search = search_items("Standard", payload, request_json=fake_request)
    listings = fetch_listings(search["id"], search["result"], request_json=fake_request)
    assert listings["result"][0]["item"]["name"] == "The Eternal Spark"
    assert len(seen) == 2
    assert "/api/trade2/search/poe2/Standard" in seen[0].full_url
    assert (
        "/api/trade2/fetch/listing-id?query=query-id&realm=poe2"
        in seen[1].full_url
    )


def test_poe2_web_trade_localizes_unique_identity_and_keeps_option_stat_ids():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "mageblood_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    payload = build_search_query(item)
    url = build_web_trade_url(item, "Runes of Aldur", payload, "english-query-id")
    parsed = urlparse(url)
    assert parsed.netloc == "jp.pathofexile.com"
    assert parsed.path == "/trade2/search/poe2/Runes%20of%20Aldur"
    query = _web_payload(url)["query"]
    assert query["name"] == "メイジブラッド"
    assert query["type"] == "実用的なベルト"
    option_ids = [
        row["id"] for row in query["stats"][0]["filters"]
        if row["id"].startswith("explicit.stat_264262054|")
    ]
    assert option_ids == [
        "explicit.stat_264262054|3", "explicit.stat_264262054|11",
        "explicit.stat_264262054|4", "explicit.stat_264262054|8",
    ]


def test_poe2_web_trade_localizes_taming_name_and_base_type():
    item = ParsedItem(
        item_class="Rings", rarity="unique", name="The Taming",
        base_type="Prismatic Ring", category="ring",
    )
    query = _web_payload(build_web_trade_url(
        item, "Standard", build_search_query(item), "english-query-id",
    ))["query"]
    assert query["name"] == "テイミング"
    assert query["type"] == "プリズムの指輪"


def test_poe2_web_trade_localizes_rare_weapon_and_armour_bases():
    fixtures = (
        ("rare_spear_ja.txt", "飛翔のスピア"),
        ("rare_body_armour_ja.txt", "スリップストライクベスト"),
    )
    for filename, expected_type in fixtures:
        text = (Path(__file__).parent / "fixtures" / "poe2" / filename).read_text(
            encoding="utf-8"
        )
        item = parse_item_text(text)
        query = _web_payload(build_web_trade_url(
            item, "Standard", build_search_query(item), "english-query-id",
        ))["query"]
        assert query["type"] == expected_type
        assert "name" not in query


def test_poe2_web_trade_falls_back_to_english_query_id_when_identity_is_missing(
    monkeypatch,
):
    item = parse_item_text(_unique_fixture()["text"])
    monkeypatch.setattr(
        "src.poetore.poe2.trade._localized_identity", lambda *_args: None,
    )
    url = build_web_trade_url(item, "Standard", build_search_query(item), "query/id")
    assert url == (
        "https://www.pathofexile.com/trade2/search/poe2/Standard/query%2Fid"
    )


def test_poe2_price_result_exposes_japanese_web_trade_url(monkeypatch):
    text = (Path(__file__).parent / "fixtures" / "poe2" / "mageblood_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)

    def fake_cached_request(url, payload=None, **kwargs):
        assert "/api/trade2/search/poe2/Runes%20of%20Aldur" in url
        assert payload["query"]["name"] == "Mageblood"
        assert kwargs == {"prevent_queue": True}
        return {"id": "english-query-id", "result": []}, {}, False

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )
    result = search_prices(item, "Runes of Aldur")
    assert result.web_url.startswith(
        "https://jp.pathofexile.com/trade2/search/poe2/Runes%20of%20Aldur?q="
    )
    query = _web_payload(result.web_url)["query"]
    assert query["name"] == "メイジブラッド"
    assert query["type"] == "実用的なベルト"


def test_phase45_search_prices_omits_mod_provenance_state_filters(monkeypatch):
    item = _phase45_item("phase45_runemastered_ja.txt")
    rows = tuple(
        replace(row, enabled=True) for row in poe2_trade_filters(item)
    )

    def fake_cached_request(url, payload=None, **kwargs):
        assert "/api/trade2/search/poe2/Standard" in url
        assert kwargs == {"prevent_queue": True}
        misc = payload["query"]["filters"]["misc_filters"]["filters"]
        assert "desecrated" not in misc
        assert "fractured_item" not in misc
        assert misc["corrupted"] == {"option": "true"}
        assert misc["mirrored"] == {"option": "false"}
        return {"id": "phase45-query", "result": []}, {}, False

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )
    result = search_prices(
        item, "Standard", stat_filters=rows,
        include_corrupted="only", include_mirrored=False,
    )
    assert result.query_id == "phase45-query"


@pytest.mark.parametrize(("selection", "expected"), [
    ("only", {"option": "true"}),
    (False, {"option": "false"}),
    (True, None),
])
def test_search_prices_sends_three_state_sanctified_filter(
    monkeypatch, selection, expected,
):
    item = _phase45_item("phase45_sceptre_ja.txt")

    def fake_cached_request(_url, payload=None, **kwargs):
        assert kwargs == {"prevent_queue": True}
        misc = payload["query"].get("filters", {}).get(
            "misc_filters", {},
        ).get("filters", {})
        assert misc.get("sanctified") == expected
        return {"id": "sanctified-query", "result": []}, {}, False

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )
    result = search_prices(
        item, "Standard", include_sanctified=selection,
    )
    assert result.query_id == "sanctified-query"


def test_poe2_price_search_fetches_ten_then_fetches_next_ten_on_demand(monkeypatch):
    item = parse_item_text(_unique_fixture()["text"])
    ids = [f"listing-{index}" for index in range(30)]
    calls = []

    def fake_cached_request(url, payload=None, **kwargs):
        calls.append((url, kwargs))
        if "/search/" in url:
            assert kwargs == {"prevent_queue": True}
            return {"id": "query-id", "result": ids}, {}, False
        assert kwargs == {}
        fetched_ids = url.split("/fetch/", 1)[1].split("?", 1)[0].split(",")
        return {"result": [{
            "listing": {
                "price": {"amount": 10, "currency": "divine"},
                "account": {"name": "same-seller"},
            },
            "item": {"baseType": "Utility Belt"},
        } for _item_id in fetched_ids]}, {}, False

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )
    result = search_prices(item, "Standard")

    assert len(calls) == 2
    assert sum("/fetch/" in url for url, _kwargs in calls) == 1
    assert len(result.listings) == 1
    assert result.listings[0].listed_times == 10
    assert result.next_result_ids == tuple(ids[10:20])
    assert result.fetched_count == 10

    expanded = fetch_additional_prices(result)

    assert len(calls) == 3
    assert sum("/fetch/" in url for url, _kwargs in calls) == 2
    assert len(expanded.listings) == 1
    assert expanded.listings[0].listed_times == 20
    assert expanded.next_result_ids == ()
    assert expanded.fetched_count == 20


def test_authenticated_price_search_uses_read_only_browser_bridge():
    item = parse_item_text(_unique_fixture()["text"])
    calls = []

    def fake_browser_request(operation, **values):
        calls.append((operation, values))
        return {
            "status": "success",
            "queryId": "authenticated-query",
            "total": 12,
            "resultIds": [f"listing-{index}" for index in range(12)],
            "rows": [{
                "listing": {
                    "account": {"name": "seller"},
                    "price": {"amount": 4, "currency": "divine"},
                    "indexed": "2026-12-02T12:00:00Z",
                    "instant": True,
                },
                "item": {"baseType": "Focus", "ilvl": 82},
            }],
            "rateLimit": "1:5:10",
        }

    result = search_prices_authenticated(
        item, "Standard", browser_request=fake_browser_request,
    )

    assert calls[0][0] == "search"
    assert calls[0][1]["league"] == "Standard"
    assert calls[0][1]["limit"] == 10
    assert calls[0][1]["payload"]["query"]["status"] == {"option": "online"}
    assert result.authenticated is True
    assert result.query_id == "authenticated-query"
    assert result.total == 12
    assert result.next_result_ids == ("listing-10", "listing-11")
    assert result.listings[0].pricing_method == "instant"
    assert result.listings[0].account == "seller"


def test_chaos_divine_search_runs_two_queries_and_merges_by_exchange_rate(
    monkeypatch,
):
    item = parse_item_text(_unique_fixture()["text"])
    calls = []

    def fake_single(_item, league, **options):
        currency = options["trade_currency"]
        calls.append(currency)
        if currency == "chaos":
            amounts = (20, 40, 60, 80, 100, 120)
        else:
            amounts = (0.1, 0.3, 0.5, 0.7, 0.9, 1.1)
        return poe2_trade.PriceResult(
            league, f"{currency}-query", 30,
            tuple(
                poe2_trade.PriceListing(amount, currency, f"{currency}-{index}")
                for index, amount in enumerate(amounts)
            ),
            web_url=f"https://example.test/{currency}",
            next_result_ids=tuple(f"{currency}-next-{index}" for index in range(4)),
            fetched_count=6,
        )

    monkeypatch.setattr(poe2_trade, "_search_prices_single", fake_single)

    result = search_prices(
        item, "Standard", trade_currency="chaos_divine",
        comparison_rate_resolver=lambda _league: 100,
    )

    assert calls == ["chaos", "divine"]
    assert result.total == 60
    assert result.query_id == "chaos-query+divine-query"
    assert result.web_url == ""
    assert result.combined_currencies == ("chaos", "divine")
    assert result.comparison_rate == 100
    assert [row.currency for row in result.listings[:4]] == [
        "divine", "chaos", "divine", "chaos",
    ]
    assert len(result.listings) == 10
    assert len(result.component_results) == 2
    assert result.has_additional_results is True

    def fake_cached_request(url, **_kwargs):
        currency = "chaos" if "chaos-query" in url else "divine"
        amounts = (
            (140, 160, 180, 200)
            if currency == "chaos"
            else (1.3, 1.5, 1.7, 1.9)
        )
        return {
            "result": [{
                "listing": {
                    "account": {"name": f"{currency}-next-{index}"},
                    "price": {"amount": amount, "currency": currency},
                },
                "item": {"baseType": "Focus"},
            } for index, amount in enumerate(amounts)]
        }, {}, False

    monkeypatch.setattr(poe2_trade, "_cached_request_json", fake_cached_request)

    expanded = fetch_additional_prices(result)

    assert len(expanded.listings) == 20
    assert expanded.component_results == ()
    assert expanded.has_additional_results is False
    assert expanded.fetched_count == 20


def test_all_currency_two_sorts_known_prices_in_exalted_and_keeps_unknown_last(
    monkeypatch,
):
    item = parse_item_text(_unique_fixture()["text"])
    calls = []

    def fake_cached_request(url, payload=None, **_kwargs):
        if "/search/" in url:
            calls.append(payload)
            return {
                "id": "all-query",
                "result": [f"listing-{index}" for index in range(4)],
            }, {}, False
        return {"result": [
            {
                "listing": {
                    "account": {"name": "divine"},
                    "price": {"amount": 1, "currency": "divine"},
                },
                "item": {"baseType": "Focus"},
            },
            {
                "listing": {
                    "account": {"name": "exalted"},
                    "price": {"amount": 90, "currency": "exalted"},
                },
                "item": {"baseType": "Focus"},
            },
            {
                "listing": {
                    "account": {"name": "mirror"},
                    "price": {"amount": 0.1, "currency": "mirror"},
                },
                "item": {"baseType": "Focus"},
            },
            {
                "listing": {
                    "account": {"name": "unknown"},
                    "price": {"amount": 0.01, "currency": "future-orb"},
                },
                "item": {"baseType": "Focus"},
            },
        ]}, {}, False

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )
    resolver_calls = []

    def resolve_rates(league, currencies):
        resolver_calls.append((league, currencies))
        return {"exalted": 1, "divine": 100, "mirror": 1000}

    raw_result = poe2_trade._search_prices_single(
        item, "Standard", trade_currency="any",
    )
    rates = resolve_rates(
        "Standard",
        tuple(dict.fromkeys(
            listing.currency.casefold() for listing in raw_result.listings
            if listing.currency
        )),
    )
    result = poe2_trade._sort_all_currency_result(raw_result, rates)

    trade_filters = calls[0]["query"]["filters"].get("trade_filters", {})
    assert "price" not in trade_filters.get("filters", {})
    assert resolver_calls == [(
        "Standard", ("divine", "exalted", "mirror", "future-orb"),
    )]
    assert [(row.currency, row.amount) for row in result.listings] == [
        ("exalted", 90),
        ("divine", 1),
        ("mirror", 0.1),
        ("future-orb", 0.01),
    ]
    assert result.conversion_rates == (
        ("divine", 100.0), ("exalted", 1.0), ("mirror", 1000.0),
    )
    assert result.conversion_currency == "exalted"


def test_all_currency_conversion_rejects_anonymous_search(monkeypatch):
    item = parse_item_text(_unique_fixture()["text"])
    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json",
        lambda *_args, **_kwargs: pytest.fail(
            "anonymous converted search must fail before network access"
        ),
    )
    with pytest.raises(TradeApiError, match="認証済み検索"):
        search_prices(
            item,
            "Standard",
            trade_currency="any_converted",
        )


def test_all_currency_two_preserves_official_order_when_rates_are_unavailable():
    raw_result = poe2_trade.PriceResult(
        "Standard",
        "all-query",
        2,
        (
            poe2_trade.PriceListing(2, "future-two", "seller-two"),
            poe2_trade.PriceListing(1, "future-one", "seller-one"),
        ),
    )

    result = poe2_trade._sort_all_currency_result(
        raw_result, {},
    )

    assert [row.currency for row in result.listings] == [
        "future-two", "future-one",
    ]
    assert result.conversion_currency == "exalted"


def test_default_all_currency_rates_skips_ninja_when_official_resolves_everything(
    monkeypatch,
):
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.lookup_poe2_identities",
        lambda *_args, **_kwargs: pytest.fail("poe.ninja lookup must be skipped"),
    )
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.divine_exalted_rate",
        lambda *_args, **_kwargs: pytest.fail("poe.ninja lookup must be skipped"),
    )
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.exalted_chaos_rate",
        lambda *_args, **_kwargs: pytest.fail("poe.ninja lookup must be skipped"),
    )

    def fake_resolve(_version, league, entries, *, reference_divine_rate):
        rows = tuple(entries)
        assert league == "Standard"
        assert reference_divine_rate is None
        assert [(key, tuple(names), price) for key, names, price in rows] == [
            ("divine", ("Divine Orb",), None),
            ("mirror", ("Mirror of Kalandra",), None),
        ]
        return {
            "divine": type("Price", (), {"base_amount": 100})(),
            "mirror": type("Price", (), {"base_amount": 50000})(),
        }

    monkeypatch.setattr(
        "src.poetore.official_exchange.resolve_reference_prices", fake_resolve,
    )

    rates = poe2_trade._default_all_currency_rates(
        "Standard", ("exalted", "divine", "mirror", "future-orb"),
    )

    assert rates == {"exalted": 1.0, "divine": 100.0, "mirror": 50000.0}


def test_default_all_currency_rates_converts_poe_ninja_chaos_quotes(
    monkeypatch,
):
    fallback = type("Price", (), {
        "quote_amount": 0.2,
        "quote_currency": "chaos",
    })()
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.lookup_poe2_identities",
        lambda _identities, _league: (fallback,),
    )
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.divine_exalted_rate",
        lambda _league: 100,
    )
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.exalted_chaos_rate",
        lambda _league: 0.1,
    )
    monkeypatch.setattr(
        "src.poetore.official_exchange.resolve_reference_prices",
        lambda *_args, **_kwargs: {},
    )

    assert poe2_trade._default_all_currency_rates(
        "Standard", ("regal",),
    ) == {"regal": 2.0}


def test_default_all_currency_rates_falls_back_only_for_unresolved_currencies(
    monkeypatch,
):
    fallback = type("Price", (), {
        "quote_amount": 0.2,
        "quote_currency": "chaos",
    })()
    lookup_calls = []
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.lookup_poe2_identities",
        lambda identities, league: (
            lookup_calls.append((identities, league)) or (fallback,)
        ),
    )
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.divine_exalted_rate",
        lambda _league: 100,
    )
    monkeypatch.setattr(
        "src.poetore.poe_ninja.default_poe_ninja_service.exalted_chaos_rate",
        lambda _league: 0.1,
    )
    calls = []

    def fake_resolve(_version, _league, entries, *, reference_divine_rate):
        rows = tuple(entries)
        calls.append((rows, reference_divine_rate))
        if reference_divine_rate is None:
            return {
                "divine": type("Price", (), {"base_amount": 100})(),
                "regal": None,
            }
        return {"regal": None}

    monkeypatch.setattr(
        "src.poetore.official_exchange.resolve_reference_prices", fake_resolve,
    )

    rates = poe2_trade._default_all_currency_rates(
        "Standard", ("divine", "regal"),
    )

    assert rates == {"divine": 100.0, "regal": 2.0}
    assert lookup_calls == [(
        (("ITEM", "Regal Orb", None, "Currency"),), "Standard",
    )]
    assert [tuple(row[0] for row in entries) for entries, _rate in calls] == [
        ("divine", "regal"), ("regal",),
    ]


def test_all_currency_two_additional_page_reuses_the_original_rate_snapshot(
    monkeypatch,
):
    initial = poe2_trade.PriceResult(
        "Standard",
        "all-query",
        12,
        (poe2_trade.PriceListing(1, "divine", "divine-seller"),),
        next_result_ids=("listing-10", "listing-11"),
        fetched_count=10,
        conversion_rates=(("divine", 100.0), ("exalted", 1.0)),
        conversion_currency="exalted",
    )

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json",
        lambda *_args, **_kwargs: ({"result": [{
            "listing": {
                "account": {"name": "exalted-seller"},
                "price": {"amount": 50, "currency": "exalted"},
            },
            "item": {"baseType": "Focus"},
        }]}, {}, False),
    )

    expanded = fetch_additional_prices(initial)

    assert [row.account for row in expanded.listings] == [
        "exalted-seller", "divine-seller",
    ]
    assert expanded.conversion_rates == initial.conversion_rates
    assert expanded.next_result_ids == ()


def test_authenticated_all_currency_two_fetches_twenty_and_sorts():
    item = parse_item_text(_unique_fixture()["text"])
    calls = []

    def fake_browser_request(operation, **values):
        calls.append((operation, values))
        if operation == "fetch":
            return {
                "status": "success",
                "rows": [{
                    "listing": {
                        "account": {"name": "exalted"},
                        "price": {"amount": 50, "currency": "exalted"},
                    },
                    "item": {"baseType": "Focus"},
                }],
            }
        return {
            "status": "success",
            "queryId": "all-query",
            "total": 11,
            "resultIds": [f"listing-{index}" for index in range(11)],
            "rows": [{
                    "listing": {
                        "account": {"name": f"divine-{index}"},
                        "price": {"amount": 1, "currency": "divine"},
                    },
                    "item": {"baseType": "Focus"},
                } for index in range(10)],
        }

    result = search_prices_authenticated(
        item,
        "Standard",
        browser_request=fake_browser_request,
        trade_currency="any_converted",
        currency_rate_resolver=lambda _league, _currencies: {
            "divine": 100,
            "exalted": 1,
        },
    )

    assert [operation for operation, _values in calls] == ["search", "fetch"]
    trade_filters = calls[0][1]["payload"]["query"]["filters"].get(
        "trade_filters", {},
    )
    assert "price" not in trade_filters.get("filters", {})
    assert result.listings[0].currency == "exalted"
    assert result.fetched_count == 11
    assert result.has_additional_results is False
    assert result.authenticated is True


def test_authenticated_chaos_divine_search_uses_two_browser_queries():
    item = parse_item_text(_unique_fixture()["text"])
    calls = []

    def fake_browser_request(operation, **values):
        currency = values["payload"]["query"]["filters"]["trade_filters"][
            "filters"
        ]["price"]["option"]
        calls.append((operation, currency))
        response = {
            "status": "success",
            "queryId": f"{currency}-query",
            "total": 1,
            "resultIds": [f"{currency}-listing"],
            "rows": [{
                "listing": {
                    "account": {"name": currency},
                    "price": {"amount": 1, "currency": currency},
                },
                "item": {"baseType": "Focus"},
            }],
        }
        if currency == "chaos":
            response["rateLimits"] = {
                "search": {
                    "account": "1:3:10",
                    "accountState": "1:3:0",
                },
                "fetch": {
                    "ip": "10:5:10",
                    "ipState": "1:5:0",
                },
            }
        return response

    def fake_waiter(seconds, _cancelled):
        calls.append(("wait", seconds))

    result = search_prices_authenticated(
        item, "Standard", browser_request=fake_browser_request,
        trade_currency="chaos_divine",
        comparison_rate_resolver=lambda _league: 100,
        rate_limit_waiter=fake_waiter,
    )

    assert calls == [
        ("search", "chaos"), ("wait", 3.0), ("search", "divine"),
    ]
    assert result.authenticated is True
    assert result.total == 2
    assert {row.currency for row in result.listings} == {"chaos", "divine"}


def test_authenticated_followup_delay_uses_fallback_without_rate_headers():
    assert poe2_trade._authenticated_followup_delay({}) == pytest.approx(0.75)


def test_authenticated_followup_delay_skips_wait_with_available_capacity():
    assert poe2_trade._authenticated_followup_delay({
        "search": {
            "account": "10:5:10",
            "accountState": "3:5:0",
        },
        "fetch": {
            "ip": "10:5:10",
            "ipState": "2:5:0",
        },
    }) == 0


def test_authenticated_followup_wait_honours_cancellation():
    with pytest.raises(poe2_trade.TradeSearchCancelled):
        poe2_trade._wait_for_authenticated_followup(10, lambda: True)


def test_authenticated_price_search_fetches_next_page_through_browser(monkeypatch):
    initial = poe2_trade.PriceResult(
        "Standard", "authenticated-query", 12,
        (poe2_trade.PriceListing(4, "divine", "first"),),
        next_result_ids=("listing-10", "listing-11"),
        fetched_count=10,
        authenticated=True,
    )
    calls = []

    def fake_browser_request(operation, **values):
        calls.append((operation, values))
        return {
            "status": "success",
            "rows": [{
                "listing": {
                    "account": {"name": "second"},
                    "price": {"amount": 5, "currency": "divine"},
                },
                "item": {"baseType": "Focus"},
            }],
        }

    monkeypatch.setattr(
        "src.poetore.poe2.authenticated_search.run_browser_request",
        fake_browser_request,
    )

    expanded = fetch_additional_prices(initial)

    assert calls == [("fetch", {
        "queryId": "authenticated-query",
        "resultIds": ["listing-10", "listing-11"],
    })]
    assert expanded.authenticated is True
    assert expanded.next_result_ids == ()
    assert expanded.fetched_count == 11
    assert {listing.account for listing in expanded.listings} == {"first", "second"}


def test_authenticated_price_search_retains_localized_item_details_only():
    item = parse_item_text(_unique_fixture()["text"])

    def fake_browser_request(operation, **_values):
        assert operation == "search"
        return {
            "status": "success",
            "queryId": "authenticated-query",
            "total": 1,
            "resultIds": ["listing-1"],
            "rows": [{
                "listing": {
                    "account": {"name": "seller"},
                    "price": {"amount": 4, "currency": "divine"},
                },
                "item": {
                    "name": "忠義者のレギンス",
                    "baseType": "レギンス",
                    "frameType": 2,
                    "icon": "https://web.poecdn.com/item.png",
                    "properties": [{
                        "name": "[Quality|品質]", "values": [["+6%", 1]],
                    }, {
                        "name": "[Armour|アーマー]", "values": [["280", 1]],
                    }, {
                        "name": "[EnergyShield|エナジーシールド]",
                        "values": [["110", 1]],
                    }],
                    "requirements": [{
                        "name": "[Strength|筋力]", "values": [["65", 0]],
                    }, {
                        "name": "[Intelligence|知性]", "values": [["59", 0]],
                    }],
                    "sockets": [{"sColour": "R", "group": 0}],
                    "explicitMods": [{
                        "description": "[Armour|アーマー] +77",
                        "mods": [{"tier": "P1", "name": "強固な"}],
                    }, {
                        "description": "最大[EnergyShield|エナジーシールド] +25",
                        "mods": [{"tier": "P1", "name": "輝く"}],
                    }, {
                        "description": (
                            "[Armour|アーマー]および"
                            "[EnergyShield|エナジーシールド]が85%増加する"
                        ),
                        "mods": [{"tier": "P4", "name": "防護の"}],
                    }, {
                        "description": (
                            "見つかる[ItemRarity|アイテムのレアリティ]が16%増加する"
                        ),
                        "mods": [{"tier": "S1", "name": "収集の"}],
                    }, {
                        "description": "[Resistances|耐性] +32%",
                        "mods": [{"tier": "S1", "name": "快速の"}],
                    }, {
                        "description": (
                            "受ける[Freeze|凍結]の持続時間が60%減少する"
                        ),
                        "mods": [{"tier": "S1", "name": "解凍の"}],
                    }],
                    "corrupted": True,
                },
            }],
        }

    result = search_prices_authenticated(
        item, "Standard", browser_request=fake_browser_request,
    )

    detail = result.listings[0].item_detail
    assert result.authenticated is True
    assert detail is not None
    assert detail.name == "忠義者のレギンス"
    assert detail.icon_url == "https://web.poecdn.com/item.png"
    assert detail.properties == (
        "品質: +6%", "アーマー: 280", "エナジーシールド: 110",
    )
    assert detail.requirements == ("筋力: 65", "知性: 59")
    assert detail.sockets == (("R", 0),)
    assert [(mod.text, mod.kind, mod.tier) for mod in detail.mods] == [
        ("アーマー +77", "explicit", "P1"),
        ("最大エナジーシールド +25", "explicit", "P1"),
        ("アーマーおよびエナジーシールドが85%増加する", "explicit", "P4"),
        ("見つかるアイテムのレアリティが16%増加する", "explicit", "S1"),
        ("耐性 +32%", "explicit", "S1"),
        ("受ける凍結の持続時間が60%減少する", "explicit", "S1"),
    ]
    assert not any(
        "[" in text or "|" in text
        for text in (*detail.properties, *detail.requirements,
                     *(mod.text for mod in detail.mods))
    )
    assert detail.states == ("コラプト",)


def test_anonymous_price_search_drops_item_details(monkeypatch):
    item = parse_item_text(_unique_fixture()["text"])
    calls = []

    def fake_cached_request(url, payload=None, **_options):
        calls.append((url, payload))
        if "/search/" in url:
            return ({"id": "query", "result": ["listing-1"], "total": 1}, {}, False)
        return ({"result": [{
            "listing": {"price": {"amount": 4, "currency": "divine"}},
            "item": {
                "name": "English Item",
                "baseType": "English Base",
                "explicitMods": [{"description": "English modifier"}],
            },
        }]}, {}, False)

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )

    result = search_prices(item, "Standard")

    assert result.authenticated is False
    assert result.listings[0].item_detail is None
    assert len(calls) == 2


def test_poe2_price_search_cancelled_before_post_sends_no_request(monkeypatch):
    item = parse_item_text(_unique_fixture()["text"])
    cached_request = []

    def fake_cached_request(*args, **kwargs):
        cached_request.append((args, kwargs))
        raise AssertionError("cancelled search must not send POST")

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )
    with pytest.raises(TradeSearchCancelled):
        search_prices(item, "Standard", cancelled=lambda: True)

    assert cached_request == []


def test_poe2_price_search_cancelled_after_post_skips_fetch(monkeypatch):
    item = parse_item_text(_unique_fixture()["text"])
    cancelled = False
    calls = []

    def fake_cached_request(url, payload=None, **kwargs):
        nonlocal cancelled
        calls.append((url, payload, kwargs))
        assert "/search/" in url
        cancelled = True
        return {
            "id": "stale-query",
            "result": ["listing-1"],
        }, {}, False

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )
    with pytest.raises(TradeSearchCancelled):
        search_prices(item, "Standard", cancelled=lambda: cancelled)

    assert len(calls) == 1
    assert calls[0][2]["prevent_queue"] is True


def test_poe2_single_search_with_cancellation_check_keeps_normal_request_count(
    monkeypatch,
):
    item = parse_item_text(_unique_fixture()["text"])
    calls = []

    def fake_cached_request(url, payload=None, **kwargs):
        calls.append((url, kwargs))
        assert kwargs["cancelled"]() is False
        if "/search/" in url:
            assert kwargs["prevent_queue"] is True
            return {"id": "current-query", "result": ["listing-1"]}, {}, False
        return {"result": []}, {}, False

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json", fake_cached_request,
    )
    result = search_prices(item, "Standard", cancelled=lambda: False)

    assert result.query_id == "current-query"
    assert len(calls) == 2
    assert sum("/search/" in url for url, _kwargs in calls) == 1
    assert sum("/fetch/" in url for url, _kwargs in calls) == 1


def test_poe2_leagues_use_realm_specific_endpoint_and_auto_select_current_softcore(
    monkeypatch,
):
    requested_urls = []

    def fake_cached_request(url):
        requested_urls.append(url)
        return ({"result": [
            {"id": "Forbidden Rites", "realm": "poe2"},
            {"id": "HC Forbidden Rites", "realm": "poe2"},
            {"id": "Runes of Aldur", "realm": "poe2"},
            {"id": "HC Runes of Aldur", "realm": "poe2"},
            {"id": "Standard", "realm": "poe2"},
            {"id": "PoE1 League", "realm": "pc"},
        ]}, {}, False)

    monkeypatch.setattr(
        "src.poetore.poe2.trade._cached_request_json",
        fake_cached_request,
    )
    leagues = available_pc_leagues()
    assert requested_urls == [
        "https://www.pathofexile.com/api/trade2/data/leagues?realm=poe2",
    ]
    assert [row.id for row in leagues] == [
        "Forbidden Rites", "HC Forbidden Rites", "Runes of Aldur",
        "HC Runes of Aldur", "Standard",
    ]
    assert leagues[1].hardcore
    assert default_pc_league(leagues) == "Forbidden Rites"


def test_poe2_leagues_retry_alternate_endpoint_when_primary_is_incomplete(monkeypatch):
    requested_urls = []

    def fake_cached_request(url):
        requested_urls.append(url)
        if url.endswith("?realm=poe2"):
            return ({"result": [
                {"id": "Standard", "realm": "poe2"},
                {"id": "Hardcore", "realm": "poe2"},
            ]}, {}, False)
        return ({"result": [
            {"id": "Forbidden Rites", "realm": "poe2"},
            {"id": "Standard", "realm": "poe2"},
            {"id": "PoE1 League", "realm": "pc"},
        ]}, {}, False)

    monkeypatch.setattr(poe2_trade, "_cached_request_json", fake_cached_request)
    leagues = available_pc_leagues()

    assert requested_urls == [poe2_trade.LEAGUES_URL, poe2_trade.ALTERNATE_LEAGUES_URL]
    assert [league.id for league in leagues] == ["Forbidden Rites", "Standard"]


def test_poe2_leagues_retry_alternate_endpoint_after_primary_error(monkeypatch):
    requested_urls = []

    def fake_cached_request(url):
        requested_urls.append(url)
        if url.endswith("?realm=poe2"):
            raise TimeoutError("maintenance")
        return ({"result": [
            {"id": "Recovered League", "realm": "poe2"},
            {"id": "Standard", "realm": "poe2"},
        ]}, {}, False)

    monkeypatch.setattr(poe2_trade, "_cached_request_json", fake_cached_request)

    assert [league.id for league in available_pc_leagues()] == [
        "Recovered League", "Standard",
    ]
    assert requested_urls == [poe2_trade.LEAGUES_URL, poe2_trade.ALTERNATE_LEAGUES_URL]


def test_poe2_leagues_keep_last_good_list_when_both_endpoints_are_incomplete(monkeypatch):
    previous = (poe2_trade.TradeLeague("Remembered League"),)
    monkeypatch.setattr(poe2_trade, "_last_known_good_leagues", previous)
    monkeypatch.setattr(
        poe2_trade,
        "_cached_request_json",
        lambda _url: ({"result": [{"id": "Standard", "realm": "poe2"}]}, {}, False),
    )

    assert available_pc_leagues() == previous


def test_poe2_manual_league_refresh_bypasses_local_response_cache(monkeypatch):
    requested_urls = []

    def fake_request(url):
        requested_urls.append(url)
        return ({"result": [
            {"id": "Fresh League", "realm": "poe2"},
            {"id": "Standard", "realm": "poe2"},
        ]}, {})

    monkeypatch.setattr(poe2_trade, "_request_json", fake_request)
    monkeypatch.setattr(
        poe2_trade,
        "_cached_request_json",
        lambda _url: pytest.fail("manual refresh must bypass the local cache"),
    )

    leagues = available_pc_leagues(force_refresh=True)

    assert requested_urls == [poe2_trade.LEAGUES_URL]
    assert [league.id for league in leagues] == ["Fresh League", "Standard"]


def test_mageblood_option_stats_use_trade2_pipe_suffix_ids():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "mageblood_ja.txt").read_text(
        encoding="utf-8"
    )
    payload = build_search_query(parse_item_text(text))
    filters = payload["query"]["stats"][0]["filters"]
    legacy = [row for row in filters if row["id"].startswith("explicit.stat_264262054|")]
    assert [row["id"] for row in legacy] == [
        "explicit.stat_264262054|3", "explicit.stat_264262054|11",
        "explicit.stat_264262054|4", "explicit.stat_264262054|8",
    ]
    assert all("value" not in row for row in legacy)


def _mageblood_with_legacies(*names: str) -> ParsedItem:
    text = (Path(__file__).parent / "fixtures" / "poe2" / "mageblood_ja.txt").read_text(
        encoding="utf-8"
    )
    lines = text.splitlines()
    indexes = [
        index for index, line in enumerate(lines)
        if "の遺産 — スケールできない値" in line and not line.startswith("全ての")
    ]
    assert len(indexes) == len(names) == 4
    for index, name in zip(indexes, names, strict=True):
        lines[index] = f"{name}(アメジスト-トパーズ)の遺産 — スケールできない値"
    return parse_item_text("\n".join(lines))


@pytest.mark.parametrize(
    ("names", "expected_count_value", "expected_count_rows"),
    (
        (("ビスマス", "シルバー", "ダイアモンド", "水銀"), None, 0),
        (("ビスマス", "ビスマス", "シルバー", "ダイアモンド"), {"min": 7}, 9),
        (("ビスマス", "ビスマス", "ビスマス", "水銀"), {"min": 4}, 6),
        (("ビスマス", "ビスマス", "水銀", "水銀"), {"min": 4}, 6),
        (("ビスマス", "ビスマス", "ビスマス", "ビスマス"), None, 0),
    ),
)
def test_mageblood_duplicate_legacy_slots_use_trade2_count_semantics(
    names, expected_count_value, expected_count_rows,
):
    stats = build_search_query(_mageblood_with_legacies(*names))["query"]["stats"]
    count = [group for group in stats if group["type"] == "count"]

    if expected_count_value is None:
        assert count == []
    else:
        assert len(count) == 1
        assert count[0]["value"] == expected_count_value
        assert len(count[0]["filters"]) == expected_count_rows

    direct_legacy = [
        row for row in stats[0]["filters"]
        if row["id"].startswith("explicit.stat_264262054|")
    ]
    assert len({row["id"] for row in direct_legacy}) == len(direct_legacy)
    if len(set(names)) == 1:
        assert direct_legacy == [{
            "id": "explicit.stat_264262054|3", "value": {"min": 4},
        }]


@pytest.mark.parametrize(
    ("names", "disabled_stat_id", "expected_value", "expected_filter_value"),
    (
        (
            ("ビスマス", "ビスマス", "シルバー", "ダイアモンド"),
            "explicit.stat_264262054|4", {"min": 1}, {"min": 2},
        ),
        (
            ("ビスマス", "ビスマス", "ビスマス", "水銀"),
            "explicit.stat_264262054|8", {"min": 2, "max": 2},
            {"min": 1, "max": 3},
        ),
    ),
)
def test_mageblood_partial_legacy_selection_keeps_all_official_duplicate_options(
    names, disabled_stat_id, expected_value, expected_filter_value,
):
    item = _mageblood_with_legacies(*names)
    rows = tuple(
        replace(row, enabled=False) if row.stat_id == disabled_stat_id else row
        for row in poe2_trade_filters(item)
    )
    count = build_search_query(item, stat_filters=rows)["query"]["stats"][1]

    assert count["type"] == "count"
    assert count["value"] == expected_value
    assert {row["id"] for row in count["filters"]} == {
        f"explicit.stat_264262054|{option}" for option in range(1, 15)
    }
    assert all(row["value"] == expected_filter_value for row in count["filters"])


def test_mageblood_disabling_every_legacy_removes_the_duplicate_constraint():
    item = _mageblood_with_legacies("ビスマス", "ビスマス", "ビスマス", "水銀")
    rows = tuple(
        replace(row, enabled=False)
        if row.stat_id.startswith("explicit.stat_264262054|") else row
        for row in poe2_trade_filters(item)
    )

    stats = build_search_query(item, stat_filters=rows)["query"]["stats"]

    assert all(group["type"] != "count" for group in stats)
    assert not any(
        row["id"].startswith("explicit.stat_264262054|")
        for group in stats for row in group["filters"]
    )


def test_reported_rare_gloves_send_chaos_resistance_to_trade2():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "rare_gloves_ja.txt").read_text(
        encoding="utf-8"
    )
    payload = build_search_query(parse_item_text(text))
    filters = payload["query"]["stats"][0]["filters"]
    chaos = next(row for row in filters if row["id"] == "explicit.stat_2923486259")
    assert chaos["value"] == {"min": 15.0}


@pytest.mark.parametrize(
    "text",
    [
        """アイテムクラス: セプター
レアリティ: ノーマル
上質な 神殿のセプター
--------
品質: +6% (augmented)
スピリット: 100
--------
装備条件：レベル 26, 17 筋力, 38 知性
--------
アイテムレベル: 77
--------
スキルを付与: レベル18 ピュリティオブアイス""",
        """Item Class: Sceptres
Rarity: Normal
Superior Shrine Sceptre
--------
Quality: +6% (augmented)
Spirit: 100
--------
Requires: Level 26, 17 Str, 38 Int
--------
Item Level: 77
--------
Grants Skill: Level 18 Purity of Ice""",
    ],
)
def test_reported_superior_normal_sceptre_uses_underlying_trade2_base(text):
    item = parse_item_text(text)
    rows = poe2_trade_filters(item)
    query = build_search_query(item, stat_filters=rows)["query"]

    assert (item.base_type, item.category, item.rarity) == (
        "Shrine Sceptre", "sceptre", "normal",
    )
    assert query["type"] == "Shrine Sceptre"
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "normal",
    }
    assert query["filters"]["equipment_filters"]["filters"]["spirit"] == {
        "min": 100.0,
    }


@pytest.mark.parametrize("level", [18, 19, 20])
def test_chiming_staff_exposes_every_sigil_level_as_a_mod_filter(level):
    text = """アイテムクラス: スタッフ
レアリティ: マジック
青い 熟達者の 鐘鳴のスタッフ
--------
装備条件：レベル 56, 29 (augmented) 知性
--------
アイテムレベル: 82
--------
スキルを付与: レベルLEVEL シギルオブパワー
--------
{ プレフィックスモッド「青い」 (ティア: 1) — マナ }
最大マナ +319(299-328)
{ サフィックスモッド 「熟達者の」 (ティア: 1) }
要求能力値が35%減少する""".replace("LEVEL", str(level))

    item = parse_item_text(text)
    rows = {row.stat_id: row for row in poe2_trade_filters(item)}

    assert item.base_type == "Chiming Staff"
    assert rows["skill.sigil_of_power"].kind == "skill"
    assert rows["skill.sigil_of_power"].read_value == level
    assert rows["skill.sigil_of_power"].enabled is True
    assert rows["skill.sigil_of_power"].hidden_reason == ""


def test_non_chiming_granted_skill_is_a_visible_checked_mod_filter():
    text = """アイテムクラス: セプター
レアリティ: ノーマル
神殿のセプター
--------
アイテムレベル: 82
--------
スキルを付与: レベル20 シギルオブパワー"""

    item = parse_item_text(text)

    skill = next(
        row for row in poe2_trade_filters(item)
        if row.stat_id == "skill.sigil_of_power"
    )
    assert skill.kind == "skill"
    assert skill.read_value == 20
    assert skill.enabled is True
    assert skill.hidden_reason == ""


def test_base_granted_skill_without_trade_stat_is_not_displayed_or_searched():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "skysliver_ja.txt")
        .read_text(encoding="utf-8")
    )
    rows = poe2_trade_filters(item)
    assert not any(row.kind == "skill" for row in rows)
    query = build_search_query(
        item, stat_filters=rows, exact_base_type=False,
    )["query"]
    assert "type" not in query
    assert not any(
        row["id"].startswith("skill.")
        for group in query["stats"] for row in group["filters"]
    )


def test_level_less_granted_skill_with_trade_stat_is_visible_but_unchecked():
    item = parse_item_text("""アイテムクラス: バックラー
レアリティ: マジック
古代のバックラー
--------
ブロック率: 20%
回避力: 178
--------
装備条件：レベル 75, 107 器用さ
--------
アイテムレベル: 75
--------
スキルを付与: パリィ""")
    rows = poe2_trade_filters(item)
    skill = next(row for row in rows if row.stat_id == "skill.parry")

    assert skill.text == "スキルを付与: パリィ"
    assert skill.read_value is None
    assert skill.enabled is False
    assert skill.hidden_reason == ""

    query = build_search_query(item, stat_filters=rows)["query"]
    assert not any(
        row["id"] == "skill.parry"
        for group in query["stats"] for row in group["filters"]
    )


def test_chernobogs_pillar_omits_unindexed_raise_shield_by_default():
    item = parse_item_text(CHERNOBOGS_PILLAR_FIXTURE.read_text(encoding="utf-8"))
    rows = poe2_trade_filters(item)
    skill = next(row for row in rows if row.stat_id == "skill.shield_block")
    query = build_search_query(item, stat_filters=rows)["query"]
    sent_ids = {
        row["id"]
        for group in query["stats"] for row in group["filters"]
    }

    assert (item.name, item.base_type) == (
        "Chernobog's Pillar", "Blacksteel Tower Shield",
    )
    assert skill.read_value is None
    assert skill.enabled is False
    assert "skill.shield_block" not in sent_ids
    assert {
        "explicit.stat_1062208444",
        "explicit.stat_3372524247",
        "explicit.stat_2923486259",
        "explicit.stat_915769802",
    } <= sent_ids


def test_absent_amulet_exposes_low_level_rhoa_mount_from_actual_copy_text():
    item = parse_item_text("""アイテムクラス: アミュレット
レアリティ: ノーマル
不在のアミュレット
--------
装備条件：レベル 58
--------
アイテムレベル: 65
--------
{ 暗黙モッド }
プレフィックスモッド -1個
サフィックスモッド -1個
--------
スキルを付与: レベル14 ロアマウント
--------
我らは永遠に生まれぬ者たちを掴む……
--------
メモ: ~b/o 10 chaos""")

    rows = {row.stat_id: row for row in poe2_trade_filters(item)}
    skill = rows["skill.summon_rhoa_mount"]

    assert item.base_type == "Absent Amulet"
    assert skill.text == "スキルを付与: レベル14 ロアマウント"
    assert skill.kind == "skill"
    assert skill.read_value == 14
    assert skill.enabled is True
    assert skill.hidden_reason == ""

    sent = build_search_query(
        item, stat_filters=tuple(rows.values()),
    )["query"]["stats"][0]["filters"]
    assert {row["id"]: row for row in sent}["skill.summon_rhoa_mount"] == {
        "id": "skill.summon_rhoa_mount",
        "value": {"min": 14.0},
    }


def test_multi_value_trade_stats_use_same_arithmetic_mean_as_ee2():
    assert trade_stat_value((25.0, 39.0)) == 32.0
    assert trade_stat_value((1.0, 3.0, 5.0, 7.0)) == 4.0
    assert trade_stat_value((8.0,)) == 8.0
    assert trade_stat_value(()) is None


def test_actual_augment_socket_count_is_not_clamped_to_normal_limit():
    item = ParsedItem(
        item_class="Body Armours", rarity="rare", name="Test", base_type="Test Base",
        category="body_armour", properties={"Sockets": "S S S"}, augment_count=1,
    )

    assert empty_augment_socket_count(item) == 2
    assert augment_socket_edit_counts(item) == (
        (2, "空き2個に追加"),
        (3, "全3個を置換"),
    )


def test_virtual_range_augment_uses_arithmetic_mean(monkeypatch):
    monkeypatch.setattr(poe2_trade, "augment_entries", lambda: ({
        "ref_name": "Desert Rune",
        "names": {"en": "Desert Rune", "ja": "砂漠のルーン"},
        "effects": ({
            "categories": ["Bow"],
            "text": {"en": "Adds # to # Fire Damage", "ja": "#から#の火ダメージを追加する"},
            "values": [7, 11],
            "trade_ids": ["rune.stat_709508406"],
        },),
    },))
    item = ParsedItem(
        item_class="Bows", rarity="rare", name="Test", base_type="Test Bow",
        category="bow", properties={"Sockets": "S S"},
    )

    rows = virtual_augment_filters(item, "Desert Rune")

    assert len(rows) == 1
    assert rows[0].min_value == 18.0
    assert rows[0].read_value == 18.0


def test_reported_rare_spear_sends_flat_damage_average_and_optional_quality():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "rare_spear_ja.txt").read_text(
        encoding="utf-8"
    )
    item = parse_item_text(text)
    without_quality = build_search_query(item)
    flat = next(
        row for row in without_quality["query"]["stats"][0]["filters"]
        if row["id"] == "explicit.stat_1940865751"
    )
    assert flat["value"] == {"min": 32.0}
    type_filters = without_quality["query"]["filters"]["type_filters"]["filters"]
    assert "ilvl" not in type_filters
    assert type_filters["rarity"] == {"option": "nonunique"}

    with_item_level = build_search_query(item, item_level_min=80, item_level_max=84)
    assert with_item_level["query"]["filters"]["type_filters"]["filters"]["ilvl"] == {
        "min": 80, "max": 84,
    }

    with_quality = build_search_query(item, quality_min=20)
    assert with_quality["query"]["filters"]["type_filters"]["filters"]["quality"] == {
        "min": 20
    }


@pytest.mark.parametrize(
    "properties",
    (
        {
            "物理ダメージ": "29-53",
            "火ダメージ": "19-29 (fire)",
            "冷気ダメージ": "10-20 (cold)",
            "雷ダメージ": "1-9 (lightning)",
            "混沌ダメージ": "7-11 (chaos)",
            "秒間アタック回数": "1.60",
        },
        {
            "Physical Damage": "29-53",
            "Fire Damage": "19-29 (fire)",
            "Cold Damage": "10-20 (cold)",
            "Lightning Damage": "1-9 (lightning)",
            "Chaos Damage": "7-11 (chaos)",
            "Attacks per Second": "1.60",
        },
    ),
)
def test_poe2_individual_damage_properties_include_chaos_in_total_dps(
    properties,
):
    item = ParsedItem(
        item_class="Spears", rarity="rare", name="Test Spear",
        base_type="Seaglass Spear", category="spear", properties=properties,
    )

    rows = {row.stat_id: row for row in poe2_trade_filters(item)}
    assert rows["property.physical_dps"].read_value == pytest.approx(78.72)
    assert rows["property.elemental_dps"].read_value == pytest.approx(70.4)
    assert poe2_chaos_dps(item) == pytest.approx(14.4)
    assert rows["property.total_dps"].read_value == pytest.approx(163.52)
    assert rows["property.total_dps"].enabled is True
    assert rows["property.physical_dps"].enabled is False
    assert rows["property.elemental_dps"].enabled is True

    payload = build_search_query(item, stat_filters=tuple(rows.values()))
    equipment = payload["query"]["filters"]["equipment_filters"]["filters"]
    assert equipment["dps"]["min"] == pytest.approx(163.52)
    assert "pdps" not in equipment
    assert equipment["edps"]["min"] == pytest.approx(70.4)


def test_poe2_chaos_only_weapon_uses_searchable_total_dps():
    item = ParsedItem(
        item_class="Daggers", rarity="rare", name="Test Dagger",
        base_type="Ritual Dagger", category="dagger",
        properties={
            "混沌ダメージ": "7-11 (chaos)",
            "秒間アタック回数": "1.60",
        },
    )

    rows = {row.stat_id: row for row in poe2_trade_filters(item)}
    assert rows["property.total_dps"].read_value == pytest.approx(14.4)
    assert rows["property.total_dps"].enabled is True
    assert "property.elemental_dps" not in rows

    payload = build_search_query(item, stat_filters=tuple(rows.values()))
    equipment = payload["query"]["filters"]["equipment_filters"]["filters"]
    assert equipment["dps"]["min"] == pytest.approx(14.4)
    assert "edps" not in equipment


def test_poe2_chaos_damage_counts_when_deciding_if_pdps_is_dominant():
    item = ParsedItem(
        item_class="Spears", rarity="rare", name="Test Spear",
        base_type="Seaglass Spear", category="spear",
        properties={
            "物理ダメージ": "10-20",
            "混沌ダメージ": "100-200 (chaos)",
            "秒間アタック回数": "1.00",
        },
    )

    rows = {row.stat_id: row for row in poe2_trade_filters(item)}
    assert rows["property.total_dps"].read_value == pytest.approx(168.0)
    assert rows["property.physical_dps"].enabled is False
    assert rows["property.physical_dps"].hidden_reason


def test_poe2_single_elemental_damage_property_enables_edps_filter():
    item = ParsedItem(
        item_class="Spears", rarity="rare", name="Test Spear",
        base_type="Seaglass Spear", category="spear",
        properties={
            "火ダメージ": "19-29 (fire)",
            "秒間アタック回数": "1.60",
        },
    )
    rows = poe2_trade_filters(item)
    edps = next(row for row in rows if row.stat_id == "property.elemental_dps")
    assert edps.read_value == pytest.approx(38.4)
    assert edps.enabled is True

    payload = build_search_query(item, stat_filters=rows)
    equipment = payload["query"]["filters"]["equipment_filters"]["filters"]
    assert equipment["edps"]["min"] == pytest.approx(38.4)


def test_reported_rare_body_armour_sends_only_category_selected_local_stat():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "rare_body_armour_ja.txt").read_text(
        encoding="utf-8"
    )
    payload = build_search_query(parse_item_text(text))
    filters = payload["query"]["stats"][0]["filters"]
    evasion = [row for row in filters if row["id"] == "explicit.stat_124859000"]
    assert evasion == [
        {"id": "explicit.stat_124859000", "value": {"min": 105.0}},
        {"id": "explicit.stat_124859000", "value": {"min": 40.0}},
    ]
    assert all(row["id"] != "explicit.stat_2106365538" for row in filters)


def test_reported_unique_skysliver_sends_local_attack_speed_to_trade2():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "skysliver_ja.txt").read_text(
        encoding="utf-8"
    )
    payload = build_search_query(parse_item_text(text))
    filters = payload["query"]["stats"][0]["filters"]

    assert any(row["id"] == "explicit.stat_210067635" for row in filters)
    assert all(row["id"] != "explicit.stat_681332047" for row in filters)


def test_poe2_filter_ignores_audit_alternatives_in_normal_search():
    row = TradeStatFilter(
        "explicit.stat_124859000", "回避力が増加する", 90, "explicit",
        enabled=True, max_value=120,
        alternative_stat_ids=("explicit.stat_2106365538",),
    )
    assert _stat_groups_from_filters((row,)) == [
        {"type": "and", "filters": [
            {"id": "explicit.stat_124859000", "value": {"min": 90, "max": 120}},
        ]},
    ]
    assert _stat_groups_from_filters((row.__class__(
        **{**row.__dict__, "enabled": False}
    ),)) == [{"type": "and", "filters": []}]


def _phase45_item(filename: str):
    text = (Path(__file__).parent / "fixtures" / "poe2" / filename).read_text(
        encoding="utf-8"
    )
    return parse_item_text(text)


def _phase45_rows(item):
    modifier_rows = tuple(
        TradeStatFilter(
            mod.stat_id, mod.text, trade_stat_value(mod.values), mod.kind,
            enabled=True, ref=mod.ref, confidence=mod.confidence,
        )
        for mod in item.modifiers if mod.stat_id
    )
    property_rows = tuple(
        row.__class__(**{**row.__dict__, "enabled": True})
        for row in poe2_search_filters(item)
    )
    return modifier_rows + property_rows


def _phase6_items():
    rows = json.loads(PHASE6_FIXTURES.read_text(encoding="utf-8"))["fixtures"]
    return {row["id"]: (row, parse_item_text(row["text"])) for row in rows}


def test_phase6_special_categories_build_exact_trade2_queries():
    for row, item in _phase6_items().values():
        payload = build_search_query(item, stat_filters=_phase45_rows(item))
        assert payload["query"]["type"] == row["base_type"]
        assert payload["query"]["filters"]["type_filters"]["filters"]["category"] == {
            "option": row["trade_category"],
        }
        if "name" in row:
            assert payload["query"]["name"] == row["name"]


def test_phase6_relic_barya_and_ultimatum_send_dedicated_filters():
    items = {key: item for key, (_row, item) in _phase6_items().items()}

    relic = build_search_query(items["sanctum_relic"], stat_filters=_phase45_rows(items["sanctum_relic"]))
    assert relic["query"]["stats"][0]["filters"] == [
        {"id": "sanctum.stat_4057192895", "value": {"min": 5.0}},
    ]

    barya_rows = poe2_search_filters(items["djinn_barya"])
    barya_area = next(row for row in barya_rows if row.stat_id == "property.area_level")
    assert barya_area.enabled
    assert barya_area.exact
    barya = build_search_query(items["djinn_barya"], stat_filters=barya_rows)
    assert barya["query"]["filters"]["misc_filters"]["filters"]["area_level"] == {
        "min": 80.0,
    }

    ultimatum_rows = poe2_search_filters(items["inscribed_ultimatum"])
    assert all(row.stat_id != "property.ultimatum_hint" for row in ultimatum_rows)
    ultimatum = build_search_query(items["inscribed_ultimatum"], stat_filters=ultimatum_rows)
    assert ultimatum["query"]["filters"]["misc_filters"]["filters"]["area_level"] == {
        "min": 80.0,
    }

    tablet_rows = poe2_trade_filters(items["normal_tablet"])
    uses = next(row for row in tablet_rows if row.stat_id == "pseudo.pseudo_number_of_uses_remaining")
    assert (uses.min_value, uses.enabled) == (10.0, True)
    tablet = build_search_query(items["normal_tablet"], stat_filters=tablet_rows)
    assert {"id": "pseudo.pseudo_number_of_uses_remaining", "value": {"min": 10.0}} in (
        tablet["query"]["stats"][0]["filters"]
    )


def test_phase7_weapon_and_armour_calculated_properties_use_trade2_equipment_filters():
    fixtures = Path(__file__).parent / "fixtures" / "poe2"
    spear = parse_item_text((fixtures / "rare_spear_ja.txt").read_text(encoding="utf-8"))
    spear_rows = poe2_trade_filters(spear)
    assert [row.kind for row in spear_rows[:3]] == ["property"] * 3
    ordinary_affixes = [
        row.affix for row in spear_rows
        if row.kind == "explicit" and not row.provenance_tags
    ]
    assert ordinary_affixes == ["prefix", "prefix", "suffix"]
    spear_query = build_search_query(spear, stat_filters=spear_rows)
    sent_ids = {
        row["id"]
        for group in spear_query["query"]["stats"]
        for row in group["filters"]
    }
    assert {
        row.stat_id for row in spear_rows
        if row.enabled and row.affix in {"prefix", "suffix"}
        and row.stat_id.startswith("explicit.")
    } <= sent_ids
    by_id = {row.stat_id: row for row in spear_rows}
    assert by_id["property.physical_dps"].enabled
    assert by_id["property.physical_dps"].read_value == pytest.approx(241.325)
    assert by_id["property.physical_dps"].min_value == pytest.approx(241.325)
    assert not by_id["property.aps"].enabled
    equipment = spear_query["query"]["filters"]["equipment_filters"]["filters"]
    assert equipment["pdps"]["min"] == pytest.approx(241.325)
    assert "aps" not in equipment

    armour = parse_item_text((fixtures / "rare_body_armour_ja.txt").read_text(encoding="utf-8"))
    armour_rows = poe2_trade_filters(armour)
    evasion = next(row for row in armour_rows if row.stat_id == "property.evasion")
    assert evasion.enabled
    assert evasion.read_value == pytest.approx(3090.0)
    armour_query = build_search_query(armour, stat_filters=armour_rows)
    assert (
        armour_query["query"]["filters"]["equipment_filters"]["filters"]["ev"]["min"]
        == pytest.approx(3090.0)
    )


def test_phase7_single_chaos_mod_selects_awakened_pseudo_and_keeps_direct_optional():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "rare_body_armour_ja.txt").read_text(
            encoding="utf-8"
        )
    )
    rows = poe2_trade_filters(item)
    direct = next(row for row in rows if row.stat_id == "explicit.stat_2923486259")
    assert not direct.enabled
    pseudo = next(
        row for row in rows
        if row.stat_id == "pseudo.pseudo_total_chaos_resistance"
    )
    assert pseudo.enabled
    query = build_search_query(item, stat_filters=rows)
    sent = query["query"]["stats"][0]["filters"]
    assert not any(row["id"] == "explicit.stat_2923486259" for row in sent)
    assert any(row["id"] == "pseudo.pseudo_total_chaos_resistance" for row in sent)


def test_phase7_elemental_and_life_pseudos_sum_shared_sources_once():
    item = ParsedItem(
        item_class="Rings", rarity="rare", name="Test", base_type="Prismatic Ring",
        category="ring", modifiers=(
            ItemModifier("all res", (10.0,), ref="#% to all Elemental Resistances", stat_id="explicit.all"),
            ItemModifier("fire res", (15.0,), ref="#% to Fire Resistance", stat_id="explicit.fire"),
            ItemModifier("life", (100.0,), ref="# to maximum Life", stat_id="explicit.life"),
            ItemModifier("strength", (20.0,), ref="# to Strength", stat_id="explicit.str"),
        ),
    )
    rows = poe2_trade_filters(item)
    by_id = {row.stat_id: row for row in rows}
    assert by_id["pseudo.pseudo_total_elemental_resistance"].min_value == 45.0
    assert by_id["pseudo.pseudo_total_life"].min_value == 140.0
    assert by_id["pseudo.pseudo_total_elemental_resistance"].enabled
    assert by_id["pseudo.pseudo_total_life"].enabled
    assert not by_id["explicit.all"].enabled
    assert not by_id["explicit.fire"].enabled
    assert not by_id["explicit.life"].enabled
    assert not by_id["explicit.str"].enabled


def test_poe2_ee2_defaults_select_spirit_but_not_reload_or_granted_skill():
    item = ParsedItem(
        item_class="Sceptres", rarity="rare", name="Test", base_type="Test Sceptre",
        category="sceptre", properties={
            "Spirit": "100", "Runic Ward": "80", "Reload Time": "0.70 Seconds",
        }, modifiers=(
            ItemModifier(
                "Grants Skill: Test Skill", (), kind="explicit",
                stat_id="explicit.granted_skill",
            ),
        ),
    )
    by_id = {row.stat_id: row for row in poe2_trade_filters(item)}

    assert by_id["property.spirit"].enabled
    assert by_id["property.runic_ward"].enabled
    assert not by_id["property.reload_time"].enabled
    assert not by_id["explicit.granted_skill"].enabled


@pytest.mark.parametrize(
    ("category", "enabled"),
    [
        ("one_axe", True), ("two_axe", True),
        ("one_sword", True), ("two_sword", True),
        ("one_mace", True), ("two_mace", True),
        ("bow", True), ("crossbow", True), ("spear", True),
        ("flail", True), ("quarterstaff", True),
        ("staff", False), ("wand", False), ("sceptre", False),
        ("dagger", False),
    ],
)
def test_poe2_physical_dps_default_matches_ee2_weapon_categories(category, enabled):
    item = ParsedItem(
        item_class="Weapons", rarity="rare", name="Test Weapon",
        base_type="Test Base", category=category,
        properties={
            "物理ダメージ": "50-100",
            "秒間アタック回数": "1.00",
        },
    )

    row = next(
        row for row in poe2_trade_filters(item)
        if row.stat_id == "property.physical_dps"
    )
    assert row.enabled is enabled


def test_trap_weapon_query_uses_official_category_and_default_physical_dps():
    text = (
        Path(__file__).parent / "fixtures" / "poe2" / "rare_clockwork_trap_ja.txt"
    ).read_text(encoding="utf-8")
    item = parse_item_text(text)
    rows = poe2_trade_filters(item)
    by_id = {row.stat_id: row for row in rows}
    query = build_search_query(item, stat_filters=rows)["query"]

    assert query["type"] == "Clockwork Trap"
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "weapon.trap",
    }
    assert by_id["property.physical_dps"].enabled
    assert by_id["implicit.stat_4001105802"].read_value == 1


@pytest.mark.parametrize(
    ("ref", "tier", "enabled"),
    [
        ("# to Spirit", 1, True),
        ("# to Spirit", 2, False),
        ("# to Level of all Spell Skills", 1, True),
        ("# to Level of all Melee Skills", 1, True),
        ("# to Level of all Minion Skills", 1, True),
        ("# to Level of all Projectile Skills", 1, True),
        ("# to Level of all Fire Spell Skills", 1, True),
        ("+# to Level of all Tornado Shot Skills", 1, True),
        ("# to Level of all Spell Skills", 2, False),
        ("Skills deal #% increased Damage", 1, False),
        ("#% increased Spirit", 1, False),
    ],
)
def test_poe2_finished_search_enables_only_priority_t1_direct_mods(ref, tier, enabled):
    item = ParsedItem(
        item_class="Amulets", rarity="rare", name="Test Amulet",
        base_type="Test Base", category="amulet",
        modifiers=(ItemModifier(
            "テストMod", (3,), kind="explicit", ref=ref,
            stat_id="explicit.test", tier=tier,
        ),),
    )

    row = next(row for row in poe2_trade_filters(item) if row.stat_id == "explicit.test")
    assert row.enabled is enabled


def test_poe2_finished_search_enables_t1_fractured_spirit_after_normalization():
    item = ParsedItem(
        item_class="Amulets", rarity="rare", name="Test Amulet",
        base_type="Gold Amulet", category="amulet", flags=("fractured",),
        modifiers=(ItemModifier(
            "スピリット +50", (50,), kind="fractured", ref="# to Spirit",
            stat_id="fractured.stat_3981240776", tier=1,
        ),),
    )

    row = next(
        row for row in poe2_trade_filters(item)
        if row.stat_id == "explicit.stat_3981240776"
    )
    assert row.kind == "explicit"
    assert row.provenance_tags == ("fractured",)
    assert row.enabled
    sent = build_search_query(
        item, stat_filters=poe2_trade_filters(item),
    )["query"]["stats"][0]["filters"]
    assert sent == [{
        "id": "explicit.stat_3981240776",
        "value": {"min": 50.0},
    }]


def test_poe2_unique_fixed_direct_mod_is_a_hidden_candidate():
    item = ParsedItem(
        item_class="Belts", rarity="unique", name="Test", base_type="Heavy Belt",
        category="belt", modifiers=(
            ItemModifier("Strength", (30.0,), stat_id="explicit.str"),
        ),
    )

    direct = next(row for row in poe2_trade_filters(item) if row.stat_id == "explicit.str")
    assert not direct.enabled
    assert direct.hidden_reason == "可変ロールではありません"


def test_mastered_domain_keeps_fixed_biome_variant_visible_and_searchable():
    item = parse_item_text("""アイテムクラス: 石板
レアリティ: ユニーク
熟達した領域
照射の石板
--------
アイテムレベル: 82
--------
{ 暗黙モッド }
マップに照射状態を追加する
残り使用回数 1回
--------
{ ユニークモッド }
マップは山バイオームエリアとも見なされる — スケールできない値
--------
輝ける束の間、先人たちは
自由に世界を作り変えることができた。
--------
自身のマップデバイスで使用してマップにモッドを追加できる。""")

    biome = next(
        row for row in poe2_trade_filters(item)
        if row.stat_id == "explicit.stat_1583884108"
    )
    assert biome.hidden_reason == ""
    assert biome.enabled
    sent = build_search_query(
        item, stat_filters=poe2_trade_filters(item),
    )["query"]["stats"][0]["filters"]
    assert {row["id"] for row in sent} == {
        "explicit.stat_1583884108",
        "pseudo.pseudo_number_of_uses_remaining",
    }


@pytest.mark.parametrize("stat_id", [
    "explicit.stat_3517228691",  # Desert
    "explicit.stat_3160511599",  # Grass
    "explicit.stat_864099561",   # Forest
    "explicit.stat_1583884108",  # Mountain
    "explicit.stat_3271982291",  # Water
    "explicit.stat_3755999954",  # Swamp
])
def test_all_unique_tablet_biome_variants_bypass_fixed_value_hiding(stat_id):
    item = ParsedItem(
        "Tablets", "unique", "Mastered Domain", "Irradiated Tablet", "tablet",
        modifiers=(ItemModifier(
            "固定バイオーム", (), kind="explicit", stat_id=stat_id,
        ),),
    )

    row = next(row for row in poe2_trade_filters(item) if row.stat_id == stat_id)
    assert row.hidden_reason == ""
    assert row.enabled


def test_other_unique_tablet_fixed_values_still_use_normal_hidden_rule():
    item = ParsedItem(
        "Tablets", "unique", "Test Unique", "Irradiated Tablet", "tablet",
        modifiers=(ItemModifier(
            "別の固定値Mod", (), kind="explicit", stat_id="explicit.other_fixed",
        ),),
    )

    row = next(
        row for row in poe2_trade_filters(item)
        if row.stat_id == "explicit.other_fixed"
    )
    assert row.hidden_reason == "可変ロールではありません"
    assert not row.enabled


@pytest.mark.parametrize("fixture_name", ["mageblood_ja.txt", "mageblood_en.txt"])
def test_poe2_mageblood_never_hides_trade_filters(fixture_name):
    text = (Path(__file__).parent / "fixtures" / "poe2" / fixture_name).read_text(
        encoding="utf-8"
    )
    rows = poe2_trade_filters(parse_item_text(text))

    assert rows
    assert all(row.hidden_reason == "" for row in rows)
    heritage_rows = [row for row in rows if "explicit.stat_264262054|" in row.stat_id]
    assert len(heritage_rows) == 4


def test_phase7_virtual_augment_uses_only_empty_sockets_and_sends_rune_stat():
    item = _phase45_item("phase45_sceptre_ja.txt")
    assert empty_augment_socket_count(item) == 1
    assert augment_socket_edit_counts(item) == (
        (1, "空き1個に追加"), (2, "全2個を置換"),
    )
    choices = available_virtual_augments(item)
    adept = next(row for row in choices if row["ref_name"] == "Adept Rune")
    assert adept["names"]["ja"]
    rows = virtual_augment_filters(item, "Adept Rune")
    assert len(rows) == 1
    assert rows[0].kind == "virtual-rune"
    assert rows[0].min_value == 9.0
    payload = build_search_query(item, stat_filters=poe2_trade_filters(item, "Adept Rune"))
    sent = payload["query"]["stats"][0]["filters"]
    assert any(row["id"].startswith("rune.") and row.get("value") == {"min": 9.0} for row in sent)

    replacement = poe2_trade_filters(item, "Adept Rune", PRESET_FINISHED, 2)
    assert all(not row.enabled for row in replacement if row.kind == "augment")
    replacement_virtual = next(row for row in replacement if row.kind == "virtual-rune")
    assert replacement_virtual.min_value == 18.0

    body = item.__class__(**{
        **item.__dict__,
        "category": "body_armour",
        "properties": {**item.properties, "Sockets": "S S"},
        "augment_count": 0,
    })
    greater_iron = next(
        row for row in available_virtual_augments(body)
        if row["ref_name"] == "Greater Iron Rune"
    )
    assert virtual_augment_choice_label(body, greater_iron) == (
        "アーマー、回避力およびエナジーシールドが36%増加する"
        "（鉄のグレータールーン ×2）"
    )

    corrupted = item.__class__(**{**item.__dict__, "flags": (*item.flags, "corrupted")})
    assert empty_augment_socket_count(corrupted) == 1
    assert available_virtual_augments(corrupted)

    unique = item.__class__(**{**item.__dict__, "rarity": "unique"})
    assert empty_augment_socket_count(unique) == 0
    assert not available_virtual_augments(unique)

    mirrored = item.__class__(**{**item.__dict__, "flags": (*item.flags, "mirrored")})
    assert empty_augment_socket_count(mirrored) == 0
    assert not available_virtual_augments(mirrored)

    wand = item.__class__(**{**item.__dict__, "category": "wand"})
    body_rune = virtual_augment_filters(wand, "Body Rune")
    assert len(body_rune) == 1
    assert body_rune[0].alternative_stat_ids
    wand_payload = build_search_query(
        wand, stat_filters=poe2_trade_filters(wand, "Body Rune"),
    )
    groups = wand_payload["query"]["stats"]
    alternate = next(group for group in groups if group["type"] == "count")
    assert alternate["value"] == {"min": 1}
    assert len(alternate["filters"]) == 2


def test_v0162_jiquani_soul_core_is_available_and_sends_reviewed_rune_stat():
    item = _phase45_item("phase45_sceptre_ja.txt")
    choice = next(
        row for row in available_virtual_augments(item)
        if row["ref_name"] == "Jiquani's Soul Core of Automation"
    )
    assert choice["names"]["ja"] == "ジクアニの自動化のソウルコア"
    assert "全てのトーテムスキルジェムのレベル 1" in (
        virtual_augment_choice_label(item, choice)
    )
    rows = virtual_augment_filters(item, choice["ref_name"])
    assert len(rows) == 1
    assert rows[0].stat_id == "rune.stat_2336703514"
    assert rows[0].min_value == 1.0

    targeting = next(
        row for row in available_virtual_augments(item)
        if row["ref_name"] == "Jiquani's Soul Core of Targeting"
    )
    assert targeting["names"]["ja"] == "ジクアニの照準のソウルコア"
    assert "全ての呪印スキルのレベル 1" in virtual_augment_choice_label(item, targeting)
    rows = virtual_augment_filters(item, targeting["ref_name"])
    assert len(rows) == 1
    assert rows[0].stat_id == "rune.stat_1992191903"
    assert rows[0].min_value == 1.0

    expected_new = {
        "Jiquani's Soul Core of Radiance": (
            "ジクアニの光輝のソウルコア", "rune.stat_776287420",
        ),
        "Jiquani's Soul Core of Snares": (
            "ジクアニの罠のソウルコア", "rune.stat_1078570138",
        ),
    }
    available = {
        row["ref_name"]: row for row in available_virtual_augments(item)
    }
    for ref_name, (japanese, stat_id) in expected_new.items():
        assert available[ref_name]["names"]["ja"] == japanese
        rows = virtual_augment_filters(item, ref_name)
        assert len(rows) == 1
        assert rows[0].stat_id == stat_id
        assert rows[0].min_value == 1.0


def test_reviewed_legacy_caps_label_and_trade_value_at_one_item():
    item = _phase45_item("phase45_sceptre_ja.txt")
    body = item.__class__(**{
        **item.__dict__,
        "category": "body_armour",
        "properties": {**item.properties, "Sockets": "S S"},
        "augment_count": 0,
    })
    choice = next(
        row for row in available_virtual_augments(body)
        if row["ref_name"] == "Legacy of Bramblejack"
    )
    assert choice["max_count"] == 1
    label = virtual_augment_choice_label(body, choice, 2)
    assert "250%" in label
    assert "500%" not in label
    assert "装着上限1個" in label
    rows = virtual_augment_filters(body, choice["ref_name"], 2)
    assert len(rows) == 1
    assert rows[0].stat_id == "rune.stat_1092987622"
    assert rows[0].min_value == 250.0
    assert "ソケット1個" in rows[0].source_texts[0]


def test_reviewed_multi_stat_legacy_preserves_effect_value_order():
    item = _phase45_item("phase45_sceptre_ja.txt")
    helmet = item.__class__(**{
        **item.__dict__,
        "category": "helmet",
        "properties": {**item.properties, "Sockets": "S S"},
        "augment_count": 0,
    })
    rows = virtual_augment_filters(helmet, "Legacy of Elevore", 2)
    assert [(row.stat_id, row.min_value) for row in rows] == [
        ("rune.stat_185580205", 60.0),
        ("rune.stat_554899692", 1.0),
    ]


def test_talisman_supports_reviewed_legacy_at_one_item_cap():
    item = _phase45_item("phase45_sceptre_ja.txt")
    talisman = item.__class__(**{
        **item.__dict__,
        "category": "talisman",
        "properties": {**item.properties, "Sockets": "S S"},
        "augment_count": 0,
    })
    choice = next(
        row for row in available_virtual_augments(talisman)
        if row["ref_name"] == "Legacy of Amor Mandragora"
    )
    assert choice["max_count"] == 1
    rows = virtual_augment_filters(talisman, choice["ref_name"], 2)
    assert [(row.stat_id, row.min_value) for row in rows] == [
        ("rune.stat_1273508088", 20.0),
    ]


def test_two_identical_runes_leave_no_empty_augment_socket():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2"
         / "rare_body_armour_two_identical_runes_ja.txt").read_text(encoding="utf-8")
    )
    assert empty_augment_socket_count(item) == 0
    assert augment_socket_edit_counts(item) == ((2, "全2個を置換"),)


def test_augment_socket_filter_stays_off_for_non_exceptional_equipment():
    item = _phase45_item("phase45_sceptre_ja.txt")
    row = next(
        row for row in poe2_search_filters(item)
        if row.stat_id == "property.augment_sockets"
    )
    assert not row.enabled


def test_virtual_augments_group_elemental_resistances_and_sort_tiers_descending():
    item = _phase45_item("phase45_sceptre_ja.txt")
    body = item.__class__(**{
        **item.__dict__,
        "category": "body_armour",
        "properties": {**item.properties, "Sockets": "S S"},
        "augment_count": 0,
    })
    refs = [row["ref_name"] for row in available_virtual_augments(body)]

    iron = [
        "Perfect Iron Rune", "Greater Iron Rune", "Iron Rune", "Lesser Iron Rune",
    ]
    elemental = [
        "Perfect Desert Rune", "Greater Desert Rune", "Desert Rune", "Lesser Desert Rune",
        "Perfect Glacial Rune", "Greater Glacial Rune", "Glacial Rune", "Lesser Glacial Rune",
        "Perfect Storm Rune", "Greater Storm Rune", "Storm Rune", "Lesser Storm Rune",
    ]
    assert [ref for ref in refs if ref in iron] == iron
    assert [ref for ref in refs if ref in elemental] == elemental
    positions = [refs.index(ref) for ref in elemental]
    assert positions == list(range(min(positions), max(positions) + 1))


def test_phase7_unique_roll_range_reaches_shared_editable_filter_model():
    item = parse_item_text(
        (Path(__file__).parent / "fixtures" / "poe2" / "mageblood_ja.txt").read_text(
            encoding="utf-8"
        )
    )
    row = next(
        row for row in poe2_trade_filters(item)
        if row.stat_id == "explicit.stat_3874491706"
    )
    assert (row.read_value, row.roll_min, row.roll_max, row.better) == (43.0, 25.0, 50.0, 1)


def test_single_direct_attribute_mod_does_not_add_redundant_pseudo_in_poe2():
    for ref, pseudo_id in (
        ("# to Strength", "pseudo.pseudo_total_strength"),
        ("# to Dexterity", "pseudo.pseudo_total_dexterity"),
        ("# to Intelligence", "pseudo.pseudo_total_intelligence"),
    ):
        item = ParsedItem(
            item_class="Spear", rarity="rare", name="Test", base_type="Test Spear",
            category="spear",
            modifiers=(ItemModifier(
                "+33", (33,), stat_id="explicit.test", ref=ref,
            ),),
        )
        assert pseudo_id not in {
            row.stat_id for row in poe2_trade_filters(item)
        }


def test_single_all_attributes_mod_uses_only_all_attributes_pseudo_in_poe2():
    item = ParsedItem(
        item_class="Spear", rarity="rare", name="Test", base_type="Test Spear",
        category="spear",
        modifiers=(ItemModifier(
            "+20", (20,), stat_id="explicit.test", ref="# to all Attributes",
        ),),
    )
    ids = {row.stat_id for row in poe2_trade_filters(item)}
    assert {stat_id for stat_id in ids if stat_id.startswith("pseudo.pseudo_total_")} == {
        "pseudo.pseudo_total_all_attributes"
    }


def test_phase6_special_items_open_japanese_trade_with_localized_identity():
    items = {key: item for key, (_row, item) in _phase6_items().items()}
    expected = {
        "unique_charm": ("ヴァラコの雄叫び", "トパーズチャーム"),
        "unique_tablet": ("予期せぬ結果", "アビスの石板"),
        "unique_relic": ("最後の炎", "香のレリック"),
        "unique_timelost_jewel": ("闇との対立", "タイムロストダイヤモンド"),
    }
    for fixture_id, (name, base_type) in expected.items():
        item = items[fixture_id]
        payload = build_search_query(item, stat_filters=poe2_search_filters(item))
        url = build_web_trade_url(item, "Standard", payload, "english-query-id")
        assert urlparse(url).netloc == "jp.pathofexile.com"
        query = _web_payload(url)["query"]
        assert query["name"] == name
        assert query["type"] == base_type


def test_phase45_equipment_properties_use_official_filter_groups_without_inline_state():
    item = _phase45_item("phase45_sceptre_ja.txt")
    rows = _phase45_rows(item)
    payload = build_search_query(item, stat_filters=rows)
    filters = payload["query"]["filters"]
    assert filters["equipment_filters"]["filters"] == {
        "spirit": {"min": 100.0},
        "rune_sockets": {"min": 2.0},
    }
    assert "misc_filters" not in filters
    assert any(row["id"].startswith("rune.") for row in payload["query"]["stats"][0]["filters"])


def test_phase45_waystone_properties_use_official_map_and_misc_filters():
    item = _phase45_item("phase45_waystone_ja.txt")
    rows = _phase45_rows(item)
    payload = build_search_query(item, stat_filters=rows)
    filters = payload["query"]["filters"]
    assert filters["map_filters"]["filters"] == {
        "map_revives": {"min": 3.0},
        "map_packsize": {"min": 42.0},
        "map_magic_monsters": {"min": 18.0},
        "map_rare_monsters": {"min": 11.0},
        "map_tier": {"min": 15.0, "max": 15.0},
    }
    assert filters["misc_filters"]["filters"] == {
        "area_level": {"min": 79.0},
        "unidentified_tier": {"min": 5.0},
    }


def test_unidentified_tier_item_sends_identified_false_and_exact_tier():
    item = parse_item_text("""アイテムクラス: 弓
レアリティ: マジック
ウォーボウ
--------
アイテムレベル: 81
--------
未鑑定 (ティア2)""")

    payload = build_search_query(item, stat_filters=poe2_trade_filters(item))
    misc = payload["query"]["filters"]["misc_filters"]["filters"]

    assert misc["identified"] == {"option": "false"}
    assert misc["unidentified_tier"] == {"min": 2.0, "max": 2.0}


def test_reported_magic_waystone_uses_tier_packsize_bonus_and_three_mods():
    item = _phase45_item("magic_waystone_ja.txt")
    modifier_rows = tuple(
        TradeStatFilter(
            mod.stat_id, mod.text, trade_stat_value(mod.values), mod.kind,
            enabled=True, ref=mod.ref, confidence=mod.confidence,
        )
        for mod in item.modifiers
    )
    property_rows = tuple(
        row.__class__(**{**row.__dict__, "enabled": True})
        for row in poe2_search_filters(item)
    )
    payload = build_search_query(item, stat_filters=modifier_rows + property_rows)
    assert payload["query"]["type"] == "Waystone (Tier 15)"
    assert payload["query"]["filters"]["map_filters"]["filters"] == {
        "map_revives": {"min": 4.0},
        "map_packsize": {"min": 16.0},
        "map_bonus": {"min": 30.0},
        "map_tier": {"min": 15.0, "max": 15.0},
    }
    assert [row["id"] for row in payload["query"]["stats"][0]["filters"]] == [
        "explicit.stat_2753083623",
        "explicit.stat_57326096",
        "explicit.stat_3477720557",
    ]


def test_reported_waystone_item_rarity_reaches_trade2_map_iir_filter():
    item = parse_item_text("""アイテムクラス: ウェイストーン
レアリティ: レア
恐るべき辺境
ウェイストーン (ティア3)
--------
アイテムレアリティ: +29% (augmented)
--------
アイテムレベル: 70
""")
    rows = tuple(
        row.__class__(**{**row.__dict__, "enabled": True})
        for row in poe2_search_filters(item)
    )

    payload = build_search_query(item, stat_filters=rows)

    assert payload["query"]["filters"]["map_filters"]["filters"]["map_iir"] == {
        "min": 29.0,
    }


def test_reported_rare_waystone_sends_tier_base_instead_of_affix_name():
    item = _phase45_item("rare_waystone_ja.txt")
    rows = _phase45_rows(item)
    payload = build_search_query(item, stat_filters=rows)

    assert payload["query"]["type"] == "Waystone (Tier 15)"
    assert payload["query"].get("name") != "先祖の突撃"


def test_waystone_defaults_match_ee2_tier_only():
    item = _phase45_item("rare_waystone_ja.txt")
    enabled = [row for row in poe2_trade_filters(item) if row.enabled]

    assert [(row.stat_id, row.min_value) for row in enabled] == [
        ("property.map_tier", 15.0),
    ]


@pytest.mark.parametrize(
    ("item_class", "affixed_name", "expected_type"),
    [
        ("Focus", "Pulsing Antler Focus", "Antler Focus"),
        ("Two Hand Mace", "Reaver's Temple Maul of Stunning", "Temple Maul"),
        ("指輪", "火炎の アメジストの指輪", "Amethyst Ring"),
        ("鎧", "幻術の スリップストライクベスト", "Slipstrike Vest"),
    ],
)
def test_magic_trade_query_never_sends_affixed_display_name_as_type(
    item_class, affixed_name, expected_type,
):
    item = parse_item_text(
        f"アイテムクラス: {item_class}\nレアリティ: マジック\n"
        f"{affixed_name}\n--------\nアイテムレベル: 80\n"
    )
    payload = build_search_query(item)

    assert payload["query"]["type"] == expected_type
    assert payload["query"]["type"] != affixed_name


def test_phase45_runemastered_normalizes_special_mods_without_state_filters():
    item = _phase45_item("phase45_runemastered_ja.txt")
    rows = tuple(
        replace(row, enabled=True) for row in poe2_trade_filters(item)
    )
    payload = build_search_query(item, stat_filters=rows)
    assert payload["query"]["type"] == "Runemastered Vaal Cuirass"
    assert payload["query"]["filters"]["equipment_filters"]["filters"]["ward"] == {
        "min": 500.0
    }
    misc = payload["query"]["filters"].get("misc_filters", {}).get("filters", {})
    assert "desecrated" not in misc
    assert "fractured_item" not in misc
    sent = payload["query"]["stats"][0]["filters"]
    assert {
        "id": "explicit.stat_2923486259", "value": {"min": 21.0},
    } in sent
    assert not any(row["id"].startswith(("desecrated.", "fractured.")) for row in sent)


def test_phase45_rune_and_soul_core_queries_use_separate_categories():
    fixtures = json.loads(
        (Path(__file__).parent / "fixtures" / "poe2" / "phase45_augment_items_ja.json").read_text(
            encoding="utf-8"
        )
    )["fixtures"]
    for fixture in fixtures:
        item = parse_item_text(fixture["text"])
        payload = build_search_query(item)
        assert payload["query"]["type"] == fixture["base_type"]
        assert payload["query"]["filters"]["type_filters"]["filters"]["category"] == {
            "option": fixture["trade_category"]
        }


def test_phase45_gem_socket_uses_official_misc_filter():
    item = _phase45_item("phase45_gem_ja.txt")
    rows = tuple(
        row.__class__(**{**row.__dict__, "enabled": True})
        for row in poe2_search_filters(item)
    )
    payload = build_search_query(item, stat_filters=rows)
    assert payload["query"]["filters"]["type_filters"]["filters"]["category"] == {
        "option": "gem.activegem"
    }
    assert payload["query"]["filters"]["misc_filters"]["filters"]["gem_sockets"] == {
        "min": 2.0
    }


def test_null_trap_reaches_official_active_gem_trade_payload():
    item = parse_item_text(NULL_TRAP_FIXTURE.read_text(encoding="utf-8"))
    payload = build_search_query(item)

    assert payload["query"]["type"] == "Null Trap"
    assert payload["query"]["filters"]["type_filters"]["filters"]["category"] == {
        "option": "gem.activegem"
    }


def test_all_reviewed_new_gems_resolve_to_their_official_trade_category():
    reviewed = json.loads(GEM_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    trade_category = {
        "Active Skill Gem": ("active_gem", "gem.activegem"),
        "Support Skill Gem": ("support_gem", "gem.supportgem"),
    }

    for row in reviewed["identity_entries"]:
        item = parse_item_text(
            "アイテムクラス: スキルジェム\n"
            "レアリティ: ジェム\n"
            f"{row['names']['ja']}\n"
            "--------\n"
            "レベル: 1\n"
        )
        expected_item_category, expected_trade_category = trade_category[row["category"]]
        payload = build_search_query(item)

        assert item.base_type == row["ref_name"]
        assert item.category == expected_item_category
        assert payload["query"]["type"] == row["ref_name"]
        assert payload["query"]["filters"]["type_filters"]["filters"][
            "category"
        ] == {"option": expected_trade_category}


def test_poe2_gem_socket_property_counts_g_markers_like_ee2():
    item = parse_item_text("""アイテムクラス: スキルジェム
レアリティ: ジェム
アーク
--------
レベル: 20
ソケット: G G G G
""")
    row = next(row for row in poe2_search_filters(item) if row.stat_id == "property.gem_sockets")
    assert row.min_value == 4


@pytest.mark.parametrize(
    ("item_class", "base_type", "category"),
    [
        ("Life Flasks", "Ultimate Life Flask", "flask.life"),
        ("Mana Flasks", "Ultimate Mana Flask", "flask.mana"),
        ("Expedition Logbooks", "Expedition Logbook", "map.logbook"),
    ],
)
def test_special_poe2_items_use_dedicated_trade2_categories(
    item_class, base_type, category,
):
    item = parse_item_text(
        f"Item Class: {item_class}\nRarity: Normal\n{base_type}\n--------\n"
    )
    query = build_search_query(item)["query"]
    assert query["type"] == base_type
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": category
    }


def test_wombgift_uses_exact_type_without_nonexistent_trade2_category():
    item = parse_item_text(
        "Item Class: Wombgifts\nRarity: Normal\nOrnate Wombgift\n--------\n"
    )
    query = build_search_query(item)["query"]
    assert query["type"] == "Ornate Wombgift"
    assert "category" not in query["filters"]["type_filters"]["filters"]
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "normal"
    }


@pytest.mark.parametrize(
    ("rarity", "exact_base_type", "expected"),
    [
        ("Normal", True, "normal"),
        ("Magic", True, "magic"),
        ("Rare", True, "nonunique"),
        ("Normal", False, "nonunique"),
        ("Magic", False, "nonunique"),
        ("Rare", False, "nonunique"),
    ],
)
def test_poe2_nonunique_rarity_matches_ee2_exact_scope_rules(
    rarity, exact_base_type, expected,
):
    item = parse_item_text(
        f"Item Class: Belts\nRarity: {rarity}\nHeavy Belt\n--------\n"
    )
    query = build_search_query(item, exact_base_type=exact_base_type)["query"]
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": expected
    }


def test_poe2_magic_exact_base_can_be_changed_to_nonunique():
    item = parse_item_text(
        "Item Class: Belts\nRarity: Magic\nHeavy Belt\n--------\n"
    )

    query = build_search_query(
        item, exact_base_type=True, magic_exact=False,
    )["query"]

    assert query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "nonunique"
    }


def test_poe2_magic_exact_is_kept_when_base_scope_changes_to_all_rings():
    item = parse_item_text("""アイテムクラス: 指輪
レアリティ: マジック
感電する トパーズの指輪
--------
装備条件：レベル 60
--------
アイテムレベル: 82
--------
雷耐性 +21(20-30)%
--------
4(1-4)から70(60-71)の雷ダメージをアタックに追加する
""")

    query = build_search_query(
        item, exact_base_type=False, magic_exact=True,
    )["query"]

    assert "type" not in query
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "magic"
    }


def test_shared_trade_options_are_sent_to_trade2_query():
    item = _phase45_item("phase45_gem_ja.txt")
    payload = build_search_query(
        item,
        quality_min=20,
        gem_level_min=19,
        gem_level_max=20,
        gem_sockets_min=3,
        exact_base_type=False,
        trade_currency="exalted_divine",
        listed_within="3days",
    )
    query = payload["query"]
    assert "type" not in query
    assert query["filters"]["type_filters"]["filters"]["quality"] == {"min": 20}
    assert query["filters"]["misc_filters"]["filters"] == {
        "gem_level": {"min": 19, "max": 20},
        "gem_sockets": {"min": 3},
    }
    assert query["filters"]["trade_filters"]["filters"] == {
        "price": {"option": "exalted_divine"},
        "indexed": {"option": "3days"},
    }


def test_voltaic_barrier_level_sixteen_uses_optional_gem_level_range():
    item = parse_item_text("""アイテムクラス: スキルジェム
レアリティ: ジェム
ボルタイックバリア
--------
レベル: 16
""")

    minimum_query = build_search_query(item, gem_level_min=16)["query"]
    exact_query = build_search_query(
        item, gem_level_min=16, gem_level_max=16,
    )["query"]

    assert item.category == "active_gem"
    assert minimum_query["filters"]["misc_filters"]["filters"]["gem_level"] == {
        "min": 16,
    }
    assert exact_query["filters"]["misc_filters"]["filters"]["gem_level"] == {
        "min": 16, "max": 16,
    }


def test_gem_level_range_rejects_minimum_above_maximum():
    item = _phase45_item("phase45_gem_ja.txt")

    with pytest.raises(ValueError, match="最小値は最大値以下"):
        build_search_query(item, gem_level_min=20, gem_level_max=16)


def test_chaos_currency_filter_is_sent_to_trade2_query():
    item = _phase45_item("phase45_gem_ja.txt")

    query = build_search_query(item, trade_currency="chaos")["query"]

    assert query["filters"]["trade_filters"]["filters"]["price"] == {
        "option": "chaos"
    }


def test_explicit_empty_filter_set_does_not_restore_item_modifiers():
    text = (Path(__file__).parent / "fixtures" / "poe2" / "rare_spear_ja.txt").read_text(
        encoding="utf-8"
    )
    query = build_search_query(parse_item_text(text), stat_filters=())["query"]
    assert query["stats"] == [{"type": "and", "filters": []}]


def test_adopted_poe2_dps_hidden_candidate_thresholds_and_base_reset():
    item = ParsedItem(
        item_class="Spears", rarity="rare", name="", base_type="Test Spear",
        category="spear", properties={
            "物理ダメージ": "90-110", "火ダメージ": "5-15",
            "秒間アタック回数": "1.00",
        },
    )
    rows = {row.stat_id: row for row in poe2_trade_filters(item)}
    assert rows["property.physical_dps"].hidden_reason == ""
    assert rows["property.elemental_dps"].hidden_reason
    assert not rows["property.elemental_dps"].enabled


def test_adopted_poe2_resistance_and_attribute_hidden_candidate_rules():
    mods = (
        ItemModifier("全ての元素耐性 +10%", (10,), ref="#% to all Elemental Resistances", stat_id="explicit.all"),
        ItemModifier("火耐性 +30%", (30,), ref="#% to Fire Resistance", stat_id="explicit.fire"),
        ItemModifier("冷気耐性 +40%", (40,), ref="#% to Cold Resistance", stat_id="explicit.cold"),
        ItemModifier("雷耐性 +35%", (35,), ref="#% to Lightning Resistance", stat_id="explicit.lightning"),
        ItemModifier("筋力 +100", (100,), ref="# to Strength", stat_id="explicit.str"),
        ItemModifier("器用さ +20", (20,), ref="# to Dexterity", stat_id="explicit.dex"),
        ItemModifier("知性 +10", (10,), ref="# to Intelligence", stat_id="explicit.int"),
    )
    item = ParsedItem("Amulets", "rare", "", "Test Amulet", "amulet", modifiers=mods)
    rows = {row.stat_id: row for row in poe2_trade_filters(item)}
    assert rows["pseudo.pseudo_total_all_elemental_resistances"].hidden_reason
    assert rows["pseudo.pseudo_total_all_elemental_resistances"].read_value == 40
    assert rows["pseudo.pseudo_total_cold_resistance"].hidden_reason
    assert "pseudo.pseudo_total_fire_resistance" not in rows
    assert "pseudo.pseudo_total_lightning_resistance" not in rows
    assert rows["pseudo.pseudo_total_intelligence"].hidden_reason
    assert not rows["pseudo.pseudo_total_dexterity"].hidden_reason


def test_adopted_poe2_unique_fixed_and_augment_hidden_rules_with_exceptions():
    item = ParsedItem(
        "Belts", "unique", "Test Unique", "Heavy Belt", "belt",
        modifiers=(
            ItemModifier(
                "固定値", (10,), kind="explicit", ref="# fixed", stat_id="explicit.fixed",
                roll_min=10, roll_max=10,
            ),
            ItemModifier(
                "可変値", (15,), kind="explicit", ref="# variable", stat_id="explicit.variable",
                roll_min=10, roll_max=20,
            ),
            ItemModifier("ルーン効果", (5,), kind="augment", ref="# rune", stat_id="rune.fixed"),
        ),
    )
    rows = {row.stat_id: row for row in poe2_trade_filters(item)}
    assert rows["explicit.fixed"].hidden_reason == "可変ロールではありません"
    assert rows["explicit.variable"].hidden_reason == ""
    assert rows["rune.fixed"].hidden_reason == "可変ロールではありません"
    base = {row.stat_id: row for row in poe2_trade_filters(item, preset=PRESET_BASE)}
    assert all(not row.hidden_reason for row in base.values())


def test_heart_of_the_well_modifiers_never_become_hidden_candidates():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: ユニーク
井戸の心臓
ダイヤモンド
--------
個数制限: 1
--------
アイテムレベル: 82
--------
{ 冒涜 ユニークモッド — ダメージ, 元素, 雷 }
ダメージの14(9-15)%を追加雷ダメージとして獲得する
{ 冒涜 ユニークモッド — エナジーシールド }
装備中の鎧から得られるエナジーシールドが48(40-60)%増加する
{ 冒涜 ユニークモッド }
クールダウン解消レートが3(2-3)%増加する
{ 冒涜 ユニークモッド — 元素, 雷, 耐性 }
雷耐性の最大値 +1%
--------
無数の魂の悲鳴が苦痛の和音となり、
新たに死んだ者たちの重さに沈み続ける。
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。
--------
メモ: ~b/o 5 divine""")

    modifier_rows = [
        row for row in poe2_trade_filters(item)
        if row.kind == "explicit"
    ]

    assert item.name == "Heart of the Well"
    assert len(modifier_rows) == 4
    assert all(row.hidden_reason == "" for row in modifier_rows)


def test_pale_sovereigns_demand_affinities_are_visible_and_enabled():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: ユニーク
青白い君主の要求
ダイヤモンド
--------
個数制限: 1
--------
アイテムレベル: 82
--------
{ ユニークモッド }
Lesser Agility Affinity(...)を付与する — スケールできない値
{ ユニークモッド }
Moderate Alacrity Affinity(...)を付与する — スケールできない値
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。""")

    rows = [row for row in poe2_trade_filters(item) if row.kind == "explicit"]
    assert [(row.stat_id, row.hidden_reason, row.enabled) for row in rows] == [
        ("explicit.stat_1867001943|13", "", True),
        ("explicit.stat_3850797892|37", "", True),
    ]
    query = build_search_query(item, stat_filters=tuple(rows))["query"]
    assert [row["id"] for row in query["stats"][0]["filters"]] == [
        "explicit.stat_1867001943|13",
        "explicit.stat_3850797892|37",
    ]


def test_localized_pale_sovereigns_demand_affinities_are_visible_and_enabled():
    copied = Path("tests/fixtures/poe2/pale_sovereigns_demand_ja_localized.txt").read_text(
        encoding="utf-8",
    )
    item = parse_item_text(copied)

    rows = [row for row in poe2_trade_filters(item) if row.kind == "explicit"]
    assert [(row.stat_id, row.hidden_reason, row.enabled) for row in rows] == [
        ("explicit.stat_1867001943|17", "", True),
        ("explicit.stat_3850797892|21", "", True),
        ("explicit.stat_2541588780|7", "", True),
    ]
    query = build_search_query(item, stat_filters=tuple(rows))["query"]
    assert [row["id"] for row in query["stats"][0]["filters"]] == [
        "explicit.stat_1867001943|17",
        "explicit.stat_3850797892|21",
        "explicit.stat_2541588780|7",
    ]


@pytest.mark.parametrize(("class_name", "stat_id"), (
    ("マーセナリー", "explicit.stat_738592688"),
    ("ウォーリアー", "explicit.stat_1359862146"),
    ("レンジャー", "explicit.stat_3116298775"),
    ("テンプラー", "explicit.stat_1688294122"),
    ("シャドウ", "explicit.stat_2218479786"),
    ("ソーサレス", "explicit.stat_3359496001"),
))
def test_split_personality_starting_points_are_visible_and_enabled(
    class_name, stat_id,
):
    item = parse_item_text(f"""アイテムクラス: ジュエル
レアリティ: ユニーク
分裂した人格
ルビー
--------
個数制限: 1
--------
アイテムレベル: 84
--------
{{ ユニークモッド }}
{class_name}の開始地点からパッシブスキルを割り当てられるようになる — スケールできない値
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。
--------
コラプト状態""")

    rows = [row for row in poe2_trade_filters(item) if row.kind == "explicit"]
    assert [(row.stat_id, row.hidden_reason, row.enabled) for row in rows] == [
        (stat_id, "", True),
    ]
    query = build_search_query(item, stat_filters=tuple(rows))["query"]
    assert [row["id"] for row in query["stats"][0]["filters"]] == [stat_id]


def test_adopted_poe2_low_level_magic_adds_hidden_only_rarity_filter():
    item = ParsedItem(
        "Boots", "magic", "", "Test Boots", "boots", item_level=78,
    )
    rows = {row.stat_id: row for row in poe2_trade_filters(item)}
    rarity = rows["property.state.rarity_magic"]
    assert rarity.hidden_reason
    assert not rarity.enabled
    enabled = tuple(
        replace(row, enabled=True) if row.stat_id == rarity.stat_id else row
        for row in rows.values()
    )
    query = build_search_query(item, stat_filters=enabled, exact_base_type=False)["query"]
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "magic"}


@pytest.mark.parametrize(
    "base_type",
    ["Ordinary Amulet", "Absent Amulet", "Lament Amulet", "Portent Amulet"],
)
def test_every_low_level_granted_skill_stays_visible_and_checked(base_type):
    item = ParsedItem(
        "Amulets", "rare", "", base_type, "amulet",
        modifiers=(ItemModifier(
            "スキルを付与: レベル14 テスト", (14,), kind="skill",
            ref="Grants Skill #", stat_id="skill.test",
        ),),
    )
    row = next(row for row in poe2_trade_filters(item) if row.stat_id == "skill.test")
    assert row.hidden_reason == ""
    assert row.enabled is True


def test_rejected_poe2_hidden_rules_are_not_applied():
    item = ParsedItem(
        "Amulets", "rare", "", "Test Amulet", "amulet",
        modifiers=(ItemModifier(
            "安価なアノイント", (), kind="enchant",
            ref="Allocates Test", stat_id="enchant.test",
        ),),
    )
    row = next(row for row in poe2_trade_filters(item) if row.stat_id == "enchant.test")
    assert row.hidden_reason == ""


@pytest.mark.parametrize("kind", ["crafted", "fractured", "desecrated"])
def test_rejected_h09_keeps_provenance_mods_visible_in_finished_search(kind):
    item = ParsedItem(
        "Amulets", "rare", "", "Test Amulet", "amulet",
        modifiers=(ItemModifier(
            "重要な由来Mod", (50,), kind=kind,
            ref="# to Spirit", stat_id=f"{kind}.stat_3981240776",
        ),),
    )
    row = next(row for row in poe2_trade_filters(item) if row.ref == "# to Spirit")
    assert row.kind == "explicit"
    assert row.provenance_tags == (kind,)
    assert row.hidden_reason == ""


def test_adopted_poe2_map_mod_and_unique_few_visible_defaults():
    map_item = ParsedItem(
        "Maps", "rare", "", "Test Map", "map",
        modifiers=(ItemModifier(
            "通常Map Mod", (10,), kind="explicit", stat_id="explicit.map",
            roll_min=1, roll_max=20,
        ),),
    )
    map_row = next(row for row in poe2_trade_filters(map_item) if row.stat_id == "explicit.map")
    assert map_row.hidden_reason == "ほとんどのMap Modには価値がありません"

    unique = ParsedItem(
        "Belts", "unique", "Test Unique", "Heavy Belt", "belt",
        modifiers=(
            ItemModifier(
                "可変値1", (15,), stat_id="explicit.one", roll_min=10, roll_max=20,
            ),
            ItemModifier(
                "可変値2", (25,), stat_id="explicit.two", roll_min=20, roll_max=30,
            ),
        ),
    )
    visible = [row for row in poe2_trade_filters(unique) if not row.hidden_reason]
    assert len(visible) == 2
    assert all(row.enabled for row in visible)


@pytest.mark.parametrize("name", ["Morior Invictus", "Darkness Enthroned"])
def test_adopted_poe2_unique_augment_exceptions_remain_visible(name):
    item = ParsedItem(
        "Belts", "unique", name, "Test Belt", "belt",
        modifiers=(ItemModifier(
            "Augment効果", (10,), kind="augment", stat_id="rune.test",
        ),),
    )
    row = next(row for row in poe2_trade_filters(item) if row.stat_id == "rune.test")
    assert row.hidden_reason == ""


def test_weapon_local_critical_chance_uses_the_trade_stat_that_matches_daggers():
    item = parse_item_text(LOCAL_CRIT_DAGGER_FIXTURE.read_text(encoding="utf-8"))
    modifier = next(
        row for row in item.modifiers
        if "クリティカルヒット率が" in row.text
    )

    assert modifier.stat_id == "explicit.stat_2375316951"
    assert modifier.values == (52.0,)
    assert (modifier.roll_min, modifier.roll_max) == (47.0, 56.0)

    filters = poe2_trade_filters(item)
    enabled = tuple(
        replace(row, enabled=True)
        if row.stat_id == "explicit.stat_2375316951" else row
        for row in filters
    )
    query = build_search_query(item, stat_filters=enabled)["query"]
    stat_filters = query["stats"][0]["filters"]

    assert stat_filters == [{
        "id": "explicit.stat_2375316951", "value": {"min": 52.0},
    }]


@pytest.mark.parametrize(
    ("heading", "kind"),
    [
        ("{ サフィックスモッド }", "explicit"),
        ("{ フラクチャー サフィックスモッド }", "fractured"),
        ("{ クラフト サフィックスモッド }", "crafted"),
        ("{ 冒涜 サフィックスモッド }", "desecrated"),
    ],
)
def test_all_weapon_local_critical_chance_provenances_keep_the_local_stat(
    heading, kind,
):
    item = parse_item_text(f"""アイテムクラス: 短剣
レアリティ: レア
テスト
呪詛の刃
--------
アイテムレベル: 81
--------
{heading}
クリティカルヒット率が52(47-56)%増加する""")

    assert [(row.kind, row.stat_id) for row in item.modifiers] == [
        (kind, f"{kind}.stat_2375316951"),
    ]


_UNIDENTIFIED_CORRUPTED_DIAMOND_JA = """アイテムクラス: ジュエル
レアリティ: ユニーク
ダイヤモンド
--------
アイテムレベル: 82
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。
--------
未鑑定
--------
コラプト状態"""


def test_unidentified_corrupted_japanese_diamond_resolves_all_eight_official_candidates():
    from src.poetore.poe2.trade import unique_candidate_details

    item = parse_item_text(_UNIDENTIFIED_CORRUPTED_DIAMOND_JA)
    assert item.rarity == "unique"
    assert item.name == ""
    assert item.base_type == "Diamond"
    assert item.category == "jewel"
    assert set(item.flags) == {"corrupted", "unidentified"}

    candidates = unique_candidate_details(item.base_type)
    assert [(c.name, c.display_name) for c in candidates] == [
        ("Controlled Metamorphosis", "制御された変質"),
        ("Flesh Crucible", "肉のるつぼ"),
        ("From Nothing", "虚空より来たる"),
        ("Heart of the Well", "井戸の心臓"),
        ("Megalomaniac", "メガロマニアック"),
        ("Pale Sovereign's Demand", "青白い君主の要求"),
        ("Prism of Belief", "信仰のプリズム"),
        ("The Adorned", "飾り立てられしもの"),
    ]
    by_name = {c.name: c for c in candidates}
    assert by_name["Pale Sovereign's Demand"].icon_url is None
    for name, candidate in by_name.items():
        if name == "Pale Sovereign's Demand":
            continue
        assert candidate.icon_url is not None
        assert candidate.icon_url.startswith("https://web.poecdn.com/")


def test_selected_poe2_unique_candidate_retains_unidentified_false_and_base_type():
    from src.poetore.poe2.trade import _price_search_payload

    item = parse_item_text(_UNIDENTIFIED_CORRUPTED_DIAMOND_JA)
    selected = replace(item, name="The Adorned")

    with_filters = _price_search_payload(
        selected,
        stat_filters=poe2_trade_filters(selected),
        include_corrupted="only",
    )
    query = with_filters["query"]
    assert query["name"] == "The Adorned"
    assert query["type"] == "Diamond"
    assert query["filters"]["misc_filters"]["filters"]["identified"] == {"option": "false"}
    assert query["filters"]["misc_filters"]["filters"]["corrupted"] == {"option": "true"}

    direct_query = build_search_query(selected)["query"]
    assert direct_query["name"] == "The Adorned"
    assert direct_query["type"] == "Diamond"
    assert direct_query["filters"]["misc_filters"]["filters"]["identified"] == {"option": "false"}

    web_query = _web_payload(
        build_web_trade_url(selected, "Standard", with_filters, "query-id")
    )["query"]
    assert web_query["name"] == "飾り立てられしもの"
    assert web_query["type"] == "ダイヤモンド"
    assert web_query["filters"]["misc_filters"]["filters"]["identified"] == {"option": "false"}


def test_poe2_unique_candidates_deduplicate_variants_exclude_incomplete_and_match_exact_base():
    from src.poetore.poe2.trade import unique_candidate_details, unique_candidates

    assert unique_candidates("Shrine Sceptre") == (
        "Guiding Palm",
        "Guiding Palm of the Eye",
        "Guiding Palm of the Heart",
        "Guiding Palm of the Mind",
        "Palm of the Dreamer",
        "Sacred Flame",
    )
    assert unique_candidates("Two-Stone Ring") == (
        "Berek's Grip",
        "Berek's Pass",
        "Berek's Respite",
    )
    assert unique_candidates("Runemastered Torment Club") == ("Mjölner", "Olrovasara")
    # Crone Knife has INCOMPLETE + Seske's Spoon in bundled data; INCOMPLETE must be excluded.
    assert unique_candidates("Crone Knife") == ("Seske's Spoon",)
    assert unique_candidates("Nettle Talisman") == ("Spiteful Floret",)
    assert unique_candidate_details("Nettle Talisman")[0].display_name == "悪意の小花"
    # Exact base_ref grouping: Runeforged / Runemastered bases stay distinct.
    assert unique_candidates("Warden Bow") == ("Ironbound",)
    assert unique_candidates("Runeforged Warden Bow") == ("Ironbound",)
    assert "Runemastered Studded Boots" not in unique_candidates("Studded Boots")


def test_all_bundled_poe2_multi_candidate_bases_resolve_cleanly():
    from src.poetore.poe2.metadata import unique_candidate_entries
    from src.poetore.poe2.trade import (
        build_web_trade_url, unique_candidate_details, unique_candidates,
    )

    entries = unique_candidate_entries()
    multi_entries = [row for row in entries if len(row["candidates"]) > 1]
    assert len(entries) == 701
    assert sum(len(row["candidates"]) for row in entries) == 817
    assert len(multi_entries) == 71
    assert sum(len(row["candidates"]) for row in multi_entries) == 187

    stale = {
        "Aerisvane's Wings", "Kingsguard", "The Dancing Mirage",
        "Infernoclasp", "Horns of Bynden", "Brynabas", "INCOMPLETE",
    }
    for row in entries:
        base_ref = row["base_ref"]
        candidates = unique_candidate_details(base_ref)
        names = [candidate.name for candidate in candidates]
        assert len(names) == len(set(names))
        assert names == [candidate["name"] for candidate in row["candidates"]]
        assert set(names).isdisjoint(stale)
        assert all("incomplete" not in name.casefold() for name in names)
        assert all(candidate.display_name for candidate in candidates)
        assert all(
            candidate.icon_url is None
            or (
                candidate.icon_url.startswith("https://web.poecdn.com/")
                and candidate.icon_url != "%NOT_FOUND%"
            )
            for candidate in candidates
        )

    # Stale removed uniques must no longer turn single-candidate bases into selectors.
    assert unique_candidates("Burnished Gauntlets") == ("Pledge of Absolution",)
    assert unique_candidates("Full Plate") == ("The Biting Gale",)
    assert unique_candidates("Wayfarer Jacket") == ("Vow of Naoma",)
    assert unique_candidates("Plate Belt") == (
        "Goregirdle", "Molten Tenet", "Solerai's Radiance",
    )
    assert unique_candidates("Rusted Greathelm") == (
        "Horns of Brynden", "Wings of Caelyn",
    )

    # Current official Trade2 spelling (Byrnabas) is emitted and localizes cleanly.
    wide_belt = unique_candidate_details("Wide Belt")
    assert [(c.name, c.display_name) for c in wide_belt] == [
        ("Birthright Buckle", "遺産のバックル"),
        ("Byrnabas", "バーナバス"),
        ("The Gnashing Sash", "歯を鳴らす帯"),
    ]
    byrnabas_item = ParsedItem(
        item_class="Belts", rarity="unique", name="Byrnabas",
        base_type="Wide Belt", category="belt", flags=("unidentified",),
    )
    payload = build_search_query(byrnabas_item)
    assert payload["query"]["name"] == "Byrnabas"
    assert payload["query"]["type"] == "Wide Belt"
    assert payload["query"]["filters"]["misc_filters"]["filters"]["identified"] == {
        "option": "false"
    }
    web_query = _web_payload(
        build_web_trade_url(byrnabas_item, "Standard", payload, "query-id")
    )["query"]
    assert web_query["name"] == "バーナバス"
    assert web_query["type"] == "幅広のベルト"


@pytest.mark.parametrize(
    ("base_type", "identity_category", "trade_category"),
    [
        ("Runeforged Painted Tower Shield", "Shield", "armour.shield"),
        ("Runeforged Aureate Targe", "Targe", "armour.targe"),
        ("Omen Crest Shield", "CrestShield", "armour.crestshield"),
    ],
)
def test_reviewed_shield_subcategories_are_sent_to_trade2(
    base_type, identity_category, trade_category,
):
    item = ParsedItem("Shields", "rare", "", base_type, "shield")
    entry = poe2_trade.resolve_identity(base_type, "ITEM")
    assert entry and entry["category"] == identity_category

    query = build_search_query(item, exact_base_type=False)["query"]

    assert "type" not in query
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": trade_category,
    }


def test_relaxed_crossbow_search_excludes_cannons_but_cannon_keeps_exact_type():
    crossbow = ParsedItem("Crossbows", "rare", "", "Advanced Bombard Crossbow", "crossbow")
    cannon = replace(crossbow, base_type="Trarthan Cannon")

    relaxed = build_search_query(crossbow, exact_base_type=False)["query"]
    cannon_query = build_search_query(cannon, exact_base_type=False)["query"]

    assert relaxed["stats"][-1] == {
        "type": "not",
        "filters": [{"id": "implicit.stat_3663551379"}],
    }
    assert cannon_query["type"] == "Trarthan Cannon"
    assert all(group["type"] != "not" for group in cannon_query["stats"])


def test_waystone_with_eight_affixes_adds_exact_affix_count_pseudo():
    modifiers = tuple(
        ItemModifier(
            f"mod {index}", (float(index),), affix="prefix" if index < 4 else "suffix",
            group=index, stat_id=f"explicit.test_{index}",
        )
        for index in range(8)
    )
    item = ParsedItem("Waystones", "rare", "", "Waystone (Tier 16)", "waystone", modifiers=modifiers)

    rows = poe2_search_filters(item)
    count = next(row for row in rows if row.stat_id == "pseudo.pseudo_number_of_affix_mods")

    assert count.enabled and count.min_value == 8


def test_unrevealed_count_is_editable_and_zero_keeps_veiled_state_only():
    item = ParsedItem(
        "Jewels", "unique", "Heart of the Well", "Diamond", "jewel",
        flags=("desecrated", "veiled"), unrevealed_mod_count=5,
    )
    rows = poe2_trade_filters(item)
    count = next(row for row in rows if row.stat_id == "pseudo.pseudo_number_of_unrevealed_mods")
    veiled = next(row for row in rows if row.stat_id == "property.state.veiled")

    edited = tuple(replace(row, min_value=0) if row is count else row for row in rows)
    query = build_search_query(item, stat_filters=edited)["query"]

    assert count.enabled and count.min_value == 5
    assert veiled.enabled
    assert all(
        stat["id"] != "pseudo.pseudo_number_of_unrevealed_mods"
        for group in query["stats"] for stat in group["filters"]
    )
    assert query["filters"]["misc_filters"]["filters"]["veiled"] == {
        "option": "true",
    }


@pytest.mark.parametrize(("ring", "option"), [
    ("極小", 1), ("小型", 2), ("中小型", 3), ("中型", 4),
    ("中大型", 5), ("大型", 6), ("特大", 7), ("巨大", 8),
])
def test_controlled_metamorphosis_ring_stays_visible_and_filters_exact_size(ring, option):
    item = parse_item_text(f"""アイテムクラス: ジュエル
レアリティ: ユニーク
制御された変質
ダイヤモンド
--------
個数制限: 1
半径: 変更可能 (augmented)
--------
アイテムレベル: 84
--------
{{ ユニークモッド }}
{ring}リング内のパッシブにだけ影響する (極小-巨大リング) — スケールできない値
{{ ユニークモッド }}
範囲内のパッシブはツリーと繋げることなく割り当てることができる — スケールできない値
{{ ユニークモッド — 元素, 火, 冷気, 雷, 耐性 }}
全ての元素耐性 -18(-20--5)%
--------
我らの世界は死に向かっていたが、我らは生き残ることを選んだ。
内なる鎖を破ったのだ。
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。
""")
    stat_id = f"explicit.stat_3642528642|{option}"
    assert item.category == "jewel"
    mod, = [mod for mod in item.modifiers if mod.stat_id == stat_id]
    assert mod.values == ()
    rows = poe2_trade_filters(item)
    row, = [row for row in rows if row.stat_id == stat_id]
    assert not row.hidden_reason
    assert row.enabled
    assert row.text.startswith(f"{ring}リング")
    stats = build_search_query(item, stat_filters=rows)["query"]["stats"]
    assert [f for g in stats for f in g["filters"] if "3642528642" in f["id"]] == [
        {"id": stat_id},
    ]


def test_open_weakness_gloves_use_official_japanese_stats():
    copy = Path(__file__).parent / "fixtures/poe2/master_reach_open_weakness_ja.txt"
    item = parse_item_text(copy.read_text(encoding="utf-8"))
    rows = poe2_trade_filters(item)
    assert unresolved_modifier_warnings(item, rows) == ()
    by_id = {row.stat_id: row for row in rows}
    recoup = by_id["explicit.stat_2285766967"]
    assert (recoup.min_value, recoup.roll_min, recoup.roll_max) == (91, 80, 100)
    assert recoup.enabled and not recoup.hidden_reason
    soul = by_id["explicit.stat_1393838912"]
    assert not soul.enabled
    assert soul.hidden_reason
    payload = build_search_query(item, stat_filters=rows)
    assert {"id": recoup.stat_id, "value": {"min": 91}} in [
        f for group in payload["query"]["stats"] for f in group["filters"]
    ]


def test_besieged_wraeclast_copy_resolves_fixed_display_breach_stats():
    path = Path(__file__).parent / "fixtures/poe2/besieged_wraeclast_breach_ja.txt"
    item = parse_item_text(path.read_text(encoding="utf-8"))
    rows = poe2_trade_filters(item)
    assert unresolved_modifier_warnings(item, rows) == ()
    expected = {
        "explicit.stat_2734787892",
        "explicit.stat_4104094246",
        "explicit.stat_3762913035",
    }
    assert {row.stat_id for row in rows if row.stat_id in expected} == expected
    assert all(
        row.min_value is None and row.max_value is None
        for row in rows if row.stat_id in expected
    )
    collapse_id = "explicit.stat_4104094246"
    collapse = next(row for row in rows if row.stat_id == collapse_id)
    assert collapse.hidden_reason and not collapse.enabled
    defaults = build_search_query(item, stat_filters=rows)["query"]["stats"]
    default_ids = {row["id"] for group in defaults for row in group["filters"]}
    assert default_ids & expected == expected - {collapse_id}

    # A fixed unique Mod is optional; if selected, send presence only.
    selected = tuple(replace(row, enabled=True) if row == collapse else row for row in rows)
    payload = build_search_query(item, stat_filters=selected)
    sent = {row["id"]: row for group in payload["query"]["stats"] for row in group["filters"]}
    for stat_id in expected:
        assert sent[stat_id] == {"id": stat_id}
    assert sent["explicit.stat_1210760818"]["value"] == {"max": -18}


@pytest.mark.parametrize(("sockets", "expected"), [("S S S", 3), ("S", 1), ("", None)])
def test_base_equipment_sockets_are_optional_trade_filters(sockets, expected):
    item = parse_item_text(f"""アイテムクラス: クォータースタッフ
レアリティ: レア
強風の帆柱
邪悪なクォータースタッフ
--------
ソケット: {sockets}
--------
アイテムレベル: 82
--------
{{ フラクチャー サフィックスモッド 「消滅の」 (ティア: 1) — アタック, クリティカル }}
クリティカルヒット率が63(57-66)%増加する
--------
フラクチャーアイテム
""")
    assert item.category == "quarterstaff"
    item = replace(item, flags=(*item.flags, "exceptional"))
    rows = poe2_trade_filters(item, preset=PRESET_BASE)
    assert any(row.kind == "fractured" and row.enabled for row in rows)
    stat_id = "property.augment_sockets"
    socket = next((row for row in rows if row.stat_id == stat_id), None)
    if expected is None:
        assert socket is None
        return
    assert socket is not None and not socket.enabled
    assert socket.min_value == expected
    assert next(row for row in poe2_trade_filters(item) if row.stat_id == stat_id).enabled

    def equipment_filters(filters):
        query = build_search_query(item, stat_filters=filters)["query"]
        return query["filters"].get("equipment_filters", {}).get("filters", {})

    assert "rune_sockets" not in equipment_filters(rows)
    selected = tuple(replace(row, enabled=True) if row == socket else row for row in rows)
    assert equipment_filters(selected)["rune_sockets"] == {"min": expected}


def test_abyss_tablet_copy_resolves_map_gold_without_trade_suffix():
    path = Path(__file__).parent / "fixtures/poe2/abyss_tablet_gold_ja.txt"
    item = parse_item_text(path.read_text(encoding="utf-8"))
    rows = poe2_trade_filters(item)
    assert unresolved_modifier_warnings(item, rows) == ()
    gold = next(row for row in rows if row.stat_id == "explicit.stat_1276056105")
    assert gold.enabled and not gold.hidden_reason
    assert (gold.read_value, gold.roll_min, gold.roll_max) == (25, 25, 35)
    groups = build_search_query(item, stat_filters=rows)["query"]["stats"]
    assert {"id": gold.stat_id, "value": {"min": 25}} in [
        row for group in groups for row in group["filters"]
    ]


@pytest.mark.parametrize(("keystone", "option", "marker"), [
    ("ブラックフレームコヴェナント", "42680", "()"),
    ("ブラックフレームコヴェナント", "42680", "(...)"),
    ("ブラックフレームコヴェナント", "42680", ""),
    ("エンブレイスナイト", "14793", "()"),
    ("インドミタブルウィル", "16498", "()"),
    ("エマージェンシーエイド", "33255", "()"),
    ("トラーサン・インジェニュイティ", "33420", "()"),
    ("アーケインアーチェリー", "55208", "()"),
    ("ウィザリングディスインテグレーション", "59451", "()"),
])
def test_from_nothing_copy_sends_keystone_stat(keystone, option, marker):
    item = parse_item_text(f"""アイテムクラス: ジュエル
レアリティ: ユニーク
虚空より来たる
ダイヤモンド
--------
個数制限: 1
半径: 小
--------
アイテムレベル: 81
--------
{{ ユニークモッド }}
{keystone}{marker}を中心とする範囲内のパッシブはツリーと繋げることなく割り当てることができる — スケールできない値
--------
コラプト状態
""")
    rows = poe2_trade_filters(item)
    stat_id = f"explicit.stat_2422708892|{option}"
    row = next(r for r in rows if r.stat_id == stat_id)
    assert row.enabled and not row.hidden_reason
    assert unresolved_modifier_warnings(item, rows) == ()
    filters = [
        stat for group in build_search_query(item, stat_filters=rows)["query"]["stats"]
        for stat in group["filters"]
    ]
    assert {"id": stat_id} in filters


@pytest.mark.parametrize("warning", [
    "このアイテムを使用できません。アイテムの効果は無視されます",
    "You cannot use this item. Its stats will be ignored.",
])
@pytest.mark.parametrize("separate_nameplate", [False, True])
def test_unusable_gloves_copy_still_builds_trade_query(warning, separate_nameplate):
    path = Path(__file__).parent / "fixtures" / "poe2" / "unusable_rare_gloves_ja.txt"
    text = path.read_text(encoding="utf-8")
    normal = text.replace("このアイテムを使用できません。アイテムの効果は無視されます\n--------\n", "")
    copy = text.replace(
        "このアイテムを使用できません。アイテムの効果は無視されます\n--------\n",
        warning + ("\n--------\n" if separate_nameplate else "\n"),
    )
    expected = parse_item_text(normal)
    item = parse_item_text(copy)
    assert (item.name, item.base_type, item.category) == ("キメラの愛撫", "Vaal Mitts", "gloves")
    assert len(item.modifiers) == 8
    assert item.modifiers == expected.modifiers
    payload = build_search_query(item, stat_filters=poe2_trade_filters(item))
    assert payload == build_search_query(expected, stat_filters=poe2_trade_filters(expected))
    assert payload["query"]["type"] == "Vaal Mitts"


@pytest.mark.parametrize(("base", "stat_id"), [
    ("監督者の石板", "explicit.stat_3040603554"),
    ("エクスペディションの石板", "explicit.stat_3240183538"),
])
@pytest.mark.parametrize("line", [
    "マップにストロングボックスが追加で2個出現する",
    "Map contains 2 additional Strongboxes",
])
def test_tablet_strongbox_count_uses_the_correct_base_specific_stat(base, stat_id, line):
    item = parse_item_text(f"""アイテムクラス: 石板
レアリティ: レア
石板の名前
{base}
--------
アイテムレベル: 82
--------
{{ サフィックスモッド (ティア: 1) }}
{line}
""")
    rows = poe2_trade_filters(item)
    row = next(r for r in rows if r.stat_id == stat_id)
    assert row.enabled and row.read_value == 2
    stats = build_search_query(item, stat_filters=rows)["query"]["stats"]
    assert {"id": stat_id, "value": {"min": 2}} in [
        f for group in stats for f in group["filters"]
    ]


@pytest.mark.parametrize("base", ["スタッドブーツ", "鋲付きのブーツ"])
def test_thunderstep_copy_accepts_current_and_legacy_base_names(base):
    fixture = Path(__file__).parent / "fixtures" / "poe2" / "thunderstep_ja.txt"
    item = parse_item_text(fixture.read_text(encoding="utf-8").replace("スタッドブーツ", base))
    assert item.base_type == "Studded Boots"
    query = build_search_query(item, stat_filters=poe2_trade_filters(item))["query"]
    assert query["type"] == "Studded Boots"
    assert query["name"] == "Thunderstep"


@pytest.mark.parametrize(("base", "trade_base"), [
    ("硬材の槍", "Hardwood Spear"),
    ("ルーンフォージの硬材の槍", "Runeforged Hardwood Spear"),
])
@pytest.mark.parametrize("name", ["ロラッタの破片", "Splinter of Loratta"])
def test_lorrata_uses_current_trade_name(name, base, trade_base):
    item = parse_item_text(f"""アイテムクラス: スピア
レアリティ: ユニーク
{name}
{base}
--------
物理ダメージ: 7-15 (augmented)
秒間アタック回数: 1.60
--------
スキルを付与: スピアスロー
--------
{{ ユニークモッド — ダメージ, 物理, アタック }}
2(2-3)から6(6-8)の物理ダメージを追加する
""")
    query = build_search_query(item, stat_filters=poe2_trade_filters(item))["query"]
    assert (query["name"], query["type"]) == ("Splinter of Lorrata", trade_base)


@pytest.mark.parametrize("authenticated", [False, True])
def test_three_currency_option_uses_one_trade2_search(monkeypatch, authenticated):
    option = "exalted_chaos_divine"
    item = parse_item_text("Item Class: Boots\nRarity: Normal\nStudded Boots\n")
    method = "_search_prices_authenticated_single" if authenticated else "_search_prices_single"
    calls = []

    def single(item_arg, league, **options):
        payload = build_search_query(item_arg, trade_currency=options["trade_currency"])
        calls.append(payload["query"]["filters"]["trade_filters"]["filters"]["price"])

    monkeypatch.setattr(poe2_trade, method, single)
    search = search_prices_authenticated if authenticated else search_prices
    search(item, "Standard", trade_currency=option)
    assert calls == [{"option": option}]
