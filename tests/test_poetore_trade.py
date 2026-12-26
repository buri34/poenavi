import json
from dataclasses import replace
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
import urllib3

from src.poetore.parser import parse_item_text
from src.poetore.metadata import unique_fixed_stats
from src.poetore.models import ItemModifier, ParsedItem
from src.poetore.trade import (
    PRESET_BASE, PRESET_FINISHED, PriceListing, PriceResult, TradeApiError,
    TradeSearchCancelled, TradeStatFilter, UniqueCandidate,
    active_pc_league, apply_search_range, available_pc_leagues, available_trade_presets, build_search_query,
    default_pc_league, elemental_dps, english_trade_identity,
    japanese_trade_item_label,
    default_trade_currency, physical_dps, physical_dps_at_20_quality,
    resolve_trade_stat_filters, search_prices, unique_candidate_details,
    unique_candidates, unique_variants,
    unresolved_modifier_warnings, uses_dedicated_exact_preset, resolve_official_base_type,
    is_inscribed_ultimatum,
)
from src.poetore.trade import _request_json
from src.poetore.trade import _base_defence_percentile
from src.poetore.trade import _trade_response_cache
from src.poetore.trade import _value_for_template
from src.poetore.trade import _awakened_tier_tags
from src.poetore.trade import _apply_atzoatl_room_rules
from src.poetore.trade import _group_price_listings
from src.poetore.trade import (
    _prevent_trade_queue, _trade2_rate_limiter, _trade_http_request_lock,
    _trade_rate_limiter,
)
from src.poetore.trade import (
    _divination_card_identities,
    _english_divination_card_type,
    _english_trade_item_name,
    _english_trade_item_type,
    _japanese_divination_card_type,
    _japanese_trade_item_name,
    _japanese_trade_item_type,
)


@pytest.fixture(autouse=True)
def _isolate_trade_api_test_state(monkeypatch):
    """Keep synthetic requests out of user logs and limiter state isolated."""
    monkeypatch.setattr(
        "src.poetore.trade.record_trade_api_event", lambda *_args, **_kwargs: None,
    )
    _trade_rate_limiter.reset()
    _trade2_rate_limiter.reset()
    yield
    _trade_rate_limiter.reset()
    _trade2_rate_limiter.reset()


def test_value_for_template_uses_single_placeholder_not_fixed_number():
    assert _value_for_template(
        "エンデュランスチャージ1個ごとに毎秒ライフの0.2%を自動回復する",
        "エンデュランスチャージ1個ごとに毎秒ライフの#%を自動回復する",
    ) == 0.2


def test_trade_request_cancelled_while_waiting_for_lock_is_never_sent(monkeypatch):
    cancelled = threading.Event()
    worker_started = threading.Event()
    worker_finished = threading.Event()
    errors = []
    request = MagicMock()
    monkeypatch.setattr("src.poetore.trade._trade_http_pool.request", request)

    def run():
        worker_started.set()
        try:
            _request_json(
                "https://example.test/data",
                cancelled=cancelled.is_set,
            )
        except Exception as error:
            errors.append(error)
        finally:
            worker_finished.set()

    _trade_http_request_lock.acquire()
    try:
        thread = threading.Thread(target=run)
        thread.start()
        assert worker_started.wait(1.0)
        cancelled.set()
    finally:
        _trade_http_request_lock.release()

    assert worker_finished.wait(1.0)
    thread.join(timeout=1.0)
    assert len(errors) == 1
    assert isinstance(errors[0], TradeSearchCancelled)
    request.assert_not_called()


def test_value_for_template_averages_added_damage_range_only():
    assert _value_for_template(
        "プレイヤーおよび近くの味方は青ソケット1個ごとに3から60の追加雷ダメージを獲得する",
        "プレイヤーおよび近くの味方は青ソケット1個ごとに#から#の追加雷ダメージを獲得する",
    ) == 31.5
    assert _value_for_template(
        "効果は4秒間持続し効果が20%増加する",
        "効果は#秒間持続し効果が#%増加する",
    ) == 4.0


def test_value_for_template_applies_reviewed_stat_rules():
    assert _value_for_template(
        "ブロック時に6から12の物理ダメージをアタックしてきた敵に反射する",
        "ブロック時に#から#の物理ダメージをアタックしてきた敵に反射する",
        "crafted.stat_1445684883",
    ) == 6.0
    assert _value_for_template(
        "ブロック時に6から12の物理ダメージをアタックしてきた敵に反射する",
        "ブロック時に#から#の物理ダメージをアタックしてきた敵に反射する",
        "explicit.stat_1445684883",
    ) == 9.0
    assert _value_for_template(
        "トラップを投げると4秒間移動スピードが20%増加する",
        "トラップを投げると#秒間移動スピードが#%増加する",
        "explicit.stat_3102860761",
    ) == 20.0
    assert _value_for_template(
        "移動中に地面に燃焼領域を生成し、毎秒100の火ダメージを4秒間与える",
        "移動中に地面に燃焼領域を生成し、毎秒#の火ダメージを#秒間与える",
        "explicit.stat_3595254837",
    ) is None


def test_japanese_trade_item_label_uses_unique_name_and_regular_type():
    with (
        patch(
            "src.poetore.trade._japanese_trade_item_name",
            return_value="忠臣の皮膚",
        ) as unique_name,
        patch(
            "src.poetore.trade._japanese_trade_item_type",
            return_value="チャユラの祝福",
        ) as item_type,
    ):
        assert japanese_trade_item_label(
            "UNIQUE", "Skin of the Loyal", "Simple Robe",
        ) == "忠臣の皮膚"
        assert japanese_trade_item_label(
            "ITEM", "Blessing of Chayula",
        ) == "チャユラの祝福"
        unique_name.assert_called_once_with("Skin of the Loyal")
        item_type.assert_called_once_with("Blessing of Chayula")


def test_japanese_trade_item_label_distinguishes_doryani_delusion_variants():
    with (
        patch(
            "src.poetore.trade._japanese_trade_item_name",
            return_value="ドリヤニの妄想",
        ),
        patch(
            "src.poetore.trade._japanese_trade_item_type",
            return_value="タイタングリーヴ",
        ),
    ):
        assert japanese_trade_item_label(
            "UNIQUE", "Doryani's Delusion", "Leviathan Greaves",
        ) == "ドリヤニの妄想（タイタングリーヴ）"


def test_japanese_trade_item_label_falls_back_to_english_name():
    with (
        patch("src.poetore.trade._japanese_trade_item_name", return_value=None),
        patch("src.poetore.trade._japanese_trade_item_type", return_value=None),
    ):
        assert japanese_trade_item_label("UNIQUE", "Unknown Unique") == "Unknown Unique"
        assert japanese_trade_item_label("ITEM", "Unknown Item") == "Unknown Item"


def test_divination_card_identity_catalog_is_complete_and_stable():
    identities = _divination_card_identities()

    assert len(identities) == 467
    assert len({english for english, _japanese in identities}) == 467
    assert len({japanese for _english, japanese in identities}) == 465
    assert {
        english for english, japanese in identities if japanese == "取り引き"
    } == {"The Bargain", "The Deal"}
    assert {
        english for english, japanese in identities if japanese == "生贄"
    } == {"The Offering", "The Sacrifice"}


@pytest.mark.parametrize(("japanese", "english"), (
    ("闇の魔術師", "The Dark Mage"),
    ("欺く者", "The Deceiver"),
    ("悪霊", "The Fiend"),
    ("最後の仕上げ", "The Finishing Touch"),
    ("聖者の宝物", "The Saint's Treasure"),
    ("侍の眼", "The Samurai's Eye"),
    ("冬の抱擁", "Winter's Embrace"),
))
def test_divination_card_identity_does_not_depend_on_api_array_position(
    japanese, english,
):
    assert _english_divination_card_type(japanese) == english
    assert _japanese_divination_card_type(english) == japanese
    assert _english_trade_item_type(japanese, "divination_card") == english
    assert japanese_trade_item_label("DIVINATION_CARD", english) == japanese


@pytest.mark.parametrize("japanese", ("取り引き", "生贄"))
def test_ambiguous_japanese_divination_card_name_is_not_misidentified(japanese):
    assert _english_divination_card_type(japanese) is None
    assert _english_trade_item_type(japanese, "divination_card") is None


def test_finishing_touch_uses_correct_english_trade_identity_and_query():
    item = parse_item_text("""アイテムクラス: 占いカード
レアリティ: ノーマル
最後の仕上げ
--------
スタック数: 1/10
--------
報酬
""")

    trade_type, trade_name = english_trade_identity(item)
    query = build_search_query(item, trade_type, trade_name=trade_name)["query"]

    assert item.category == "divination_card"
    assert trade_type == "The Finishing Touch"
    assert trade_name is None
    assert query["type"] == "The Finishing Touch"


def test_finishing_touch_search_and_japanese_link_keep_the_same_identity():
    item = parse_item_text("""アイテムクラス: 占いカード
レアリティ: ノーマル
最後の仕上げ
--------
スタック数: 1/10
""")
    response = ({"id": "qid", "result": [], "total": 0}, {}, False)

    with patch(
        "src.poetore.trade._cached_request_json", return_value=response,
    ) as request:
        result = search_prices(item, league="Standard")

    api_payload = request.call_args.args[1]
    web_payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    assert api_payload["query"]["type"] == "The Finishing Touch"
    assert web_payload["query"]["type"] == "最後の仕上げ"


ITEM = """Item Class: Two Hand Swords
Rarity: Rare
Doom Sever
Reaver Sword
--------
Two Hand Sword
Physical Damage: 108-181 (augmented)
Attacks per Second: 1.74 (augmented)
--------
Item Level: 67
--------
74% increased Physical Damage
"""

MIRRORED_PENUMBRA_RING = """アイテムクラス: 指輪
レアリティ: レア
Pandemonium Loop
Penumbra Ring
--------
装備要求:
レベル: 59
--------
アイテムレベル: 83
--------
{ 暗黙モッド — 呪い }
左の指輪スロット: 受けている呪いの効果が30%減少する
右の指輪スロット: 受けている呪いの効果が30%増加する
--------
{ プレフィックスモッド「凍える」 — ダメージ, 元素, 冷気, アタック }
プレイヤー自身が受けるアタックに16(6-9)から36(13-16)の冷気ダメージを追加する
{ プレフィックスモッド「海賊の」 (ティア: 3) — ドロップ }
見つかるアイテムのレアリティが36(13-18)%増加する
{ サフィックスモッド 「タイタンの」 (ティア: 2) — 能力値 }
筋力 +120(43-50)
{ サフィックスモッド 「拡散の」 (ティア: 3) — マナ }
倒した敵1体ごとに48(-16--25)のマナを失う
{ サフィックスモッド 「迷い子の」 (ティア: 6) — 混沌, 耐性 }
混沌耐性 +14(5-10)%
--------
ミラー状態
"""

WARLORD_SYNDICATES_GARB = """アイテムクラス: 鎧
レアリティ: レア
Honour Jack
Syndicate's Garb
--------
回避力: 1374
--------
装備要求:
レベル: 84
器用さ: 293
--------
ソケット: G G
--------
アイテムレベル: 85
--------
{ プレフィックスモッド「ウォーロードの」 (ティア: 1) — 物理, 元素, 火 }
ヒットによる物理ダメージの15(13-15)%を火ダメージとして受ける
{ サフィックスモッド 「ジャガーの」 (ティア: 3) — 能力値 }
器用さ +40(38-42)
{ サフィックスモッド 「火山の」 (ティア: 3) — 元素, 火, 耐性 }
火耐性 +40(36-41)%
--------
ウォーロードアイテム
"""


def test_japanese_type_mapping_keeps_safe_prefix_of_unequal_item_groups():
    english = (("armour", ({"type": "First Base"}, {"type": "Syndicate's Garb"},
                {"type": "Missing Later"}, {"type": "Unique", "name": "Unique",
                                            "flags": {"unique": True}},
                {"type": "Crusader Gloves", "name": "Repentance",
                 "flags": {"unique": True}})),)
    japanese = (("armour", ({"type": "最初のベース"}, {"type": "シンジケートの服"},
                 {"type": "ユニーク", "name": "ユニーク",
                  "flags": {"unique": True}},
                 {"type": "聖戦士のグローブ", "name": "悔恨",
                  "flags": {"unique": True}})),)
    with patch("src.poetore.trade._trade_item_groups", return_value=english), patch(
        "src.poetore.trade._jp_trade_item_groups", return_value=japanese,
    ):
        assert _japanese_trade_item_type("Syndicate's Garb") == "シンジケートの服"
        # 欠落entry自体を誤った日本語typeへ変換せず、その後のUnique境界で再同期する。
        assert _japanese_trade_item_type("Missing Later") is None
        assert _japanese_trade_item_name("Repentance") == "悔恨"


def test_item_mapping_uses_stable_group_id_instead_of_group_order():
    english = (
        ("accessory", ({"type": "Iron Ring"},)),
        ("armour", ({"type": "Mesh Boots", "name": "Wake of Destruction",
                     "flags": {"unique": True}},)),
    )
    japanese = (
        ("armour", ({"type": "メッシュブーツ", "name": "破滅の軌跡",
                     "flags": {"unique": True}},)),
        ("accessory", ({"type": "鉄の指輪"},)),
    )
    with patch("src.poetore.trade._trade_item_groups", return_value=english), patch(
        "src.poetore.trade._jp_trade_item_groups", return_value=japanese,
    ):
        assert _english_trade_item_type("メッシュブーツ") == "Mesh Boots"
        assert _english_trade_item_name("破滅の軌跡") == "Wake of Destruction"


def test_item_mapping_rejects_ambiguous_localized_identity():
    english = (("weapon", (
        {"type": "Heavy Arrow Quiver"},
        {"type": "Heavy Quiver"},
    )),)
    japanese = (("weapon", (
        {"type": "重い矢筒"},
        {"type": "重い矢筒"},
    )),)
    with patch("src.poetore.trade._trade_item_groups", return_value=english), patch(
        "src.poetore.trade._jp_trade_item_groups", return_value=japanese,
    ):
        assert _english_trade_item_type("重い矢筒") is None


@pytest.mark.parametrize(("localized", "expected"), (
    ("重い矢筒", "Heavy Arrow Quiver"),
    ("原始の矢筒", "Primal Arrow Quiver"),
    ("羽根付きの矢筒", "Feathered Arrow Quiver"),
    ("灼熱の矢筒", "Blazing Arrow Quiver"),
))
def test_confirmed_quiver_overrides_resolve_ambiguous_official_data(
    localized, expected,
):
    assert _english_trade_item_type(localized, "accessory") == expected


def test_confirmed_rabid_rhoa_card_override_is_category_scoped():
    assert _english_trade_item_type(
        "狂犬病のロア", "divination_card",
    ) == "The Rabid Rhoa"
    assert _english_trade_item_type("狂犬病のロア", "captured_beast") is None


def test_329_japanese_copy_resolves_base_type_for_nonunique_items():
    item = ParsedItem("靴", "レア", "破滅の足跡", "メッシュブーツ", "armour")
    with patch(
        "src.poetore.trade._english_trade_item_type", return_value="Mesh Boots",
    ) as item_type, patch(
        "src.poetore.trade._english_trade_item_name",
    ) as item_name:
        assert english_trade_identity(
            item, item.base_type, item.name,
        ) == ("Mesh Boots", "破滅の足跡")
    item_type.assert_called_once_with("メッシュブーツ", "armour")
    item_name.assert_not_called()


def test_329_japanese_copy_resolves_unique_name_and_base_type():
    item = ParsedItem("靴", "ユニーク", "破滅の軌跡", "メッシュブーツ", "armour")
    with patch(
        "src.poetore.trade._english_trade_item_type", return_value="Mesh Boots",
    ), patch(
        "src.poetore.trade._english_trade_item_name", return_value="Wake of Destruction",
    ):
        assert english_trade_identity(
            item, item.base_type, item.name,
        ) == ("Mesh Boots", "Wake of Destruction")


def _trade_item_catalog_payload(type_name="", unique_name=""):
    entries = []
    if type_name:
        entry = {"type": type_name}
        if unique_name:
            entry.update({"name": unique_name, "flags": {"unique": True}})
        entries.append(entry)
    return {"result": [{"id": "armour", "entries": entries}]}


def _storm_sail_item():
    return ParsedItem(
        "盾", "ユニーク", "ストームセールの舵輪", "腐ったラウンドシールド", "armour",
    )


def test_japanese_identity_refreshes_stale_catalog_once_and_reaches_search():
    _trade_response_cache.clear()
    stale = _trade_item_catalog_payload()
    fresh_en = _trade_item_catalog_payload("Rotted Round Shield", "Wheel of the Stormsail")
    fresh_ja = _trade_item_catalog_payload("腐ったラウンドシールド", "ストームセールの舵輪")
    responses = {
        "https://www.pathofexile.com/api/trade/data/items": [stale, fresh_en],
        "https://jp.pathofexile.com/api/trade/data/items": [stale, fresh_ja],
        "https://www.pathofexile.com/api/trade/search/Covens": [
            {"id": "qid", "result": [], "total": 0},
        ],
    }

    def request_json(url, _payload=None):
        return responses[url].pop(0), {}

    with patch("src.poetore.trade._item_entries_cache", None), patch(
        "src.poetore.trade._jp_item_entries_cache", None,
    ), patch("src.poetore.trade._item_groups_cache", None), patch(
        "src.poetore.trade._jp_item_groups_cache", None,
    ), patch("src.poetore.trade._request_json", side_effect=request_json) as request:
        result = search_prices(
            _storm_sail_item(), "腐ったラウンドシールド", "Covens",
            trade_name="ストームセールの舵輪",
        )

    search_call = next(
        call for call in request.call_args_list if "/search/Covens" in call.args[0]
    )
    assert search_call.args[1]["query"]["type"] == "Rotted Round Shield"
    assert search_call.args[1]["query"]["name"] == "Wheel of the Stormsail"
    assert result.query_id == "qid"
    assert request.call_count == 5
    assert not any(responses.values())


def test_japanese_identity_stops_after_one_failed_catalog_refresh():
    stale = _trade_item_catalog_payload()
    responses = {
        "https://www.pathofexile.com/api/trade/data/items": [stale, stale],
        "https://jp.pathofexile.com/api/trade/data/items": [stale, stale],
    }

    def request_json(url):
        return responses[url].pop(0), {}

    with patch("src.poetore.trade._item_entries_cache", None), patch(
        "src.poetore.trade._jp_item_entries_cache", None,
    ), patch("src.poetore.trade._item_groups_cache", None), patch(
        "src.poetore.trade._jp_item_groups_cache", None,
    ), patch("src.poetore.trade._request_json", side_effect=request_json) as request:
        identity = english_trade_identity(
            _storm_sail_item(), "腐ったラウンドシールド", "ストームセールの舵輪",
        )

    assert identity == ("腐ったラウンドシールド", "ストームセールの舵輪")
    assert request.call_count == 4
    assert not any(responses.values())


def test_japanese_identity_does_not_refresh_a_complete_item_catalog():
    responses = {
        "https://www.pathofexile.com/api/trade/data/items": [
            _trade_item_catalog_payload("Rotted Round Shield", "Wheel of the Stormsail"),
        ],
        "https://jp.pathofexile.com/api/trade/data/items": [
            _trade_item_catalog_payload("腐ったラウンドシールド", "ストームセールの舵輪"),
        ],
    }

    def request_json(url):
        return responses[url].pop(0), {}

    with patch("src.poetore.trade._item_entries_cache", None), patch(
        "src.poetore.trade._jp_item_entries_cache", None,
    ), patch("src.poetore.trade._item_groups_cache", None), patch(
        "src.poetore.trade._jp_item_groups_cache", None,
    ), patch("src.poetore.trade._request_json", side_effect=request_json) as request:
        identity = english_trade_identity(
            _storm_sail_item(), "腐ったラウンドシールド", "ストームセールの舵輪",
        )

    assert identity == ("Rotted Round Shield", "Wheel of the Stormsail")
    assert request.call_count == 2
    assert not any(responses.values())


def test_329_japanese_magic_one_line_name_resolves_contained_base_type():
    english = (("flask", ({"type": "Jade Flask"}, {"type": "Blood Sap Tincture"})),)
    japanese = (("flask", ({"type": "翡翠のフラスコ"}, {"type": "血の樹液のチンキ"})),)
    with patch("src.poetore.trade._trade_item_groups", return_value=english), patch(
        "src.poetore.trade._jp_trade_item_groups", return_value=japanese,
    ):
        assert _english_trade_item_type(
            "初学者の 消費の 翡翠のフラスコ",
        ) == "Jade Flask"
        assert _english_trade_item_type(
            "固く握った 殴打の 血の樹液のチンキ",
        ) == "Blood Sap Tincture"


def test_329_unidentified_unique_base_is_not_used_as_unique_name():
    item = ParsedItem("スタッフ", "ユニーク", "ねじれた枝", "ねじれた枝", "weapon")
    with patch(
        "src.poetore.trade._english_trade_item_type", return_value="Gnarled Branch",
    ), patch("src.poetore.trade._english_trade_item_name") as item_name:
        assert english_trade_identity(
            item, item.base_type, item.name,
        ) == ("Gnarled Branch", None)
    item_name.assert_not_called()


def test_warlord_syndicates_garb_web_url_uses_japanese_official_base_type():
    _trade_response_cache.clear()
    item = parse_item_text(WARLORD_SYNDICATES_GARB)
    filters = resolve_trade_stat_filters(item)
    response = ({"id": "qid", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._japanese_trade_item_type",
        side_effect=lambda value: "シンジケートの服"
        if value == "Syndicate's Garb" else None,
    ):
        result = search_prices(
            item, "Syndicate's Garb", "Standard", filters,
            item_level_min=85,
        )
    payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    assert payload["query"]["type"] == "シンジケートの服"
    assert payload["query"]["filters"]["misc_filters"]["filters"]["ilvl"] == {
        "min": 85,
    }


def test_awakened_tier_tags_preserve_each_aggregated_mod():
    modifiers = (
        ItemModifier("命中力 +100", (100,), tier=2),
        ItemModifier("命中力 +200", (200,), tier=2),
    )
    assert _awakened_tier_tags(modifiers) == (2, 2)

    mixed = (
        ItemModifier("命中力 +100", (100,), tier=2),
        ItemModifier("命中力 +300", (300,), tier=1),
    )
    assert _awakened_tier_tags(mixed) == (1, 2)


def test_trade_api_surfaces_rate_limit_immediately():
    response = SimpleNamespace(
        status=429, headers={"Retry-After": "580"}, data=b"{}",
    )
    with patch(
        "src.poetore.trade._trade_http_pool.request", return_value=response,
    ) as request, patch(
        "src.poetore.trade.record_trade_api_event",
    ) as record_event:
        with pytest.raises(Exception) as exc_info:
            _request_json("https://example.invalid", {"query": {}})
    assert str(exc_info.value) == (
        "検索回数が多いため、PoE Trade APIの利用制限に達しました。"
        " 約10分後に、もう一度検索してください。"
    )
    request.assert_called_once()
    assert request.call_args.kwargs["retries"] is False
    assert record_event.call_args.kwargs["status"] == 429
    assert record_event.call_args.kwargs["outcome"] == "http_error"


def test_trade_api_surfaces_rate_limit_without_retry_after():
    response = SimpleNamespace(
        status=429, headers={}, data=b"{}",
    )
    with patch("src.poetore.trade._trade_http_pool.request", return_value=response):
        with pytest.raises(Exception) as exc_info:
            _request_json("https://example.invalid", {"query": {}})
    assert str(exc_info.value) == (
        "検索回数が多いため、PoE Trade APIの利用制限に達しました。"
        " しばらく時間を置いてから、もう一度検索してください。"
    )


def test_trade_api_surfaces_official_error_message():
    response = SimpleNamespace(
        status=400, headers={},
        data=b'{"error":{"code":2,"message":"Unknown item base type"}}',
    )
    with patch("src.poetore.trade._trade_http_pool.request", return_value=response):
        with pytest.raises(Exception) as exc_info:
            _request_json("https://example.invalid", {"query": {}})
    assert "HTTP 400" in str(exc_info.value)
    assert "Unknown item base type" in str(exc_info.value)


def test_trade_http_pool_reuses_connections_without_automatic_retries():
    response = SimpleNamespace(status=200, headers={}, data=b'{"ok":true}')
    with patch(
        "src.poetore.trade._trade_http_pool.request", return_value=response,
    ) as request:
        assert _request_json("https://example.invalid/a")[0] == {"ok": True}
        assert _request_json("https://example.invalid/b")[0] == {"ok": True}

    assert request.call_count == 2
    assert all(call.kwargs["retries"] is False for call in request.call_args_list)


def test_trade_api_retries_read_timeout_once_with_fresh_connection_and_diagnostics(capsys):
    response = SimpleNamespace(status=200, headers={}, data=b'{"ok":true}')
    timeout = urllib3.exceptions.ReadTimeoutError(
        None, "https://example.invalid/api/trade/search/Standard", "timed out",
    )
    payload = {
        "query": {
            "stats": [{
                "type": "and",
                "filters": [{"id": "explicit.stat_1"}, {"id": "explicit.stat_2"}],
            }],
        },
    }
    with patch(
        "src.poetore.trade._trade_http_pool.request",
        side_effect=[timeout, response],
    ) as request, patch(
        "src.poetore.trade._trade_http_pool.clear",
    ) as clear, patch(
        "src.poetore.trade.record_trade_api_event",
    ) as record_event:
        assert _request_json(
            "https://example.invalid/api/trade/search/Standard", payload,
        )[0] == {"ok": True}

    assert request.call_count == 2
    clear.assert_called_once_with()
    assert all(
        call.kwargs["timeout"].total == 20
        for call in request.call_args_list
    )
    output = capsys.readouterr().out
    assert "stage=search_post" in output
    assert "mod_filters=2" in output
    assert "attempt=1" in output
    assert "status=none" in output
    assert "outcome=retrying" in output
    assert "attempt=2" in output
    assert "status=200" in output
    assert "outcome=success" in output
    assert [call.kwargs["outcome"] for call in record_event.call_args_list] == [
        "retrying", "success",
    ]
    assert all("url" not in call.kwargs for call in record_event.call_args_list)
    assert all("payload" not in call.kwargs for call in record_event.call_args_list)


def test_trade_api_retries_read_timeout_only_once_for_result_fetch(capsys):
    timeout = urllib3.exceptions.ReadTimeoutError(
        None, "https://example.invalid/api/trade/fetch/a?query=q", "timed out",
    )
    with patch(
        "src.poetore.trade._trade_http_pool.request",
        side_effect=[timeout, timeout],
    ) as request, patch(
        "src.poetore.trade._trade_http_pool.clear",
    ) as clear:
        with pytest.raises(TradeApiError, match="接続に失敗"):
            _request_json("https://example.invalid/api/trade/fetch/a?query=q")

    assert request.call_count == 2
    clear.assert_called_once_with()
    output = capsys.readouterr().out
    assert "stage=result_fetch_get" in output
    assert "mod_filters=0" in output
    assert "attempt=2" in output
    assert "outcome=failed" in output


def test_trade_api_does_not_retry_non_read_timeout(capsys):
    error = urllib3.exceptions.ConnectTimeoutError(
        None, "https://example.invalid", "connect timed out",
    )
    with patch(
        "src.poetore.trade._trade_http_pool.request", side_effect=error,
    ) as request, patch(
        "src.poetore.trade._trade_http_pool.clear",
    ) as clear:
        with pytest.raises(TradeApiError, match="接続に失敗"):
            _request_json("https://example.invalid/api/trade/search/Standard", {"query": {}})

    request.assert_called_once()
    clear.assert_not_called()
    assert "outcome=failed" in capsys.readouterr().out


def test_trade2_search_persists_sanitized_stage_mod_count_and_status():
    response = SimpleNamespace(
        status=200, headers={}, data=b'{"id":"query-id","result":[]}',
    )
    payload = {
        "query": {
            "stats": [
                {"type": "and", "filters": [
                    {"id": "explicit.stat_1"},
                    {"id": "explicit.stat_2"},
                ]},
                {"type": "not", "filters": [{"id": "explicit.stat_3"}]},
            ],
        },
    }
    with patch(
        "src.poetore.trade._trade_http_pool.request", return_value=response,
    ), patch(
        "src.poetore.trade.record_trade_api_event",
    ) as record_event:
        _request_json(
            "https://www.pathofexile.com/api/trade2/search/poe2/Standard",
            payload,
        )

    details = record_event.call_args.kwargs
    assert details["stage"] == "search_post"
    assert details["method"] == "POST"
    assert details["mod_filters"] == 3
    assert details["status"] == 200
    assert details["outcome"] == "success"
    assert details["elapsed_ms"] >= 0
    assert "url" not in details
    assert "payload" not in details


def test_weapon_search_uses_english_base_rarity_and_comparable_pdps():
    item = parse_item_text(ITEM)
    filters = resolve_trade_stat_filters(item)
    query = build_search_query(item, "Reaver Sword", filters)["query"]
    assert query["type"] == "Reaver Sword"
    assert query["filters"]["type_filters"]["filters"]["rarity"]["option"] == "nonunique"
    assert query["filters"]["weapon_filters"]["filters"]["pdps"]["min"] == 271.0
    assert query["status"]["option"] == "securable"
    assert round(physical_dps(item), 2) == 251.43
    assert round(physical_dps_at_20_quality(item), 2) == 301.72


def test_weapon_search_strips_superior_display_prefix_from_base_type():
    item = parse_item_text(ITEM)
    assert build_search_query(item, "Superior Ezomyte Blade")["query"]["type"] == "Ezomyte Blade"
    assert build_search_query(item, "上質な エゾマイトの刃")["query"]["type"] == "エゾマイトの刃"


def test_nonunique_gear_can_search_all_bases_in_the_same_item_class():
    sword = parse_item_text(ITEM)
    sword_query = build_search_query(
        sword, "Reaver Sword", exact_base_type=False,
    )["query"]
    assert "type" not in sword_query
    assert sword_query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "weapon.twosword"
    }
    assert sword_query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "nonunique"
    }

    armour = parse_item_text("""Item Class: Body Armours
Rarity: Rare
Test Armour
Sacred Chainmail
--------
Item Level: 94
""")
    armour_query = build_search_query(
        armour, "Sacred Chainmail", exact_base_type=False,
    )["query"]
    assert "type" not in armour_query
    assert armour_query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "armour.chest"
    }


@pytest.mark.parametrize(("item_text", "base_type", "category"), [
    ("""Item Class: Jewels
Rarity: Rare
Test Jewel
Crimson Jewel
--------
Item Level: 84
""", "Crimson Jewel", "jewel.base"),
    ("""Item Class: Abyss Jewels
Rarity: Rare
Test Jewel
Ghastly Eye Jewel
--------
Item Level: 84
""", "Ghastly Eye Jewel", "jewel.abyss"),
])
def test_nonunique_jewels_can_search_their_whole_jewel_category(
    item_text, base_type, category,
):
    item = parse_item_text(item_text)
    query = build_search_query(item, base_type, exact_base_type=False)["query"]
    assert "type" not in query
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": category
    }


@pytest.mark.parametrize("preset", [PRESET_FINISHED, PRESET_BASE])
def test_fractured_abyss_jewel_can_switch_between_category_and_exact_base(preset):
    item = ParsedItem(
        item_class="Abyss Jewels", rarity="Rare", name="Test Jewel",
        base_type="Ghastly Eye Jewel", category="abyss_jewel", item_level=84,
        modifiers=(ItemModifier(
            "+35 to maximum Life", (35.0,), kind="fractured",
            stat_id="fractured.stat_3299347043",
        ),),
        raw_text="fractured abyss jewel",
    )
    assert available_trade_presets(item) == (PRESET_FINISHED, PRESET_BASE)

    broad = build_search_query(
        item, item.base_type, (), preset=preset, exact_base_type=False,
    )["query"]
    assert "type" not in broad
    assert broad["filters"]["type_filters"]["filters"]["category"] == {
        "option": "jewel.abyss"
    }

    exact = build_search_query(
        item, item.base_type, (), preset=preset, exact_base_type=True,
    )["query"]
    assert exact["type"] == "Ghastly Eye Jewel"
    assert "category" not in exact["filters"].get("type_filters", {}).get("filters", {})


def test_magic_single_line_affixed_name_resolves_longest_official_base():
    entries = (
        {"type": "Wand", "flags": {}},
        {"type": "Imbued Wand", "flags": {}},
        {"type": "The Imbued Wand", "flags": {"unique": True}},
    )
    with patch("src.poetore.trade._trade_item_entries", return_value=entries):
        assert resolve_official_base_type("Dissolution Imbued Wand of Torment") == "Imbued Wand"


def test_search_auto_resolves_magic_single_line_detail_name_before_api():
    item = ParsedItem(
        "ワンド", "マジック", "酩薬の 痛憤の 浸潤のワンド",
        "酩薬の 痛憤の 浸潤のワンド", "weapon", item_level=84,
    )
    entries = ({"type": "Imbued Wand", "flags": {}},)
    response = ({"id": "qid", "result": [], "total": 0}, {}, False)
    with patch("src.poetore.trade._trade_item_entries", return_value=entries), patch(
        "src.poetore.trade._cached_request_json", return_value=response,
    ) as request:
        search_prices(item, "Dissolution Imbued Wand of Torment", league="Standard")
    assert request.call_args.args[1]["query"]["type"] == "Imbued Wand"


def test_normal_search_rejects_japanese_identity_before_api_request():
    item = parse_item_text(ITEM)
    with patch(
        "src.poetore.trade._english_trade_item_type", return_value=None,
    ), patch(
        "src.poetore.trade._clear_trade_item_catalog_cache",
    ) as refresh_catalog, patch(
        "src.poetore.trade._cached_request_json",
    ) as request_json, pytest.raises(
        TradeApiError, match="英語のアイテム名またはベースタイプ",
    ):
        search_prices(
            item, "上質な エゾマイトの刃", league="Standard",
            stat_filters=(TradeStatFilter(
                "property.physical_dps", "物理DPS", 139.9, "property", True,
            ),),
        )
    refresh_catalog.assert_called_once_with()
    request_json.assert_not_called()


def test_normal_equipment_defaults_to_any_currency():
    item = parse_item_text(ITEM)
    assert default_trade_currency(item) == "any"
    query = build_search_query(item, "Reaver Sword")["query"]
    trade_filters = query["filters"]["trade_filters"]["filters"]
    assert trade_filters == {"collapse": {"option": "true"}}
    assert "price" not in trade_filters


def test_consumable_craftable_item_defaults_to_chaos_and_divine():
    item = parse_item_text("""Item Class: Expedition Logbooks
Rarity: Rare
Test Logbook
Expedition Logbook
--------
Item Level: 83
""")
    assert item.category == "expedition_logbook"
    assert default_trade_currency(item) == "chaos_divine"
    query = build_search_query(item, trade_currency=default_trade_currency(item))["query"]
    assert query["filters"]["trade_filters"]["filters"]["price"] == {
        "option": "chaos_divine"
    }


def test_unique_item_defaults_to_any_currency_even_when_not_craftable():
    item = parse_item_text("""Item Class: Flasks
Rarity: Unique
Test Flask
Silver Flask
--------
Item Level: 80
""")
    assert default_trade_currency(item) == "any"


def test_all_supported_trade_currency_options_map_to_api_values():
    item = parse_item_text(ITEM)
    expected = {
        "chaos": "chaos", "divine": "divine", "chaos_divine": "chaos_divine",
    }
    for selected, api_value in expected.items():
        query = build_search_query(item, trade_currency=selected)["query"]
        assert query["filters"]["trade_filters"]["filters"]["price"]["option"] == api_value


def test_stat_filter_supports_maximum_exact_and_trade_inversion():
    item = parse_item_text(ITEM)
    filters = (
        TradeStatFilter("explicit.low", "低いほど良い", None, "suffix", True, 12),
        TradeStatFilter("explicit.exact", "完全一致", 3, "suffix", True, 3),
        TradeStatFilter("explicit.inverted", "API符号反転", 10, "suffix", True, 20, None, 1.0, True),
    )
    query = build_search_query(item, "Reaver Sword", filters)["query"]
    assert query["stats"][0]["filters"] == [
        {"id": "explicit.low", "value": {"max": 12}},
        {"id": "explicit.exact", "value": {"min": 3, "max": 3}},
        {"id": "explicit.inverted", "value": {"min": -20, "max": -10}},
    ]


def test_infamous_slower_rage_loss_uses_negative_faster_value():
    item = parse_item_text("""アイテムクラス: 兜
レアリティ: レア
恐ろしい堅塁
征服者のヘルメット
--------
アーマー: 615 (augmented)
--------
アイテムレベル: 85
--------
{ プレフィックスモッド「悪名高い」 (ティア: 1) }
憤怒の固有効果による喪失が20%遅くなる
(この効果は直近にヒット受けていないか憤怒を獲得していない時の憤怒の減少にのみ影響を与える)
""")
    filters = resolve_trade_stat_filters(item)
    infamous = next(
        row for row in filters if row.stat_id == "explicit.stat_3645269560"
    )
    assert infamous.generation == "infamous"
    assert infamous.inverted is True
    assert unresolved_modifier_warnings(item, filters) == ()

    query = build_search_query(
        item, stat_filters=(replace(infamous, enabled=True),),
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "explicit.stat_3645269560",
        "value": {"max": -20.0},
    }]


def test_doppelgangers_guise_reduced_damage_taken_resolves_more_stat():
    item = parse_item_text("""アイテムクラス: 鎧
レアリティ: ユニーク
ドッペルゲンガーの装い
サディストの服
--------
品質: +20% (augmented)
回避力: 564 (augmented)
エナジーシールド: 122 (augmented)
--------
装備要求:
レベル: 72
筋力: 72
器用さ: 103 (unmet)
知性: 159 (unmet)
--------
ソケット: W-B-R-G-W-B
--------
アイテムレベル: 86
--------
{ ユニークモッド }
レベル20錯乱スキルを付与する
{ ユニークモッド — クリティカル }
狂気状態の時にクリティカル率が58(40-60)%上昇する
{ ユニークモッド }
狂気状態の時にプレイヤーのヒットにより倒された敵は破壊される
{ ユニークモッド — 物理, 混沌 }
正気状態の時に受ける物理ダメージおよび混沌ダメージが40(40-30)%低下する
{ ユニークモッド — ライフ }
正気状態の時にヒットを受けるとライフの10%を1秒かけて自動回復する
--------
我らの内には純粋なる悪意の存在がおり、
我らが己に言い聞かせる嘘によってのみ抑えられている。""")
    filters = resolve_trade_stat_filters(item)
    sane = next(
        row for row in filters if row.stat_id == "explicit.stat_388639924"
    )

    assert sane.inverted is True
    assert sane.read_value == 40.0
    assert unresolved_modifier_warnings(item, filters) == ()
    query = build_search_query(
        item, stat_filters=(replace(sane, enabled=True),),
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "explicit.stat_388639924",
        "value": {"max": -40.0},
    }]


def test_reduced_curse_effect_flask_uses_awakened_positive_minimum():
    item = parse_item_text("""アイテムクラス: ユーティリティフラスコ
レアリティ: マジック
医者の モッキングバードの 水銀のフラスコ
--------
アイテムレベル: 84
--------
{ サフィックスモッド 「モッキングバードの」 (ティア: 4) }
効果中にプレイヤーに対する呪いの効果が45(47-42)%減少する
""")
    filters = resolve_trade_stat_filters(item)
    curse = next(
        row for row in filters if row.stat_id == "explicit.stat_4265534424"
    )

    assert (curse.min_value, curse.max_value, curse.inverted) == (40.0, None, False)
    query = build_search_query(
        item, stat_filters=(replace(curse, enabled=True),),
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "explicit.stat_4265534424",
        "value": {"min": 40.0},
    }]


@pytest.mark.parametrize(("stat_id", "line", "suffix"), [
    (
        "explicit.stat_1574578643",
        "ピュリティオブエレメントの影響を受けている間受ける反射元素ダメージの66%を防ぐ",
        "",
    ),
    (
        "explicit.stat_2255585376",
        "デターミネーションの影響を受けている間受ける反射物理ダメージの66%を防ぐ",
        "",
    ),
    (
        "explicit.stat_3829555156",
        "右の指輪スロット: プレイヤーおよびミニオンは反射物理ダメージの110%を防ぐ",
        "",
    ),
    (
        "explicit.stat_3991837781",
        "左の指輪スロット: プレイヤーおよびミニオンは反射元素ダメージの110%を防ぐ",
        "",
    ),
    (
        "implicit.stat_1973340656",
        "アトラスのピナクルボスが付近にいる場合、ミニオンは受ける反射ダメージの90%を防ぐ",
        " (implicit)",
    ),
    (
        "implicit.stat_2467518140",
        "ミニオンは受ける反射ダメージの66%を防ぐ",
        " (implicit)",
    ),
    (
        "crafted.stat_603134774",
        "効果中は反射ダメージの60%を防ぐ",
        " (crafted)",
    ),
    (
        "explicit.stat_603134774",
        "効果中は反射ダメージの60%を防ぐ",
        "",
    ),
    (
        "implicit.stat_2173565521",
        "アトラスのピナクルボスが付近にいる場合、反射ダメージの90%を防ぐ",
        " (implicit)",
    ),
    (
        "implicit.stat_2510655429",
        "反射ダメージの66%を防ぐ",
        " (implicit)",
    ),
])
def test_reflected_damage_prevention_uses_positive_trade_minimum(
    stat_id, line, suffix,
):
    item = parse_item_text(f"""アイテムクラス: 胴体防具
レアリティ: レア
反射監査用胴体
ヴァールレガリア
--------
アイテムレベル: 86
--------
{line}{suffix}
""")
    stat_filter = next(
        row for row in resolve_trade_stat_filters(item) if row.stat_id == stat_id
    )

    assert stat_filter.inverted is False
    assert stat_filter.min_value is not None and stat_filter.min_value > 0
    assert stat_filter.max_value is None
    query = build_search_query(
        item, stat_filters=(replace(stat_filter, enabled=True),),
    )["query"]
    sent = query["stats"][0]["filters"][0]
    assert sent["id"] == stat_id
    assert sent["value"]["min"] > 0
    assert "max" not in sent["value"]


def test_high_item_level_unfinished_rare_has_finished_and_base_presets():
    item = parse_item_text(ITEM.replace("Item Level: 67", "Item Level: 85"))
    assert available_trade_presets(item) == (PRESET_FINISHED, PRESET_BASE)
    rows = resolve_trade_stat_filters(item, PRESET_BASE)
    by_id = {row.stat_id: row for row in rows}
    assert by_id["property.item_level"] == TradeStatFilter(
        "property.item_level", "アイテムレベル", 85.0, "base", True,
        read_value=85.0,
        selection_reason="クラフト価値のあるアイテムレベル",
    )
    assert not by_id["property.physical_dps"].enabled
    assert not by_id["property.aps"].enabled


def test_corrupted_japanese_claw_can_search_uncorrupted_base_item():
    item = parse_item_text("""アイテムクラス: 鉤爪
レアリティ: レア
枯れた棘
帝国の鉤爪
--------
鉤爪
物理ダメージ: 25-65
元素ダメージ: 8-15 (augmented)
クリティカル率: 8.89% (augmented)
秒間アタック回数: 1.94 (augmented)
武器攻撃距離：1.1 メートル
--------
装備要求:
レベル: 68
器用さ: 131
知性: 95
--------
ソケット: W-G W
--------
アイテムレベル: 84
--------
{ 暗黙モッド — ライフ, アタック }
ヒットを与えた敵1体ごとに46のライフを付与する
--------
{ プレフィックスモッド「燻る」 (ティア: 9) — ダメージ, 元素, 火, アタック }
8(8-10)から15(15-18)の火ダメージを追加する
{ サフィックスモッド 「名声の」 (ティア: 3) — アタック, スピード }
アタックスピードが21(20-22)%増加する
{ サフィックスモッド 「刺突の」 (ティア: 3) — アタック, クリティカル }
クリティカル率が27(25-29)%増加する
{ サフィックスモッド 「陶酔の」 (ティア: 2) — マナ }
マナ自動回復レートが55(50-59)%増加する
--------
コラプト状態
""")

    assert item.category == "weapon"
    assert available_trade_presets(item) == (PRESET_FINISHED, PRESET_BASE)
    filters = resolve_trade_stat_filters(item, PRESET_BASE, "Imperial Claw")
    query = build_search_query(
        item, "Imperial Claw", filters, preset=PRESET_BASE,
        # コピー元の状態が渡されても、クラフト用ベースは非コラプトに固定する。
        include_corrupted="only", item_level_min=84,
    )["query"]

    assert query["type"] == "Imperial Claw"
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "nonunique",
    }
    misc = query["filters"]["misc_filters"]["filters"]
    assert misc["ilvl"] == {"min": 84}
    assert misc["corrupted"] == {"option": "false"}
    assert query["stats"][0]["filters"] == [{
        "id": "implicit.stat_821021828",
        "value": {"min": 46.0},
    }]


def test_base_preset_uses_exact_base_nonunique_ilvl_and_craftable_state():
    item = parse_item_text(ITEM.replace("Item Level: 67", "Item Level: 88"))
    filters = resolve_trade_stat_filters(item, PRESET_BASE)
    query = build_search_query(
        item, "Reaver Sword", filters, preset=PRESET_BASE,
    )["query"]
    assert query["type"] == "Reaver Sword"
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "nonunique"}
    misc = query["filters"]["misc_filters"]["filters"]
    assert misc["ilvl"] == {"min": 86.0}
    assert misc["corrupted"] == {"option": "false"}
    assert misc["mirrored"] == {"option": "false"}
    assert query["stats"][0]["filters"] == []


def test_finished_or_low_level_items_do_not_offer_base_preset():
    low_level = parse_item_text(ITEM)
    crafted = parse_item_text(ITEM.replace("Item Level: 67", "Item Level: 85").replace(
        "74% increased Physical Damage", "+50 to maximum Life (crafted)",
    ))
    quality_20 = parse_item_text(ITEM.replace(
        "Physical Damage: 108-181 (augmented)",
        "Quality: +20% (augmented)\nPhysical Damage: 108-181 (augmented)",
    ).replace("Item Level: 67", "Item Level: 85"))
    corrupted = parse_item_text(ITEM.replace("Item Level: 67", "Item Level: 85").replace(
        "74% increased Physical Damage", "74% increased Physical Damage\nCorrupted",
    ))
    for item in (low_level, crafted, quality_20):
        assert available_trade_presets(item) == (PRESET_FINISHED,)
    assert available_trade_presets(corrupted) == (PRESET_FINISHED, PRESET_BASE)


def test_fractured_item_can_offer_base_preset_below_ilvl_82():
    item = parse_item_text(ITEM.replace(
        "74% increased Physical Damage",
        '{ Fractured Prefix Modifier }\n74% increased Physical Damage',
    ))
    entries = ({
        "id": "fractured.phys", "text": "#% increased Physical Damage", "type": "fractured",
    },)
    assert available_trade_presets(item) == (PRESET_FINISHED, PRESET_BASE)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item, PRESET_BASE)
    by_id = {row.stat_id: row for row in filters}
    assert by_id["property.item_level"].enabled
    assert by_id["fractured.phys"].enabled
    assert not by_id["property.physical_dps"].enabled
    assert not by_id["property.aps"].enabled
    query = build_search_query(item, "Reaver Sword", filters, preset=PRESET_BASE)["query"]
    misc = query["filters"]["misc_filters"]["filters"]
    assert misc["fractured_item"] == {"option": "true"}
    assert misc["synthesised_item"] == {"option": "false"}
    assert query["stats"][0]["filters"] == [
        {"id": "fractured.phys", "value": {"min": 74.0}},
    ]


def test_low_level_magic_can_offer_base_preset_only_when_explicitly_enabled():
    item = ParsedItem(
        "Rings", "Magic", "Healthy Ruby Ring", "Ruby Ring", "ring",
        item_level=75, raw_text="low-level magic ring",
    )

    assert available_trade_presets(item) == (PRESET_FINISHED,)
    assert available_trade_presets(
        item, allow_low_level_magic=True,
    ) == (PRESET_FINISHED, PRESET_BASE)


def test_quality_twenty_fractured_armour_still_offers_base_preset():
    item = parse_item_text("""アイテムクラス: 靴
レアリティ: レア
腐敗した足取り
ウォーロックブーツ
--------
品質: +20% (augmented)
エナジーシールド: 194 (augmented)
--------
アイテムレベル: 85
--------
{ フラクチャー プレフィックスモッド「競技者の」 (ティア: 1) — ライフ }
最大ライフ +122(115-129)
--------
フラクチャーアイテム
""")
    entries = ({
        "id": "fractured.stat_3299347043",
        "text": "+# to maximum Life",
        "type": "fractured",
    },)

    assert available_trade_presets(item) == (PRESET_FINISHED, PRESET_BASE)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item, PRESET_BASE)

    fractured = next(
        row for row in filters
        if row.stat_id == "fractured.stat_3299347043"
    )
    assert fractured.enabled
    query = build_search_query(
        item, "Warlock Boots", filters, preset=PRESET_BASE,
    )["query"]
    assert query["filters"]["misc_filters"]["filters"]["fractured_item"] == {
        "option": "true",
    }
    assert query["stats"][0]["filters"] == [{
        "id": "fractured.stat_3299347043",
        "value": {"min": 122.0},
    }]


@pytest.mark.parametrize("blocked_flag", ("corrupted", "mirrored"))
def test_unmodifiable_fractured_item_does_not_offer_base_preset(blocked_flag):
    item = ParsedItem(
        "Body Armours", "Rare", "Test Mantle", "Vaal Regalia", "armour",
        item_level=85, flags=(blocked_flag,),
        modifiers=(
            ItemModifier(
                "+100 to maximum Life", (100,), kind="fractured",
                ref="+# to maximum Life", stat_id="fractured.life",
            ),
        ),
    )

    expected = (
        (PRESET_FINISHED, PRESET_BASE)
        if blocked_flag == "corrupted" else (PRESET_FINISHED,)
    )
    assert available_trade_presets(item) == expected


@pytest.mark.parametrize("strong_flag", ("synthesised", "influence:elder"))
def test_crafted_item_with_strong_crafting_identity_offers_base_preset(
        strong_flag):
    item = ParsedItem(
        "Boots", "Rare", "Test Boots", "Warlock Boots", "armour",
        item_level=85, flags=(strong_flag,),
        modifiers=(
            ItemModifier(
                "+20 to maximum Energy Shield", (20,), kind="crafted",
                ref="+# to maximum Energy Shield", stat_id="crafted.es",
            ),
        ),
    )

    assert available_trade_presets(item) == (PRESET_FINISHED, PRESET_BASE)


def test_japanese_329_fractured_local_mod_uses_stat_id_when_trade_text_has_local_suffix():
    item = parse_item_text("""アイテムクラス: 手袋
レアリティ: レア
巻き込む前脚
賢者のグローブ
--------
エナジーシールド: 110 (augmented)
--------
アイテムレベル: 85
--------
{ フラクチャー プレフィックスモッド「恐れ知らずな」 (ティア: 3) — 防御, エナジーシールド }
エナジーシールドが74(68-79)%増加する
--------
フラクチャーアイテム
""")
    entries = ({
        "id": "fractured.stat_4015621042",
        "text": "エナジーシールドが#%増加する (ローカル)",
        "type": "fractured",
    },)

    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item, PRESET_BASE)

    fractured = next(row for row in filters if row.kind == "fractured")
    assert fractured.stat_id == "fractured.stat_4015621042"
    assert fractured.min_value == 74.0
    assert fractured.enabled is True

    query = build_search_query(
        item, "Sage's Gloves", filters, preset=PRESET_BASE,
    )["query"]
    misc = query["filters"]["misc_filters"]["filters"]
    assert misc["fractured_item"] == {"option": "true"}
    assert query["stats"][0]["filters"] == [{
        "id": "fractured.stat_4015621042",
        "value": {"min": 74.0},
    }]


def test_influenced_and_synthesised_items_add_strict_base_conditions():
    item = parse_item_text(ITEM.replace("Item Level: 67", "Item Level: 70").replace(
        "74% increased Physical Damage",
        "74% increased Physical Damage\nShaper Item\nElder Item\nSynthesised Item",
    ))
    assert available_trade_presets(item) == (PRESET_FINISHED, PRESET_BASE)
    filters = resolve_trade_stat_filters(item, PRESET_BASE)
    assert [(row.stat_id, row.enabled) for row in filters if row.enabled] == [
        ("property.item_level", True),
        ("pseudo.pseudo_has_shaper_influence", True),
        ("pseudo.pseudo_has_elder_influence", True),
    ]
    query = build_search_query(item, "Reaver Sword", filters, preset=PRESET_BASE)["query"]
    assert query["filters"]["misc_filters"]["filters"]["synthesised_item"] == {"option": "true"}
    assert query["filters"]["misc_filters"]["filters"]["fractured_item"] == {"option": "false"}
    assert query["stats"][0]["filters"] == [
        {"id": "pseudo.pseudo_has_shaper_influence", "value": {}},
        {"id": "pseudo.pseudo_has_elder_influence", "value": {}},
    ]


def test_rare_base_preset_does_not_keep_replaceable_explicit_mods_or_empty_slots():
    item = parse_item_text("""アイテムクラス: 指輪
レアリティ: レア
試作品
ルビーの指輪
--------
アイテムレベル: 85
--------
{ プレフィックスモッド「健康な」 (ティア: 1) }
最大ライフ +100(90-100)
{ プレフィックスモッド「普通の」 (ティア: 3) }
最大マナ +50(45-55)
{ サフィックスモッド「火炎の」 (ティア: 2) }
火耐性 +40(36-41)%
""")
    entries = (
        {"id": "explicit.life", "text": "最大ライフ +#", "type": "explicit"},
        {"id": "explicit.mana", "text": "最大マナ +#", "type": "explicit"},
        {"id": "explicit.fire", "text": "火耐性 +#%", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item, PRESET_BASE)
    enabled = [(row.stat_id, row.min_value) for row in filters if row.enabled]
    assert enabled == [("property.item_level", 85.0)]
    assert not any(row.stat_id.startswith("explicit.") for row in filters)
    assert not any(row.kind == "craft" for row in filters)


def test_magic_base_preset_shows_all_explicit_mods_but_enables_only_t1_t2():
    item = parse_item_text("""Item Class: Rings
Rarity: Magic
Healthy Ruby Ring
Ruby Ring
--------
Item Level: 85
--------
{ Prefix Modifier (Tier: 1) }
+100 to maximum Life
{ Suffix Modifier (Tier: 3) }
+25% to Fire Resistance
""")
    entries = (
        {"id": "explicit.life", "text": "+# to maximum Life", "type": "explicit"},
        {"id": "explicit.fire", "text": "+#% to Fire Resistance", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item, PRESET_BASE)
    by_id = {row.stat_id: row for row in filters}
    assert by_id["explicit.life"].enabled is True
    assert by_id["explicit.fire"].enabled is False
    default_query = build_search_query(item, "Ruby Ring", filters, preset=PRESET_BASE)["query"]
    exact_query = build_search_query(
        item, "Ruby Ring", filters, preset=PRESET_BASE, magic_exact=True,
    )["query"]
    assert "type_filters" not in default_query["filters"]
    assert exact_query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "magic"}


@pytest.mark.parametrize(("element", "tier", "direct_on", "total_on"), [
    ("Cold", 2, False, True),
    ("Fire", 1, False, True),
    ("Lightning", 3, False, False),
    ("Cold", None, False, False),
    ("Chaos", 2, True, None),
])
def test_magic_base_uses_total_elemental_resistance_instead_of_direct_default(
    element, tier, direct_on, total_on,
):
    tier_text = f" (Tier: {tier})" if tier is not None else ""
    item = parse_item_text(f"""Item Class: Rings
Rarity: Magic
Healthy Ruby Ring
Ruby Ring
--------
Item Level: 85
--------
{{ Prefix Modifier (Tier: 1) }}
+100 to maximum Life
{{ Suffix Modifier{tier_text} }}
+30% to {element} Resistance
""")
    entries = (
        {"id": "explicit.life", "text": "+# to maximum Life", "type": "explicit"},
        {"id": "explicit.resist", "text": f"+#% to {element} Resistance", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        rows = resolve_trade_stat_filters(item, PRESET_BASE)
    by_id = {row.stat_id: row for row in rows}
    total_id = "pseudo.pseudo_total_elemental_resistance"
    assert by_id["explicit.resist"].enabled is direct_on
    if total_on is None:
        assert total_id not in by_id
    else:
        assert by_id[total_id].enabled is total_on
        assert by_id[total_id].min_value == 30
    query = build_search_query(item, "Ruby Ring", rows, preset=PRESET_BASE)["query"]
    sent = {row["id"] for group in query["stats"] for row in group["filters"]}
    assert sent == {
        stat_id for stat_id, enabled in (
            ("explicit.life", True), ("explicit.resist", direct_on), (total_id, total_on),
        ) if enabled
    }


def test_dedicated_exact_magic_flask_uses_nonunique_rarity_like_awakened():
    item = ParsedItem(
        "Utility Flasks", "Magic", "Test Flask", "Granite Flask", "flask",
        item_level=85,
    )

    default_query = build_search_query(item, "Granite Flask")["query"]
    magic_query = build_search_query(
        item, "Granite Flask", magic_exact=True,
    )["query"]

    assert default_query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "nonunique",
    }
    assert magic_query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "nonunique",
    }


@pytest.mark.parametrize("category", [
    "map", "memory_line", "heist_contract", "heist_blueprint",
    "tincture", "sanctum_relic", "charm", "idol",
])
def test_dedicated_exact_magic_items_exclude_uniques_like_awakened(category):
    item = ParsedItem(
        "Test Items", "Magic", "Test Item", "Test Base", category,
        item_level=85,
    )

    query = build_search_query(item, "Test Base")["query"]

    assert query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "nonunique",
    }


def test_unique_flask_still_uses_unique_rarity():
    item = ParsedItem(
        "Utility Flasks", "Unique", "Kiara's Determination", "Silver Flask", "flask",
        item_level=85,
    )

    query = build_search_query(
        item, "Silver Flask", trade_name="Kiara's Determination",
    )["query"]

    assert query["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "unique",
    }


def test_nonexact_accessory_search_uses_item_class_category():
    cases = (
        ("Rings", "Ruby Ring", "accessory.ring"),
        ("指輪", "ルビーの指輪", "accessory.ring"),
        ("Amulets", "Gold Amulet", "accessory.amulet"),
        ("Belts", "Leather Belt", "accessory.belt"),
    )
    for item_class, base_type, expected_category in cases:
        item = ParsedItem(
            item_class=item_class, rarity="Rare", name=base_type,
            base_type=base_type, category="accessory", item_level=80,
        )
        query = build_search_query(
            item, base_type, (), preset=PRESET_FINISHED, exact_base_type=False,
        )["query"]
        assert "type" not in query
        assert query["filters"]["type_filters"]["filters"]["category"] == {
            "option": expected_category,
        }


def test_normal_unidentified_and_magic_abyss_do_not_offer_base_preset():
    normal = parse_item_text(ITEM.replace("Rarity: Rare", "Rarity: Normal").replace(
        "Storm Reach\nReaver Sword", "Reaver Sword",
    ).replace("Item Level: 67", "Item Level: 85"))
    unidentified = parse_item_text(ITEM.replace("Item Level: 67", "Item Level: 85").replace(
        "74% increased Physical Damage", "74% increased Physical Damage\nUnidentified",
    ))
    abyss = parse_item_text("""Item Class: Abyss Jewels
Rarity: Magic
Test Jewel
Searching Eye Jewel
--------
Item Level: 84
""")
    for item in (normal, unidentified, abyss):
        assert available_trade_presets(item) == (PRESET_FINISHED,)


@pytest.mark.parametrize(("item_class", "base_type", "category"), (
    ("Two Hand Swords", "Reaver Sword", "weapon"),
    ("Body Armours", "Vaal Regalia", "armour"),
    ("Rings", "Ruby Ring", "accessory"),
    ("Jewels", "Crimson Jewel", "jewel"),
    ("Abyss Jewels", "Searching Eye Jewel", "abyss_jewel"),
    ("Cluster Jewels", "Large Cluster Jewel", "cluster_jewel"),
))
def test_normal_craftable_items_exclude_fractured_results(
    item_class, base_type, category,
):
    item = ParsedItem(
        item_class, "Normal", "", base_type, category, item_level=84,
    )

    assert available_trade_presets(item) == (PRESET_FINISHED,)
    query = build_search_query(item, base_type, preset=PRESET_FINISHED)["query"]
    misc = query["filters"]["misc_filters"]["filters"]

    assert misc["fractured_item"] == {"option": "false"}


@pytest.mark.parametrize(("flags", "modifiers"), (
    (("corrupted",), ()),
    (("mirrored",), ()),
    ((), (ItemModifier("+10 to Strength", (10,), kind="fractured"),)),
))
def test_awakened_fractured_exclusion_skips_unmodifiable_or_fractured_source(
    flags, modifiers,
):
    item = ParsedItem(
        "Rings", "Normal", "", "Ruby Ring", "accessory",
        item_level=84, flags=flags, modifiers=modifiers,
    )

    query = build_search_query(item, "Ruby Ring", preset=PRESET_FINISHED)["query"]
    misc = query["filters"].get("misc_filters", {}).get("filters", {})

    assert "fractured_item" not in misc


@pytest.mark.parametrize(("strands", "expected_enabled"), (
    (59, False),
    (60, True),
    (64, True),
))
def test_base_preset_uses_awakened_memory_strands_threshold(
        strands, expected_enabled):
    item = parse_item_text(f"""Item Class: Two Hand Swords
Rarity: Rare
Test Sword
Reaver Sword
--------
Memory Strands: {strands}
--------
Item Level: 85
--------
+25% to Global Critical Strike Multiplier (implicit)
--------
{{ Enchant Modifier }}
10% increased Attack Speed
""")
    entries = (
        {"id": "implicit.crit", "text": "+#% to Global Critical Strike Multiplier", "type": "implicit"},
        {"id": "enchant.speed", "text": "#% increased Attack Speed", "type": "enchant"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item, PRESET_BASE)
    by_id = {row.stat_id: row for row in filters}
    assert by_id["implicit.crit"].enabled is True
    assert by_id["enchant.speed"].enabled is True
    assert by_id["property.memory_strands"].enabled is expected_enabled


def test_finished_preset_hides_memory_strands_even_above_threshold():
    item = parse_item_text("""Item Class: Rings
Rarity: Rare
Test Ring
Manifold Ring
--------
Memory Strands: 64
--------
Item Level: 86
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item)
    strands = next(row for row in filters if row.stat_id == "property.memory_strands")
    assert strands.enabled is False
    assert strands.hidden_reason


def test_finished_preset_keeps_awakened_fractured_exclusion_only():
    item = parse_item_text(ITEM.replace(
        "74% increased Physical Damage", "74% increased Physical Damage\nHunter Item",
    ))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item, PRESET_FINISHED)
    query = build_search_query(item, "Reaver Sword", filters, preset=PRESET_FINISHED)["query"]
    misc = query["filters"].get("misc_filters", {}).get("filters", {})
    assert "synthesised_item" not in misc
    assert misc["fractured_item"] == {"option": "false"}
    assert not any(
        row.get("id") == "pseudo.pseudo_has_hunter_influence"
        for row in query["stats"][0]["filters"]
    )


def test_mixed_weapon_selects_total_dps_and_dominant_component_only():
    item = parse_item_text(ITEM.replace(
        "Physical Damage: 108-181 (augmented)",
        "Physical Damage: 108-181 (augmented)\nElemental Damage: 10-20, 20-30",
    ))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item)
    enabled = {row.stat_id: row.min_value for row in filters if row.enabled}
    assert "property.total_dps" in enabled
    assert "property.physical_dps" in enabled
    assert "property.elemental_dps" not in enabled
    assert round(elemental_dps(item), 2) == 69.6


def test_attack_weapon_property_order_and_defaults_match_awakened():
    item = parse_item_text(ITEM.replace(
        "Physical Damage: 108-181 (augmented)",
        "Physical Damage: 108-181 (augmented)\nElemental Damage: 10-20, 20-30",
    ).replace(
        "Attacks per Second: 1.74 (augmented)",
        "Attacks per Second: 1.74 (augmented)\nCritical Strike Chance: 6.00%",
    ))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = resolve_trade_stat_filters(item)
    property_rows = [row for row in rows if row.stat_id in {
        "property.total_dps", "property.physical_dps", "property.elemental_dps",
        "property.aps", "property.crit",
    }]
    assert [row.stat_id for row in property_rows] == [
        "property.total_dps", "property.physical_dps", "property.aps", "property.crit",
    ]
    assert [row.enabled for row in property_rows] == [True, True, False, False]


def test_spell_weapon_order_and_gem_level_default_match_recommendation():
    item = parse_item_text("""Item Class: Wands
Rarity: Rare
Test Wand
Imbued Wand
--------
Critical Strike Chance: 7.00%
Attacks per Second: 1.50
--------
Item Level: 86
--------
+1 to Level of all Spell Skill Gems
80% increased Spell Damage
12% increased Cast Speed
20% increased Spell Critical Strike Chance
+60 to maximum Mana
""")
    entries = ({
        "id": "explicit.gem_level", "text": "+# to Level of all Spell Skill Gems",
        "type": "explicit",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        rows = resolve_trade_stat_filters(item)
    ids = [row.stat_id for row in rows]
    major_ids = {
        "property.total_dps", "property.physical_dps", "property.elemental_dps",
    }
    assert [row.stat_id for row in rows[:3] if row.stat_id in major_ids] == [
        row.stat_id for row in rows if row.stat_id in major_ids
    ]
    expected = ["explicit.gem_level"]
    assert [stat_id for stat_id in ids if stat_id in expected] == expected
    assert next(row for row in rows if row.stat_id == "explicit.gem_level").enabled
    assert not any(
        row.enabled for row in rows
        if row.stat_id in set(expected) - {"explicit.gem_level"}
    )


def test_armour_finished_filters_show_final_defence_then_pseudos_then_special_mods():
    item = parse_item_text("""Item Class: Body Armours
Rarity: Rare
Test Armour
Saintly Chainmail
--------
Armour: 800
Energy Shield: 200
--------
Item Level: 86
--------
+70 to maximum Life
+30% to Fire Resistance
Enemies you Kill Explode, dealing 3% of their Life as Physical Damage
""")
    entries = ({
        "id": "explicit.explode", "text": "Enemies you Kill Explode, dealing #% of their Life as Physical Damage",
        "type": "explicit",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        rows = resolve_trade_stat_filters(item)
    ids = [row.stat_id for row in rows]
    assert ids.index("property.armour") < ids.index("pseudo.pseudo_total_life")
    assert ids.index("property.energy_shield") < ids.index("pseudo.pseudo_total_life")
    assert ids.index("pseudo.pseudo_total_life") < ids.index("explicit.explode")
    assert ids.index("pseudo.pseudo_total_elemental_resistance") < ids.index("explicit.explode")


def test_finished_gear_orders_affix_families_by_original_modifier_position():
    item = ParsedItem(
        item_class="Helmets", rarity="Rare", name="Test Helmet",
        base_type="Conqueror Helmet", category="armour",
        properties={"Armour": "956"},
        modifiers=(
            ItemModifier(
                "10% increased Area of Effect", (10,), kind="implicit",
                stat_id="implicit.area", ref="#% increased Area of Effect",
            ),
            ItemModifier(
                "Crafted Prefix", (8,), kind="crafted", affix="prefix",
                stat_id="crafted.prefix", ref="Crafted Prefix",
            ),
            ItemModifier(
                "+2 to Level of Socketed Area of Effect Gems", (2,),
                kind="prefix", affix="prefix", stat_id="explicit.gem",
                ref="+# to Level of Socketed Area of Effect Gems",
            ),
            ItemModifier(
                "+100 to maximum Life", (100,), kind="prefix", affix="prefix",
                stat_id="explicit.life", ref="+# to maximum Life",
            ),
            ItemModifier(
                "+570 to Accuracy Rating", (570,), kind="fractured", affix="suffix",
                stat_id="fractured.accuracy", ref="+# to Accuracy Rating",
            ),
            ItemModifier(
                "Crafted Suffix", (9,), kind="crafted", affix="suffix",
                stat_id="crafted.suffix", ref="Crafted Suffix",
            ),
            ItemModifier(
                "+34% to Chaos Resistance", (34,), kind="suffix", affix="suffix",
                stat_id="explicit.chaos", ref="+#% to Chaos Resistance",
            ),
            ItemModifier(
                "Regenerate 104.7 Life per second", (104.7,),
                kind="suffix", affix="suffix", stat_id="explicit.regen",
                ref="Regenerate # Life per second",
            ),
        ),
    )
    entries = (
        {"id": "implicit.area", "text": "#% increased Area of Effect", "type": "implicit"},
        {"id": "crafted.prefix", "text": "Crafted Prefix", "type": "crafted"},
        {"id": "explicit.gem", "text": "+# to Level of Socketed Area of Effect Gems", "type": "explicit"},
        {"id": "fractured.accuracy", "text": "+# to Accuracy Rating", "type": "fractured"},
        {"id": "crafted.suffix", "text": "Crafted Suffix", "type": "crafted"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        rows = resolve_trade_stat_filters(item)
    relevant = {
        "property.armour", "crafted.prefix", "explicit.gem",
        "fractured.accuracy", "crafted.suffix", "implicit.area",
    }
    assert [row.stat_id for row in rows if row.stat_id in relevant] == [
        "property.armour",
        "crafted.prefix",
        "explicit.gem",
        "fractured.accuracy",
        "crafted.suffix",
        "implicit.area",
    ]


def test_pseudo_with_suffix_and_implicit_sources_uses_suffix_group():
    item = _pseudo_test_item((
        ItemModifier(
            "+30% to Fire Resistance", (30,), kind="suffix", affix="suffix",
            stat_id="explicit.fire", ref="+#% to Fire Resistance",
        ),
        ItemModifier(
            "+10% to all Elemental Resistances", (10,), kind="implicit",
            stat_id="implicit.all_res", ref="+#% to all Elemental Resistances",
        ),
        ItemModifier(
            "Other implicit", (1,), kind="implicit",
            stat_id="implicit.other", ref="Other implicit",
        ),
    ))
    entries = ({"id": "implicit.other", "text": "Other implicit", "type": "implicit"},)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        rows = resolve_trade_stat_filters(item)
    ids = [row.stat_id for row in rows]
    elemental = next(
        row for row in rows
        if row.stat_id == "pseudo.pseudo_total_elemental_resistance"
    )
    assert elemental.source_affixes == ("suffix", None)
    assert ids.index(elemental.stat_id) < ids.index("implicit.other")


def test_weapon_base_preset_shows_performance_properties_but_keeps_them_off():
    item = parse_item_text(ITEM.replace("Item Level: 67", "Item Level: 85"))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = resolve_trade_stat_filters(item, PRESET_BASE)
    properties = [row for row in rows if row.stat_id in {
        "property.total_dps", "property.physical_dps", "property.elemental_dps",
        "property.aps", "property.crit",
    }]
    assert [row.stat_id for row in properties] == ["property.physical_dps", "property.aps"]
    assert not any(row.enabled for row in properties)


def test_non_pdps_priority_weapon_shows_pdps_but_keeps_it_disabled():
    item = parse_item_text(ITEM.replace("Two Hand Swords", "Wands"))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item)
    pdps = next(row for row in filters if row.stat_id == "property.physical_dps")
    assert pdps.enabled is False


def test_physical_wand_keeps_pdps_after_local_physical_mods_are_aggregated():
    item = parse_item_text("""アイテムクラス: ワンド
レアリティ: レア
狂喜の歌
前兆のワンド
--------
ワンド
物理ダメージ: 124-230 (augmented)
クリティカル率: 8.70%
秒間アタック回数: 1.75 (augmented)
--------
アイテムレベル: 76
--------
明示物理モッドの強さが8%増加する (enchant)
--------
スペルダメージが31(27-31)%増加する
--------
17(13-18)から31(27-31)の物理ダメージを追加する
物理ダメージが29(25-34)%増加する
命中力 +66(47-72)
物理ダメージが152(135-154)%増加する
アタックスピードが17(17-19)%増加する
    """)
    entries = (
        {"id": "explicit.stat_1940865751", "text": "#から#の物理ダメージを追加する", "type": "explicit"},
        {"id": "explicit.stat_1509134228", "text": "物理ダメージが#%増加する", "type": "explicit"},
        {"id": "explicit.accuracy", "text": "命中力 +#", "type": "explicit"},
        {"id": "explicit.stat_210067635", "text": "アタックスピードが#%増加する", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)

    pdps = next(row for row in filters if row.stat_id == "property.physical_dps")
    assert pdps.read_value == pytest.approx(371.7)
    assert pdps.enabled is False
    assert not any(
        row.stat_id in {"explicit.stat_1940865751", "explicit.stat_1509134228"}
        for row in filters
    )
    assert any(row.stat_id == "explicit.accuracy" for row in filters)


def test_single_and_hybrid_armour_enable_every_present_defence():
    single = parse_item_text(ITEM.replace("Two Hand Swords", "Body Armours").replace(
        "Physical Damage: 108-181 (augmented)\nAttacks per Second: 1.74 (augmented)",
        "Armour: 1000",
    ))
    hybrid = parse_item_text(single.raw_text.replace("Armour: 1000", "Armour: 1000\nEvasion Rating: 500"))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        assert [(row.stat_id, row.min_value) for row in resolve_trade_stat_filters(single) if row.enabled] == [
            ("property.armour", 1080.0),
        ]
        assert [(row.stat_id, row.min_value) for row in resolve_trade_stat_filters(hybrid) if row.enabled] == [
            ("property.armour", 1080.0),
            ("property.evasion", 540.0),
        ]


def test_shield_finished_and_base_presets_use_armour_specific_order_and_defaults():
    item = parse_item_text("""アイテムクラス: 盾
レアリティ: レア
Test Guard
Cardinal Round Shield
--------
ブロック率: 25%
アーマー: 400
回避力: 300
エナジーシールド: 100
--------
アイテムレベル: 86
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        finished = resolve_trade_stat_filters(item)
        base = resolve_trade_stat_filters(item, PRESET_BASE)

    property_ids = {
        "property.block", "property.armour", "property.evasion",
        "property.energy_shield", "property.ward",
    }
    assert [row.stat_id for row in finished if row.stat_id in property_ids] == [
        "property.armour", "property.evasion", "property.energy_shield",
        "property.block",
    ]
    assert not next(
        row for row in finished if row.stat_id == "property.block"
    ).enabled
    assert all(
        row.enabled for row in finished
        if row.stat_id in property_ids and row.stat_id != "property.block"
    )
    assert not any(row.stat_id == "property.base_percentile" for row in finished)

    base_properties = [row for row in base if row.stat_id in property_ids]
    assert [row.stat_id for row in base_properties] == [
        "property.block", "property.armour", "property.evasion",
        "property.energy_shield",
    ]
    assert not any(row.enabled for row in base_properties)


def test_normal_armour_dedicated_base_search_uses_awakened_percentile_threshold():
    item = parse_item_text("""アイテムクラス: 盾
レアリティ: ノーマル
Cardinal Round Shield
--------
ブロック率: 25%
アーマー: 220
回避力: 220
--------
アイテムレベル: 86
""")
    filters = resolve_trade_stat_filters(item, trade_base_type="Cardinal Round Shield")
    by_id = {row.stat_id: row for row in filters}
    assert by_id["property.base_percentile"].enabled is False
    assert not by_id["property.block"].enabled
    assert not by_id["property.armour"].enabled
    assert not by_id["property.evasion"].enabled


def test_base_percentile_below_50_starts_off_in_base_preset():
    item = parse_item_text("""アイテムクラス: 盾
レアリティ: レア
Test Guard
Cardinal Round Shield
--------
ブロック率: 25%
アーマー: 220
回避力: 220
--------
アイテムレベル: 86
""")
    with patch("src.poetore.trade._base_defence_percentile", return_value=49.0):
        filters = resolve_trade_stat_filters(
            item, PRESET_BASE, trade_base_type="Cardinal Round Shield",
        )
    percentile = next(
        row for row in filters if row.stat_id == "property.base_percentile"
    )
    assert percentile.enabled is False


def test_quality_above_20_is_not_normalized_down():
    item = parse_item_text(ITEM.replace(
        "Two Hand Sword\nPhysical Damage", "Two Hand Sword\nQuality: +30% (augmented)\nPhysical Damage",
    ))
    assert physical_dps_at_20_quality(item) == physical_dps(item)


def test_quality_below_20_is_normalized_to_20():
    item = parse_item_text(ITEM.replace(
        "Two Hand Sword\nPhysical Damage", "Two Hand Sword\nQuality: +10% (augmented)\nPhysical Damage",
    ))
    expected = physical_dps(item) * 1.2 / 1.1
    assert round(physical_dps_at_20_quality(item), 4) == round(expected, 4)


def test_local_weapon_mods_are_replaced_by_property_filters():
    item = parse_item_text(ITEM.replace(
        "Attacks per Second: 1.74 (augmented)",
        "Attacks per Second: 1.74 (augmented)\nCritical Strike Chance: 5.50% (augmented)",
    ).replace(
        "74% increased Physical Damage",
        "74% increased Physical Damage\n16% increased Attack Speed\n25% increased Critical Strike Chance",
    ))
    entries = (
        {"id": "explicit.stat_1509134228", "text": "#% increased Physical Damage", "type": "explicit"},
        {"id": "explicit.stat_210067635", "text": "#% increased Attack Speed", "type": "explicit"},
        {"id": "explicit.stat_2375316951", "text": "#% increased Critical Strike Chance", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    ids = {row.stat_id for row in filters}
    assert "explicit.stat_1509134228" not in ids
    assert "explicit.stat_210067635" not in ids
    assert "explicit.stat_2375316951" not in ids
    assert {"property.physical_dps", "property.aps", "property.crit"} <= ids
    assert not next(row for row in filters if row.stat_id == "property.aps").enabled
    assert not next(row for row in filters if row.stat_id == "property.crit").enabled


def test_local_armour_mod_is_replaced_by_normalized_armour_property():
    item = parse_item_text(ITEM.replace("Two Hand Swords", "Body Armours").replace(
        "Physical Damage: 108-181 (augmented)\nAttacks per Second: 1.74 (augmented)",
        "Quality: +10% (augmented)\nArmour: 1000 (augmented)",
    ).replace("74% increased Physical Damage", "100% increased Armour"))
    entries = ({
        "id": "explicit.stat_1062208444", "text": "#% increased Armour", "type": "explicit",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    assert not any(row.stat_id == "explicit.stat_1062208444" for row in filters)
    armour = next(row for row in filters if row.stat_id == "property.armour")
    assert armour.min_value == 981.0


def test_armour_quality_20_recalculation_matches_awakened_with_flat_and_increased_mods():
    item = parse_item_text("""Item Class: Body Armours
Rarity: Rare
Test Plate
Astral Plate
--------
Quality: +10% (augmented)
Armour: 1320 (augmented)
--------
Item Level: 86
--------
{ Prefix Modifier "Glorious" (Tier: 2) }
+100 to Armour
100% increased Armour
""")
    entries = (
        {"id": "explicit.flat_armour", "text": "+# to Armour", "type": "explicit"},
        {"id": "explicit.increased_armour", "text": "#% increased Armour", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        armour = next(
            row for row in resolve_trade_stat_filters(item)
            if row.stat_id == "property.armour"
        )

    # Awakened: base = 1320 / 1.10 / 2.00 - 100 = 500,
    # q20 = (500 + 100) * 2.00 * 1.20 = 1440, then relax by 10%.
    assert armour.min_value == 1296.0


def test_japanese_armour_energy_shield_hybrid_enables_both_properties():
    item = parse_item_text("""アイテムクラス: 鎧
レアリティ: レア
Kraken Pelt
Sacred Chainmail
--------
品質: +30% (augmented)
アーマー: 2940 (augmented)
エナジーシールド: 642 (augmented)
--------
アイテムレベル: 94
--------
{プレフィックスモッド「神々しい」}
アーマー +306(301-375)
最大エナジーシールド +80(73-80)
--------
スプリット
--------
クルセイダーアイテム
ウォーロードアイテム
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        enabled = {row.stat_id: row.min_value for row in resolve_trade_stat_filters(item) if row.enabled}
    assert enabled == {
        "property.armour": 2646.0,
        "property.energy_shield": 577.0,
        "property.quality": 30.0,
    }
    assert item.flags == ("split", "influence:crusader", "influence:warlord")


def test_armour_property_inherits_awakened_t1_t2_tags_from_local_mods():
    item = parse_item_text("""アイテムクラス: 鎧
レアリティ: レア
Test Mantle
Vaal Regalia
--------
エナジーシールド: 642 (augmented)
--------
アイテムレベル: 86
--------
{ プレフィックスモッド「輝く」 (ティア: 2) }
最大エナジーシールド +80(73-80)
{ プレフィックスモッド「聖なる」 (ティア: 1) }
エナジーシールドが120(111-120)%増加する
{ サフィックスモッド「知性の」 (ティア: 3) }
知性 +50(48-51)
""")
    filters = resolve_trade_stat_filters(item)
    energy_shield = next(row for row in filters if row.stat_id == "property.energy_shield")
    assert energy_shield.tier is None
    assert energy_shield.tier_tags == (1, 2)
    assert not any(
        row.stat_id in {"explicit.stat_3489782002", "explicit.stat_4015621042"}
        for row in filters
    )


def test_armour_base_percentile_block_and_memory_strands_build_official_filters(tmp_path, monkeypatch):
    metadata_path = tmp_path / "metadata.json"
    metadata_path.write_text(json.dumps({
        "base_armour": {"sacred chainmail": {"ar": [723, 831]}}, "mods": [],
    }), encoding="utf-8")
    monkeypatch.setenv("POETORE_METADATA_PATH", str(metadata_path))
    item = parse_item_text("""Item Class: Body Armours
Rarity: Rare
Test Plate
Sacred Chainmail
--------
Armour: 777
Chance to Block: 25%
Memory Strands: 70
--------
Item Level: 85
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(
            item, PRESET_BASE, trade_base_type="Sacred Chainmail",
        )
    by_id = {row.stat_id: row for row in filters}
    assert by_id["property.base_percentile"].read_value == 50.0
    assert by_id["property.base_percentile"].min_value == 45.0
    assert by_id["property.base_percentile"].enabled is True
    assert by_id["property.block"].enabled is False
    assert by_id["property.memory_strands"].min_value == 63.0
    assert by_id["property.memory_strands"].enabled is True
    query = build_search_query(item, "Sacred Chainmail", filters)["query"]["filters"]
    assert query["armour_filters"]["filters"]["base_defence_percentile"] == {"min": 45.0}
    assert query["misc_filters"]["filters"]["memory_level"] == {"min": 63.0}
    block_query = build_search_query(item, "Sacred Chainmail", (
        TradeStatFilter("property.block", "ブロック率", 22.5, "property", True),
    ))["query"]["filters"]
    assert block_query["armour_filters"]["filters"]["block"] == {"min": 22.5}


def test_base_percentile_removes_quality_and_local_increase_multiplicatively(tmp_path, monkeypatch):
    metadata_path = tmp_path / "metadata.json"
    metadata_path.write_text(json.dumps({
        "base_armour": {"test armour": {"ar": [100, 200]}}, "mods": [],
    }), encoding="utf-8")
    monkeypatch.setenv("POETORE_METADATA_PATH", str(metadata_path))
    item = ParsedItem(
        item_class="Body Armours", rarity="Rare", name="Test", base_type="Test Armour",
        category="armour", properties={"Armour": "270", "Quality": "+20%"},
        modifiers=(ItemModifier(
            "50% increased Armour", values=(50.0,), ref="#% increased Armour",
        ),),
    )
    # 270 / 1.20 / 1.50 = 150。100～200の中央なので50 percentile。
    assert _base_defence_percentile(item, "Test Armour") == 50.0


def test_unique_armour_uses_base_percentile_instead_of_redundant_fixed_defence(tmp_path, monkeypatch):
    metadata_path = tmp_path / "metadata.json"
    metadata_path.write_text(json.dumps({
        "base_armour": {"test armour": {"ar": [100, 200]}}, "mods": [],
    }), encoding="utf-8")
    monkeypatch.setenv("POETORE_METADATA_PATH", str(metadata_path))
    item = ParsedItem(
        item_class="Body Armours", rarity="Unique", name="Test Unique",
        base_type="Test Armour", category="armour", properties={"Armour": "150"},
    )

    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = {row.stat_id: row for row in resolve_trade_stat_filters(
            item, trade_base_type="Test Armour", trade_name="Test Unique",
        )}

    assert "property.armour" not in rows
    assert rows["property.base_percentile"].read_value == 50.0
    assert rows["property.base_percentile"].enabled is True
    query = build_search_query(
        item, "Test Armour", tuple(rows.values()), trade_name="Test Unique",
    )["query"]
    assert query["filters"]["armour_filters"]["filters"]["base_defence_percentile"] == {
        "min": 45.0,
    }


def test_unique_variable_armour_uses_q20_base_bounds_and_hides_redundant_percentile(
    tmp_path, monkeypatch,
):
    metadata_path = tmp_path / "metadata.json"
    metadata_path.write_text(json.dumps({
        "base_armour": {"test armour": {"ar": [100, 200]}}, "mods": [],
    }), encoding="utf-8")
    monkeypatch.setenv("POETORE_METADATA_PATH", str(metadata_path))
    item = ParsedItem(
        item_class="Body Armours", rarity="Unique", name="Test Unique",
        base_type="Test Armour", category="armour", properties={"Armour": "225"},
        modifiers=(ItemModifier(
            "50% increased Armour", (50.0,), ref="#% increased Armour",
            roll_min=40.0, roll_max=60.0,
        ),),
    )

    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = {row.stat_id: row for row in resolve_trade_stat_filters(
            item, trade_base_type="Test Armour", trade_name="Test Unique",
        )}

    armour = rows["property.armour"]
    assert armour.read_value == 270.0
    assert armour.min_value == 243.0
    assert (armour.roll_min, armour.roll_max) == (168.0, 384.0)
    assert armour.enabled is True
    assert "property.base_percentile" not in rows
    query = build_search_query(
        item, "Test Armour", tuple(rows.values()), trade_name="Test Unique",
    )["query"]
    assert query["filters"]["armour_filters"]["filters"]["ar"] == {"min": 243.0}


def test_svalinn_keeps_armour_base_percentile_beside_variable_japanese_ward():
    item = parse_item_text("""アイテムクラス: 盾
レアリティ: ユニーク
スヴァリン
補強されたタワーシールド
--------
品質: +20% (augmented)
ブロック率: 23%
アーマー: 518 (augmented)
ワード: 144 (augmented)
--------
アイテムレベル: 85
--------
{ 暗黙モッド — ライフ }
最大ライフ +18(10-20)
--------
{ ユニークモッド }
スペルブロック率が15(10-15)%
{ ユニークモッド — 防御 }
ワード +120(100-150)
{ ユニークモッド }
アタックブロック率の最大値 -10%
{ ユニークモッド }
スペルブロック率の最大値 -10%
{ ユニークモッド }
ブロック確率が幸運になる
{ ユニークモッド — キャスター, ジェム }
ブロック時にソケットされた元素スペルをトリガーする。クールダウンは0.25秒 — スケールできない値
""")
    ward_stat = next(modifier for modifier in item.modifiers if modifier.ref == "+# to Ward")
    entries = ({
        "id": ward_stat.stat_id,
        "text": "+# to Ward",
        "type": "explicit",
    },)

    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        rows = {row.stat_id: row for row in resolve_trade_stat_filters(
            item, trade_base_type="Girded Tower Shield", trade_name="Svalinn",
        )}

    ward = rows["property.ward"]
    assert ward.text == "ワード（品質20%換算）"
    assert ward.read_value == 144.0
    assert ward.min_value == 129.0
    assert (ward.roll_min, ward.roll_max) == (120.0, 180.0)
    assert ward.enabled is True
    percentile = rows["property.base_percentile"]
    assert percentile.read_value == 87.0
    assert percentile.min_value == 78.0
    assert percentile.enabled is True
    assert ward_stat.stat_id not in rows

    query = build_search_query(
        item, "Girded Tower Shield", tuple(rows.values()), trade_name="Svalinn",
    )["query"]["filters"]["armour_filters"]["filters"]
    assert query["ward"] == {"min": 129.0}
    assert query["base_defence_percentile"] == {"min": 78.0}
    assert "ar" not in query


def test_aegis_aurora_uses_variable_final_defences_without_base_percentile():
    item = parse_item_text("""アイテムクラス: 盾
レアリティ: ユニーク
イージス・オーロラ
チャンピオンカイトシールド
--------
ブロック率: 32% (augmented)
アーマー: 1027 (augmented)
エナジーシールド: 206 (augmented)
--------
アイテムレベル: 85
--------
{ ユニークモッド — 防御, アーマー, エナジーシールド }
アーマーおよびエナジーシールドが321(300-400)%増加する
{ ユニークモッド — 元素, 冷気, 耐性 }
冷気耐性の最大値 +5%
{ ユニークモッド — 元素, 耐性 }
全ての元素耐性 +10%
{ ユニークモッド — ダメージ, 元素, アタック }
アタックスキルの元素ダメージが12(10-20)%増加する
{ ユニークモッド }
ブロック率 +6%
{ ユニークモッド — 防御, エナジーシールド }
ブロック時にアーマーの2%と同量のエナジーシールドを回復する
""")

    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = {row.stat_id: row for row in resolve_trade_stat_filters(
            item, trade_base_type="Champion Kite Shield", trade_name="Aegis Aurora",
        )}

    armour = rows["property.armour"]
    energy_shield = rows["property.energy_shield"]
    assert armour.text == "アーマー（品質20%換算）"
    assert energy_shield.text == "エナジーシールド（品質20%換算）"
    assert armour.read_value == pytest.approx(1232.4)
    assert armour.min_value == 1109.0
    assert (armour.roll_min, armour.roll_max) == (1032.0, 1482.0)
    assert energy_shield.read_value == pytest.approx(247.2)
    assert energy_shield.min_value == 222.0
    assert (energy_shield.roll_min, energy_shield.roll_max) == (211.2, 300.0)
    assert armour.enabled is energy_shield.enabled is True
    assert "property.base_percentile" not in rows


def test_quality_disabled_enchant_uses_zero_quality_for_defence_and_percentile(
    tmp_path, monkeypatch,
):
    metadata_path = tmp_path / "metadata.json"
    metadata_path.write_text(json.dumps({
        "base_armour": {"test armour": {"ar": [100, 200]}}, "mods": [],
    }), encoding="utf-8")
    monkeypatch.setenv("POETORE_METADATA_PATH", str(metadata_path))
    item = ParsedItem(
        item_class="Body Armours", rarity="Rare", name="Test",
        base_type="Test Armour", category="armour",
        properties={"Armour": "150", "Quality": "+20%"},
        modifiers=(ItemModifier(
            "Quality does not increase Defences", kind="enchant",
            ref="Quality does not increase Defences",
            stat_id="enchant.stat_2677401098",
        ),),
    )

    assert _base_defence_percentile(item, "Test Armour") == 50.0
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        armour = next(
            row for row in resolve_trade_stat_filters(item)
            if row.stat_id == "property.armour"
        )
    assert armour.read_value == 150.0
    assert armour.min_value == 135.0


def test_quality_disabled_enchant_does_not_inflate_physical_dps():
    item = ParsedItem(
        item_class="Two Hand Swords", rarity="Rare", name="Test",
        base_type="Test Sword", category="weapon",
        properties={
            "Physical Damage": "100-200", "Attacks per Second": "1.00",
            "Quality": "+10%",
        },
        modifiers=(ItemModifier(
            "Quality does not increase Physical Damage", kind="enchant",
            ref="Quality does not increase Physical Damage",
        ),),
    )
    assert physical_dps_at_20_quality(item) == 150.0


def test_cluster_jewel_item_level_is_normalized_to_awakened_bracket():
    item = parse_item_text("""Item Class: Cluster Jewels
Rarity: Rare
Test Cluster
Large Cluster Jewel
--------
Item Level: 72
""")
    assert item.category == "cluster_jewel"
    assert available_trade_presets(item) == (PRESET_FINISHED, PRESET_BASE)
    filters = resolve_trade_stat_filters(item, PRESET_BASE)
    level = next(row for row in filters if row.stat_id == "property.item_level")
    assert (level.min_value, level.max_value) == (68.0, 74.0)
    query = build_search_query(item, "Large Cluster Jewel", filters, preset=PRESET_BASE)["query"]
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 68.0, "max": 74.0}


def test_cluster_base_option_enchant_does_not_treat_fixed_text_number_as_minimum():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: レア
蛍光する石
クラスタージュエル (中)
--------
アイテムレベル: 83
--------
パッシブスキルを4個追加する (enchant)
ジュエルソケット1個がパッシブスキルに追加される (enchant)
追加される通常パッシブスキルは付与: 範囲ダメージが10%増加する (enchant)
""")
    entries = ({
        "id": "enchant.stat_3948993189|31",
        "text": "追加される通常パッシブスキルは付与: 範囲ダメージが10%増加する",
        "type": "enchant",
    },)

    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(
            item, PRESET_BASE, "Medium Cluster Jewel",
        )

    area_damage = next(
        row for row in filters
        if row.stat_id == "enchant.stat_3948993189|31"
    )
    assert area_damage.enabled
    assert area_damage.min_value is None
    assert area_damage.max_value is None


@pytest.mark.parametrize("percent", [0, 10, 20, 50])
def test_cluster_base_passive_count_uses_cluster_rule_without_numeric_tolerance(percent):
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: レア
蛍光する石
クラスタージュエル (中)
--------
アイテムレベル: 83
--------
パッシブスキルを4個追加する (enchant)
ジュエルソケット1個がパッシブスキルに追加される (enchant)
追加される通常パッシブスキルは付与: 範囲ダメージが10%増加する (enchant)
""")

    filters = resolve_trade_stat_filters(
        item, PRESET_BASE, "Medium Cluster Jewel",
    )
    ranged = apply_search_range(filters, percent, item)
    passive = next(
        row for row in ranged
        if row.stat_id == "enchant.stat_3086156145"
    )

    assert passive.ref == "Adds # Passive Skills"
    assert (passive.min_value, passive.max_value, passive.enabled) == (
        None, 5.0, True,
    )
    query = build_search_query(
        item, "Medium Cluster Jewel", ranged, preset=PRESET_BASE,
    )["query"]
    sent = next(
        row for group in query["stats"] for row in group["filters"]
        if row["id"] == "enchant.stat_3086156145"
    )
    assert sent == {
        "id": "enchant.stat_3086156145",
        "value": {"max": 5.0},
    }


def test_rare_cluster_notables_are_visible_off_for_finished_and_absent_from_base():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: レア
燦爛たる創傷
クラスタージュエル (中)
--------
アイテムレベル: 83
--------
パッシブスキルを4個追加する (enchant)
--------
{ プレフィックスモッド「特殊な」 (ティア: 1) }
パッシブスキルを1個追加: 優位の主張
{ プレフィックスモッド「特殊な」 (ティア: 1) — ライフ }
パッシブスキルを1個追加: 高くそびえる脅威
""")

    finished = resolve_trade_stat_filters(item, PRESET_FINISHED, "Medium Cluster Jewel")
    notables = {
        row.ref: row for row in finished
        if row.ref in {
            "1 Added Passive Skill is Assert Dominance",
            "1 Added Passive Skill is Towering Threat",
        }
    }
    assert set(notables) == {
        "1 Added Passive Skill is Assert Dominance",
        "1 Added Passive Skill is Towering Threat",
    }
    assert all(not row.enabled for row in notables.values())

    base = resolve_trade_stat_filters(item, PRESET_BASE, "Medium Cluster Jewel")
    assert not any(row.ref in notables for row in base)


@pytest.mark.parametrize(("base_type", "trade_base_type", "passive_count"), [
    ("クラスタージュエル (小)", "Small Cluster Jewel", 2),
    ("クラスタージュエル (大)", "Large Cluster Jewel", 8),
])
def test_optimal_cluster_passive_count_does_not_include_next_integer(
    base_type, trade_base_type, passive_count,
):
    item = parse_item_text(f"""アイテムクラス: ジュエル
レアリティ: ノーマル
{base_type}
--------
アイテムレベル: 84
--------
パッシブスキルを{passive_count}個追加する (enchant)
""")
    filters = resolve_trade_stat_filters(item)
    passive = next(row for row in filters if row.ref == "Adds # Passive Skills")
    assert (passive.min_value, passive.max_value, passive.enabled) == (
        None, float(passive_count), True,
    )

    query = build_search_query(item, trade_base_type, filters)["query"]
    sent = query["stats"][0]["filters"][0]
    assert sent == {
        "id": "enchant.stat_3086156145",
        "value": {"max": float(passive_count)},
    }

    ranged = apply_search_range(filters, 2, item)
    passive = next(row for row in ranged if row.ref == "Adds # Passive Skills")
    assert (passive.min_value, passive.max_value) == (
        None, float(passive_count),
    )
    ranged_query = build_search_query(item, trade_base_type, ranged)["query"]
    assert ranged_query["stats"][0]["filters"][0] == {
        "id": "enchant.stat_3086156145",
        "value": {"max": float(passive_count)},
    }


def test_nine_passive_large_cluster_searches_nine_or_more():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: ノーマル
クラスタージュエル (大)
--------
アイテムレベル: 84
--------
パッシブスキルを9個追加する (enchant)
""")
    filters = resolve_trade_stat_filters(item)
    passive = next(row for row in filters if row.ref == "Adds # Passive Skills")
    assert (passive.min_value, passive.max_value, passive.enabled) == (9.0, None, True)

    query = build_search_query(item, "Large Cluster Jewel", filters)["query"]
    assert query["stats"][0]["filters"][0] == {
        "id": "enchant.stat_3086156145",
        "value": {"min": 9.0},
    }

    ranged = apply_search_range(filters, 50, item)
    passive = next(row for row in ranged if row.ref == "Adds # Passive Skills")
    assert (passive.min_value, passive.max_value) == (9.0, None)


@pytest.mark.parametrize(("base_type", "english_base"), [
    ("クラスタージュエル (大)", "Large Cluster Jewel"),
    ("クラスタージュエル (中)", "Medium Cluster Jewel"),
    ("クラスタージュエル (小)", "Small Cluster Jewel"),
])
def test_japanese_cluster_jewel_class_keeps_exact_cluster_base(
    base_type, english_base,
):
    item = parse_item_text(f"""アイテムクラス: ジュエル
レアリティ: レア
試験品
{base_type}
--------
アイテムレベル: 84
""")
    assert item.category == "cluster_jewel"
    query = build_search_query(item, english_base)["query"]
    assert query["type"] == english_base
    assert query.get("filters", {}).get("type_filters", {}).get(
        "filters", {}
    ).get("category") is None


def test_magic_jewel_search_requires_magic_rarity_and_exact_corruption_state():
    item = parse_item_text("""Item Class: Jewels
Rarity: Magic
Healthy Crimson Jewel
Crimson Jewel
--------
Item Level: 84
""")
    assert item.category == "jewel"
    query = build_search_query(item, "Crimson Jewel")["query"]
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "magic"}
    assert query["filters"]["misc_filters"]["filters"]["corrupted"] == {"option": "false"}
    corrupted = parse_item_text(item.raw_text + "--------\nCorrupted\n")
    query = build_search_query(corrupted, "Crimson Jewel")["query"]
    assert query["filters"]["misc_filters"]["filters"]["corrupted"] == {"option": "true"}


def test_quality_sockets_and_item_states_are_added_to_finished_search():
    item = parse_item_text("""アイテムクラス: 鎧
レアリティ: レア
Kraken Pelt
Sacred Chainmail
--------
品質: +21% (augmented)
アーマー: 2940 (augmented)
ソケット: W-W-W-R-B-B
--------
アイテムレベル: 94
--------
コラプト状態
ミラー品
スプリット
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item)
    details = {row.stat_id: (row.min_value, row.enabled) for row in filters}
    assert details["property.quality"] == (21.0, True)
    assert "property.sockets" not in details
    assert details["property.links"] == (6.0, False)
    assert "property.white_sockets" not in details
    query = build_search_query(item, "Sacred Chainmail", filters)["query"]
    misc = query["filters"]["misc_filters"]["filters"]
    assert misc["quality"] == {"min": 21.0}
    assert "mirrored" not in misc
    assert "corrupted" not in misc
    assert "split" not in misc
    assert "socket_filters" not in query["filters"]
    assert query["stats"][0]["filters"] == []

    non_mirrored = build_search_query(
        item, "Sacred Chainmail", filters, include_mirrored=False,
    )["query"]
    assert non_mirrored["filters"]["misc_filters"]["filters"]["mirrored"] == {
        "option": "false"
    }


def test_mirrored_penumbra_ring_resolves_negative_direction_stats_like_awakened():
    item = parse_item_text(MIRRORED_PENUMBRA_RING)
    assert item.flags == ("mirrored",)
    filters = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in filters}

    left_curse = by_id["implicit.stat_496053892"]
    assert (left_curse.min_value, left_curse.inverted) == (27.0, True)
    mana_on_kill = by_id["explicit.stat_1368271171"]
    assert (mana_on_kill.min_value, mana_on_kill.inverted) == (48.0, True)
    assert unresolved_modifier_warnings(item, filters) == ()

    selected = [
        replace(left_curse, enabled=True),
        replace(mana_on_kill, enabled=True),
    ]
    query = build_search_query(item, "Penumbra Ring", selected)["query"]
    assert query["stats"][0]["filters"] == [
        {"id": "implicit.stat_496053892", "value": {"max": -27.0}},
        {"id": "explicit.stat_1368271171", "value": {"max": -48.0}},
    ]
    # Awakenedと同じく、Mirrored品の初期状態は「Mirroredを許可」であり
    # mirrored=trueの完全一致条件は送らない。
    assert "mirrored" not in query["filters"]["misc_filters"]["filters"]
    non_mirrored = build_search_query(
        item, "Penumbra Ring", selected, include_mirrored=False,
    )["query"]
    assert non_mirrored["filters"]["misc_filters"]["filters"]["mirrored"] == {
        "option": "false"
    }


def test_finished_search_state_filters_can_exclude_or_include_items():
    item = parse_item_text(ITEM)
    excluded = build_search_query(
        item, include_corrupted=False, include_split=False,
    )["query"]["filters"]["misc_filters"]["filters"]
    assert excluded["corrupted"] == {"option": "false"}
    assert excluded["split"] == {"option": "false"}

    included = build_search_query(
        item, include_corrupted=True, include_split=True,
    )["query"]["filters"]["misc_filters"]["filters"]
    assert "corrupted" not in included
    assert "split" not in included

    corrupted_only = build_search_query(
        item, include_corrupted="only", include_split=True,
    )["query"]["filters"]["misc_filters"]["filters"]
    assert corrupted_only["corrupted"] == {"option": "true"}


def test_common_item_level_override_replaces_category_specific_range():
    item = parse_item_text(ITEM)
    bracket = TradeStatFilter(
        "property.item_level", "アイテムレベル帯", 84.0, "base", True,
        max_value=100.0,
    )
    query = build_search_query(item, stat_filters=(bracket,), item_level_min=82)["query"]
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 82}


def test_common_item_level_range_override_replaces_category_specific_range():
    item = parse_item_text(ITEM)
    bracket = TradeStatFilter(
        "property.item_level", "アイテムレベル帯", 84.0, "base", True,
        max_value=100.0,
    )
    query = build_search_query(
        item, stat_filters=(bracket,), item_level_min=68, item_level_max=74,
    )["query"]
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {
        "min": 68, "max": 74,
    }


@pytest.mark.parametrize("value", [0, 101])
def test_common_item_level_override_rejects_out_of_range_values(value):
    item = parse_item_text(ITEM)
    with pytest.raises(ValueError, match="1～100"):
        build_search_query(item, item_level_min=value)


def test_common_item_level_override_rejects_reversed_range():
    item = parse_item_text(ITEM)
    with pytest.raises(ValueError, match="最小値は最大値以下"):
        build_search_query(item, item_level_min=84, item_level_max=83)


def test_search_rejects_unknown_corruption_mode():
    item = parse_item_text(ITEM)
    with pytest.raises(ValueError, match="未対応のコラプト条件"):
        build_search_query(item, include_corrupted="invalid")


@pytest.mark.parametrize("category", [
    "map", "flask", "tincture", "heist_equipment", "sanctum_relic", "charm", "idol",
])
def test_special_category_explicit_corruption_filter_reaches_trade_query(category):
    item = ParsedItem(
        item_class="Test Items", rarity="Rare", name="Test Item",
        base_type="Test Item", category=category, raw_text=f"special:{category}",
    )
    corrupted = build_search_query(item, include_corrupted="only")["query"]
    uncorrupted = build_search_query(item, include_corrupted=False)["query"]
    both = build_search_query(item, include_corrupted=True)["query"]
    assert corrupted["filters"]["misc_filters"]["filters"]["corrupted"] == {
        "option": "true"
    }
    assert uncorrupted["filters"]["misc_filters"]["filters"]["corrupted"] == {
        "option": "false"
    }
    assert "corrupted" not in both.get("filters", {}).get(
        "misc_filters", {}
    ).get("filters", {})


def test_split_uncorrupted_item_defaults_to_uncorrupted_and_includes_split():
    item = parse_item_text(ITEM + "--------\nSplit\n")
    misc = build_search_query(item)["query"]["filters"]["misc_filters"]["filters"]
    assert misc["corrupted"] == {"option": "false"}
    assert "split" not in misc


def test_quality_20_and_non_six_link_count_is_visible_but_not_preselected():
    item = parse_item_text(ITEM.replace(
        "Physical Damage: 108-181 (augmented)",
        "Quality: +20% (augmented)\nSockets: R-G B\nPhysical Damage: 108-181 (augmented)",
    ))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item)
    details = {row.stat_id: row for row in filters}
    assert details["property.quality"].enabled is False
    assert "property.sockets" not in details
    assert details["property.links"].min_value == 2.0
    assert details["property.links"].enabled is False


def test_armour_single_life_mod_enables_awakened_style_life_pseudo():
    item = parse_item_text(ITEM.replace("Two Hand Swords", "Body Armours").replace(
        "Physical Damage: 108-181 (augmented)\nAttacks per Second: 1.74 (augmented)",
        "Armour: 1000",
    ).replace("74% increased Physical Damage", "+80 to maximum Life"))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        enabled = {row.stat_id: row.min_value for row in resolve_trade_stat_filters(item) if row.enabled}
    assert enabled["property.armour"] == 1080.0
    assert enabled["pseudo.pseudo_total_life"] == 72.0


def test_weapon_strength_without_life_mod_does_not_create_life_pseudo():
    item = parse_item_text("""アイテムクラス: 両手斧
レアリティ: レア
恐怖の分割
ヴァールアックス
--------
物理ダメージ: 765-1316 (augmented)
クリティカル率: 5.00%
秒間アタック回数: 1.38 (augmented)
--------
アイテムレベル: 89
--------
{ サフィックスモッド 「結社の」 (ティア: 1) — アタック, 能力値 }
筋力および器用さ +25(25-28)
    """)
    filters = {row.stat_id: row for row in resolve_trade_stat_filters(item)}
    assert "pseudo.pseudo_total_life" not in filters
    assert filters["property.physical_dps"].enabled is True


def test_accessory_enables_awakened_style_primary_pseudos():
    item = parse_item_text("""Item Class: Rings
Rarity: Rare
Test Ring
Ruby Ring
--------
Item Level: 85
--------
+70 to maximum Life
+30% to Fire Resistance
+20% to Cold and Lightning Resistances
+10% to Chaos Resistance
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item)
    details = {row.stat_id: row for row in filters}
    assert details["pseudo.pseudo_total_life"].enabled
    assert details["pseudo.pseudo_total_chaos_resistance"].enabled
    elemental = details["pseudo.pseudo_total_elemental_resistance"]
    assert elemental.min_value == 63.0
    assert elemental.enabled
    assert elemental.source_contributions == (30.0, 40.0)


def test_pseudo_source_contributions_include_attribute_conversion():
    item = parse_item_text("""Item Class: Amulets
Rarity: Rare
Test Amulet
Onyx Amulet
--------
Item Level: 85
--------
+70 to maximum Life
+60 to Strength
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = {row.stat_id: row for row in resolve_trade_stat_filters(item)}
    life = rows["pseudo.pseudo_total_life"]
    assert life.source_texts == ("+70 to maximum Life", "+60 to Strength")
    assert life.source_contributions == (70.0, 30.0)


def test_attributes_alone_do_not_create_life_or_mana_pseudos():
    item = parse_item_text("""Item Class: Amulets
Rarity: Rare
Test Amulet
Onyx Amulet
--------
Item Level: 85
--------
+60 to Strength
+60 to Intelligence
""")

    rows = {row.stat_id: row for row in resolve_trade_stat_filters(item)}
    assert "pseudo.pseudo_total_life" not in rows
    assert "pseudo.pseudo_total_mana" not in rows


def test_accessory_finished_filters_use_affix_groups_and_source_order():
    item = parse_item_text("""Item Class: Amulets
Rarity: Rare
Test Amulet
Onyx Amulet
--------
Item Level: 85
--------
+70 to maximum Life
+40 to maximum Energy Shield
+30% to Fire Resistance
+10% to Chaos Resistance
+20 to all Attributes
+60 to maximum Mana
12% increased Cast Speed
""")
    filters = resolve_trade_stat_filters(item)
    ids = [row.stat_id for row in filters]
    # Plain copy has no affix headers, but Life/Mana are explicitly assigned to
    # the Prefix group. Remaining pseudos stay in source order under Other.
    expected = ["pseudo.pseudo_total_mana"]
    assert [stat_id for stat_id in ids if stat_id in expected] == expected
    enabled = {row.stat_id for row in filters if row.enabled}
    assert not enabled & set(expected)


def test_quiver_category_search_uses_all_quivers():
    item = ParsedItem(
        item_class="Quivers", rarity="Rare", name="Test Quiver",
        base_type="Broadhead Arrow Quiver", category="accessory", item_level=86,
    )
    query = build_search_query(
        item, item.base_type, (), preset=PRESET_FINISHED, exact_base_type=False,
    )["query"]
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "accessory.quiver",
    }


def test_pseudo_mods_cover_attributes_resources_speed_damage_crit_and_recovery():
    item = parse_item_text("""アイテムクラス: アミュレット
レアリティ: レア
試作品
ゴールドアミュレット
--------
アイテムレベル: 85
--------
全ての能力値 +20
最大マナ +60
最大エナジーシールド +40
キャストスピードが12%増加する
スペルダメージが30%増加する
火ダメージが25%増加する
グローバルクリティカルダメージ倍率 +35%
移動スピードが10%増加する
毎秒15のライフを自動回復する
マナ自動回復レートが40%増加する
""")
    filters = {row.stat_id: row for row in resolve_trade_stat_filters(item)}
    expected = {"pseudo.pseudo_total_mana": 63.0}
    assert {stat_id: filters[stat_id].min_value for stat_id in expected} == expected
    assert "pseudo.pseudo_total_life" not in filters
    assert all(not filters[stat_id].enabled for stat_id in expected)


def _pseudo_test_item(modifiers, category="accessory"):
    return ParsedItem(
        item_class="Rings", rarity="Rare", name="Test", base_type="Ring",
        category=category, item_level=85, modifiers=tuple(modifiers),
    )


def test_single_direct_attribute_mod_does_not_add_redundant_pseudo_in_poe1():
    for ref, pseudo_id in (
        ("+# to Strength", "pseudo.pseudo_total_strength"),
        ("+# to Dexterity", "pseudo.pseudo_total_dexterity"),
        ("+# to Intelligence", "pseudo.pseudo_total_intelligence"),
    ):
        item = _pseudo_test_item((ItemModifier("", (33,), ref=ref),))
        assert pseudo_id not in {
            row.stat_id for row in resolve_trade_stat_filters(item)
        }


def test_compound_attribute_source_keeps_useful_pseudo_in_poe1():
    item = _pseudo_test_item((
        ItemModifier("", (33,), ref="+# to Strength"),
        ItemModifier("", (20,), ref="+# to all Attributes"),
    ))
    ids = {row.stat_id for row in resolve_trade_stat_filters(item)}
    assert "pseudo.pseudo_total_strength" in ids


def test_pseudo_replaces_more_general_damage_and_crit_groups():
    item = _pseudo_test_item((
        ItemModifier("", (20,), ref="#% increased Elemental Damage"),
        ItemModifier("", (30,), ref="#% increased Fire Damage"),
        ItemModifier("", (40,), ref="#% increased Burning Damage"),
        ItemModifier("", (10,), ref="#% increased Global Critical Strike Chance"),
        ItemModifier("", (25,), ref="#% increased Spell Critical Strike Chance"),
    ))
    rows = {row.stat_id: row for row in resolve_trade_stat_filters(item)}
    assert "pseudo.pseudo_increased_elemental_damage" not in rows
    assert "pseudo.pseudo_increased_fire_damage" not in rows
    assert rows["pseudo.pseudo_increased_burning_damage"].min_value == 81.0
    assert "pseudo.pseudo_global_critical_strike_chance" not in rows
    assert rows["pseudo.pseudo_critical_strike_chance_for_spells"].min_value == 31.0


def test_new_relational_pseudos_parse_from_japanese_detail_copy():
    item = parse_item_text("""アイテムクラス: アミュレット
レアリティ: レア
試作品
ゴールドアミュレット
--------
アイテムレベル: 85
--------
スペルのクリティカル率が25%増加する
アタックスキルの元素ダメージが30%増加する
燃焼ダメージが40%増加する
""")
    rows = {row.stat_id: row for row in resolve_trade_stat_filters(item)}
    assert not any(row.kind == "pseudo" for row in rows.values())


def test_pseudo_group_values_are_independent_of_modifier_input_order():
    modifiers = (
        ItemModifier("", (20,), ref="+#% to Fire Resistance"),
        ItemModifier("", (35,), ref="+#% to Cold Resistance"),
        ItemModifier("", (10,), ref="+#% to Lightning Resistance"),
        ItemModifier("", (12,), ref="+# to Strength"),
        ItemModifier("", (30,), ref="+# to Dexterity"),
        ItemModifier("", (5,), ref="+# to Intelligence"),
    )
    forward = resolve_trade_stat_filters(_pseudo_test_item(modifiers))
    backward = resolve_trade_stat_filters(_pseudo_test_item(reversed(modifiers)))
    signature = lambda rows: {
        row.stat_id: (row.min_value, row.enabled) for row in rows
    }
    assert signature(forward) == signature(backward)
    ids = {row.stat_id for row in forward}
    assert not ids & {
        "pseudo.pseudo_total_fire_resistance",
        "pseudo.pseudo_total_cold_resistance",
        "pseudo.pseudo_total_lightning_resistance",
    }
    assert "pseudo.pseudo_total_elemental_resistance" in ids
    assert "pseudo.pseudo_total_intelligence" not in ids


def test_equal_elemental_resistances_do_not_leave_an_arbitrary_individual_pseudo():
    item = _pseudo_test_item((
        ItemModifier("", (20,), ref="+#% to Fire Resistance"),
        ItemModifier("", (20,), ref="+#% to Cold Resistance"),
    ))
    ids = {row.stat_id for row in resolve_trade_stat_filters(item)}
    assert not ids & {
        "pseudo.pseudo_total_fire_resistance",
        "pseudo.pseudo_total_cold_resistance",
        "pseudo.pseudo_total_lightning_resistance",
    }
    assert "pseudo.pseudo_total_elemental_resistance" in ids


def test_crafted_chaos_only_is_hidden_but_mixed_sources_are_aggregated():
    crafted = ItemModifier("", (16,), kind="crafted", ref="+#% to Chaos Resistance")
    assert "pseudo.pseudo_total_chaos_resistance" not in {
        row.stat_id for row in resolve_trade_stat_filters(_pseudo_test_item((crafted,)))
    }
    natural = ItemModifier("", (20,), ref="+#% to Fire and Chaos Resistances")
    rows = {row.stat_id: row for row in resolve_trade_stat_filters(
        _pseudo_test_item((crafted, natural))
    )}
    assert rows["pseudo.pseudo_total_chaos_resistance"].min_value == 32.0
    assert rows["pseudo.pseudo_total_chaos_resistance"].enabled is True


def test_aggregated_resistances_keep_exact_read_values_from_item():
    item = parse_item_text("""アイテムクラス: 鎧
レアリティ: レア
復讐の殻
黄昏のレガリア
--------
アイテムレベル: 86
--------
{ サフィックスモッド 「雷の」 (ティア: 2) — 元素, 雷, 耐性 }
雷耐性 +45(42-45)%
{ サフィックスモッド 「排出の」 (ティア: 4) — 混沌, 耐性 }
混沌耐性 +19(16-20)%
{ マスタークラフト サフィックスモッド 「製作の」 — 元素, 冷気, 混沌, 耐性 }
冷気と混沌耐性 +13(13-15)%
""")
    rows = {row.stat_id: row for row in resolve_trade_stat_filters(item)}

    elemental = rows["pseudo.pseudo_total_elemental_resistance"]
    chaos = rows["pseudo.pseudo_total_chaos_resistance"]
    assert (elemental.min_value, elemental.read_value) == (52.0, 58.0)
    assert (chaos.min_value, chaos.read_value) == (28.0, 32.0)

    exact_rows = {row.stat_id: row for row in apply_search_range(tuple(rows.values()), 0, item)}
    assert exact_rows["pseudo.pseudo_total_elemental_resistance"].min_value == 58.0
    assert exact_rows["pseudo.pseudo_total_chaos_resistance"].min_value == 32.0


def test_unresolved_modifier_does_not_remove_unrelated_pseudos():
    item = _pseudo_test_item((
        ItemModifier("未解決Mod", (999,), ref=None, stat_id=None),
        ItemModifier("", (80,), ref="+# to maximum Life"),
        ItemModifier("", (30,), ref="+#% to Fire Resistance"),
    ))
    ids = {row.stat_id for row in resolve_trade_stat_filters(item)}
    assert "pseudo.pseudo_total_life" in ids
    assert "pseudo.pseudo_total_elemental_resistance" in ids


def test_enabled_stat_filter_is_added_with_editable_minimum():
    item = parse_item_text(ITEM)
    stat = TradeStatFilter("explicit.stat_1", "Physical", 74, "prefix", True)
    query = build_search_query(item, "Reaver Sword", (stat,))["query"]
    assert query["stats"][0]["filters"] == [
        {"id": "explicit.stat_1", "value": {"min": 74}},
    ]


def test_unique_search_uses_exact_english_name_and_hides_fixed_mods():
    item = parse_item_text("""Item Class: Amulets
Rarity: Unique
The Example
Gold Amulet
--------
Item Level: 70
--------
+40(30-50) to maximum Life
+10% to Fire Resistance
""")
    entries = (
        {"id": "explicit.life", "text": "+# to maximum Life", "type": "explicit"},
        {"id": "explicit.fire", "text": "+#% to Fire Resistance", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    assert filters[0] == TradeStatFilter(
        "explicit.life", "+40(30-50) to maximum Life", 38.0, "explicit", True,
        selection_reason="ユニークの可変Modが3個以下のため自動選択",
    )
    assert filters[1].stat_id == "explicit.fire"
    assert filters[1].hidden_reason == "ユニーク固定値のため初期非表示"
    query = build_search_query(item, "Gold Amulet", filters, trade_name="The Example")["query"]
    assert query["name"] == "The Example"
    assert query["type"] == "Gold Amulet"
    assert query["stats"][0]["filters"] == [
        {"id": "explicit.life", "value": {"min": 38.0}},
    ]


def test_unique_weapon_shows_aggregated_performance_properties():
    item = parse_item_text("""アイテムクラス: ルーンの短剣
レアリティ: ユニーク
ビノの包丁
屠殺のナイフ
--------
ルーンの短剣
物理ダメージ: 152-319 (augmented)
クリティカル率: 12.32% (augmented)
秒間アタック回数: 1.40
武器攻撃距離：1 メートル
--------
装備要求:
レベル: 65
器用さ: 81 (unmet)
知性: 117
--------
ソケット: W
--------
アイテムレベル: 84
--------
{ 暗黙モッド — クリティカル }
グローバルクリティカル率が45(40-45)%増加する
--------
{ ユニークモッド — ダメージ, 物理, アタック }
142(140-155)から233(210-235)の物理ダメージを追加する
{ ユニークモッド — 混沌, 耐性 }
混沌耐性 +29(17-29)%
{ ユニークモッド — ダメージ, クリティカル }
グローバルクリティカルダメージ倍率 +15(15-25)%
{ ユニークモッド — アタック, クリティカル }
クリティカル率が45(40-50)%増加する
{ ユニークモッド — ライフ, 混沌, 状態異常 }
毒状態の敵を倒すと3m以内の敵に毒を付与し
3m以内のプレイヤーと味方は毒の持続時間の間毎秒400ライフを自動回復する
--------
それを毒と呼ぶことはそもそもそれが
食べられるものだったということになる。
""")
    filters = resolve_trade_stat_filters(
        item, trade_base_type="Slaughter Knife", trade_name="Bino's Kitchen Knife",
    )
    properties = {
        row.stat_id: row for row in filters if row.kind == "property"
    }

    assert set(properties) >= {
        "property.physical_dps", "property.aps", "property.crit",
    }
    assert properties["property.physical_dps"].enabled is True
    assert properties["property.aps"].enabled is False
    assert properties["property.crit"].enabled is False
    # 品質表示がない武器は既存仕様どおり、比較可能な品質20%時へ正規化する。
    assert properties["property.physical_dps"].read_value == pytest.approx(395.64)
    assert not any(
        row.text == "142(140-155)から233(210-235)の物理ダメージを追加する"
        for row in filters
    )

    query = build_search_query(
        item, "Slaughter Knife", filters, trade_name="Bino's Kitchen Knife",
    )["query"]
    assert query["filters"]["weapon_filters"]["filters"]["pdps"] == {
        "min": properties["property.physical_dps"].min_value,
    }


def test_corrupted_unique_hidden_fixed_mutation_can_be_selected_exactly():
    item = parse_item_text("""アイテムクラス: 盾
レアリティ: ユニーク
ラスピスの球体
チタンスピリットシールド
--------
アイテムレベル: 83
--------
{ ユニークモッド — ダメージ, キャスター }
プレイヤーの最大ライフ100ごとにスペルダメージが4(3)%増加する
--------
コラプト状態
""")
    filters = resolve_trade_stat_filters(
        item, trade_base_type="Titanium Spirit Shield",
        trade_name="Rathpith Globe",
    )
    spell_damage = next(
        row for row in filters
        if row.stat_id == "explicit.stat_3491815140"
    )

    assert spell_damage.hidden_reason == "ユニーク固定値のため初期非表示"
    assert spell_damage.enabled is False
    assert spell_damage.min_value == 4
    assert spell_damage.max_value == 4

    selected = replace(spell_damage, enabled=True)
    query = build_search_query(
        item, "Titanium Spirit Shield", (selected,),
        trade_name="Rathpith Globe",
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "explicit.stat_3491815140",
        "value": {"min": 4, "max": 4},
    }]


def test_unique_with_more_than_three_variable_mods_does_not_preselect_all():
    labels = ("Alpha", "Beta", "Gamma", "Delta")
    body = "\n".join(
        f"+{value}({value - 5}-{value + 5}) to {label}"
        for label, value in zip(labels, (20, 30, 40, 50))
    )
    item = parse_item_text(f"""Item Class: Belts
Rarity: Unique
Many Rolls
Heavy Belt
--------
Item Level: 70
--------
{body}
""")
    entries = tuple(
        {"id": f"explicit.stat_{index}", "text": f"+# to {label}", "type": "explicit"}
        for index, label in enumerate(labels)
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    assert len(filters) == 5
    assert all(
        row.enabled == (row.stat_id == "property.quality")
        for row in filters
    )


def test_unique_pseudo_requires_two_explicit_sources_and_starts_off():
    item = ParsedItem(
        item_class="Rings", rarity="Unique", name="Test Unique",
        base_type="Ring", category="accessory",
        modifiers=(
            ItemModifier("+30% to Fire Resistance", (30.0,), ref="+#% to Fire Resistance"),
            ItemModifier(
                "+20% to Cold and Lightning Resistances", (20.0,),
                ref="+#% to Cold and Lightning Resistances",
            ),
        ),
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = {row.stat_id: row for row in resolve_trade_stat_filters(item)}

    elemental = rows["pseudo.pseudo_total_elemental_resistance"]
    assert elemental.read_value == 70.0
    assert elemental.enabled is False
    assert len(elemental.source_indexes) == 2
    default_query = build_search_query(
        item, "Ring", tuple(rows.values()), trade_name="Test Unique",
    )["query"]
    assert default_query["stats"] == [{"type": "and", "filters": []}]
    selected = tuple(
        replace(row, enabled=row.stat_id == elemental.stat_id)
        for row in rows.values()
    )
    selected_query = build_search_query(
        item, "Ring", selected, trade_name="Test Unique",
    )["query"]
    assert selected_query["stats"][0]["filters"] == [{
        "id": elemental.stat_id, "value": {"min": 63.0},
    }]


def test_corrupted_unique_pseudo_accepts_explicit_and_corrupted_implicit_sources():
    modifiers = (
        ItemModifier("+30% to Fire Resistance", (30.0,), ref="+#% to Fire Resistance"),
        ItemModifier(
            "+20% to Cold Resistance", (20.0,), kind="implicit",
            ref="+#% to Cold Resistance", generation="corrupted",
        ),
    )
    plain = ParsedItem(
        item_class="Rings", rarity="Unique", name="Test Unique",
        base_type="Ring", category="accessory", modifiers=modifiers,
    )
    corrupted = replace(plain, flags=("corrupted",))
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        plain_ids = {row.stat_id for row in resolve_trade_stat_filters(plain)}
        rows = {row.stat_id: row for row in resolve_trade_stat_filters(corrupted)}

    assert "pseudo.pseudo_total_elemental_resistance" not in plain_ids
    assert rows["pseudo.pseudo_total_elemental_resistance"].enabled is False


def test_unique_pseudo_keeps_compound_elemental_chaos_resistance_filter():
    modifiers = (
        ItemModifier(
            "+20% to Fire and Chaos Resistances", (20.0,),
            ref="+#% to Fire and Chaos Resistances", stat_id="explicit.compound",
        ),
        ItemModifier(
            "+30% to Cold Resistance", (30.0,),
            ref="+#% to Cold Resistance", stat_id="explicit.cold",
        ),
    )
    item = ParsedItem(
        item_class="Rings", rarity="Unique", name="Test Unique",
        base_type="Ring", category="accessory", modifiers=modifiers,
    )
    entries = (
        {"id": "explicit.compound", "text": "+#% to Fire and Chaos Resistances", "type": "explicit"},
        {"id": "explicit.cold", "text": "+#% to Cold Resistance", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries), patch(
        "src.poetore.trade.unique_fixed_stats", return_value=None,
    ):
        rows = {row.stat_id: row for row in resolve_trade_stat_filters(item)}

    assert "pseudo.pseudo_total_elemental_resistance" in rows
    assert "explicit.compound" in rows


@pytest.mark.parametrize(("rarity", "flags", "properties", "expected_tag"), [
    ("Unique", ("corrupted",), {}, "corrupted"),
    ("Unique", (), {"Quality": "+20%"}, "catalyst"),
    ("Rare", ("mirrored",), {}, "reflecting"),
])
def test_special_crafting_keeps_unique_numeric_stat_visible(
    rarity, flags, properties, expected_tag,
):
    modifier = ItemModifier(
        "+30% to Fire Resistance", (30.0,), ref="+#% to Fire Resistance",
        stat_id="explicit.resistance", roll_min=20.0, roll_max=40.0,
    )
    item = ParsedItem(
        item_class="Rings", rarity=rarity, name="Test Unique",
        base_type="Ring", category="accessory", properties=properties,
        modifiers=(modifier,), flags=flags,
    )
    entries = ({
        "id": "explicit.resistance", "text": "+#% to Fire Resistance", "type": "explicit",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries), patch(
        "src.poetore.trade.unique_fixed_stats", return_value=frozenset({modifier.ref}),
    ):
        row = next(row for row in resolve_trade_stat_filters(item) if row.stat_id == modifier.stat_id)

    assert row.hidden_reason == ""
    assert expected_tag in row.provenance_tags


def test_detailed_catalyst_increase_reaches_exact_trade_query():
    item = parse_item_text("""アイテムクラス: 指輪
レアリティ: ユニーク
ファウルボーン 皆を繋ぐもの
鉄の指輪
--------
品質 (防御力モッド): +10% (augmented)
--------
アイテムレベル: 71
--------
{ ファウルボーンユニークモッド — 防御 - 10%増加 }
グローバル防御力が25(10-30)%増加する
""")
    entry = {
        "id": "explicit.stat_1389153006",
        "text": "グローバル防御力が#%増加する",
        "type": "explicit",
    }
    with patch("src.poetore.trade._trade_stat_entries", return_value=(entry,)):
        filters = resolve_trade_stat_filters(
            item, trade_base_type="Iron Ring", trade_name="Le Heup of All",
        )

    defence = next(row for row in filters if row.stat_id == entry["id"])
    exact = apply_search_range((defence,), 0, item)
    assert (
        defence.read_value,
        defence.roll_min,
        defence.roll_max,
        exact[0].min_value,
    ) == (27, 11, 33, 27)
    query = build_search_query(
        item,
        trade_base_type="Iron Ring",
        trade_name="Le Heup of All",
        stat_filters=exact,
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": entry["id"],
        "value": {"min": 27},
    }]


def test_watchers_eye_uses_awakened_fixed_stats_and_keeps_unscalable_variant():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: ユニーク
Watcher's Eye
Prismatic Jewel
--------
アイテムレベル: 86
--------
{ ユニークモッド — ライフ }
最大ライフが6(4-6)%増加する
{ ユニークモッド — キャスター, 呪い }
ヘイストの影響を受けている時にテンポラルチェーンの影響を受けない — スケールできない値
(Unaffected: 影響を受けない場合でも、デバフがかけられるが、それによる効果は表れない)
""")
    entries = (
        {
            "id": "explicit.stat_983749596",
            "text": "最大ライフが#%増加する",
            "type": "explicit",
        },
        {
            "id": "explicit.stat_2806391472",
            "text": "ヘイストの影響を受けている時にテンポラルチェーンの影響を受けない",
            "type": "explicit",
        },
    )
    fixed = frozenset({"#% increased maximum Life"})
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries), patch(
        "src.poetore.trade.unique_fixed_stats", return_value=fixed
    ):
        filters = resolve_trade_stat_filters(item)
    assert [row.stat_id for row in filters] == [
        "explicit.stat_983749596",
        "explicit.stat_2806391472",
    ]
    assert filters[0].min_value == 6.0
    assert filters[1].min_value is None
    assert all(row.enabled for row in filters if not row.hidden_reason)
    assert all(not row.enabled for row in filters if row.hidden_reason)


def test_unidentified_unique_query_requires_unidentified_state():
    item = parse_item_text("""Item Class: Amulets
Rarity: Unique
Gold Amulet
--------
Item Level: 70
--------
Unidentified
""")
    assert item.name == item.base_type == "Gold Amulet"
    query = build_search_query(item, "Gold Amulet", trade_name="The Example")["query"]
    assert query["name"] == "The Example"
    assert query["filters"]["misc_filters"]["filters"]["identified"] == {"option": "false"}
    relaxed = build_search_query(
        item, "Gold Amulet", trade_name="The Example", include_unidentified=False,
    )["query"]
    assert "identified" not in relaxed.get("filters", {}).get("misc_filters", {}).get("filters", {})


def test_330_unidentified_item_tier_is_sent_as_an_exact_misc_filter():
    item = parse_item_text("""アイテムクラス: セプター
レアリティ: マジック
ヴァールセプター
--------
セプター
物理ダメージ: 37-70
クリティカル率: 7.00%
秒間アタック回数: 1.40
武器攻撃距離：1.1 メートル
--------
装備要求:
筋力: 113
知性: 113
--------
ソケット: W-W-W
--------
アイテムレベル: 78
--------
{ 暗黙モッド — ダメージ, 元素 }
元素ダメージが32%増加する
--------
未鑑定 (Tier 5)
""")

    assert item.unidentified_tier == 5
    assert "unidentified" in item.flags
    query = build_search_query(item, "Vaal Sceptre")["query"]
    misc = query["filters"]["misc_filters"]["filters"]
    assert misc["identified"] == {"option": "false"}
    assert misc["unidentified_tier"] == {"min": 5, "max": 5}

    query_with_relaxed_ui_state = build_search_query(
        item, "Vaal Sceptre", include_unidentified=False,
    )["query"]
    assert query_with_relaxed_ui_state["filters"]["misc_filters"]["filters"] == misc


VISCERA_JP = """アイテムクラス: 臓器
テンプラーの旗 (上級)
--------
胴体
--------
アイテムレベル: 83
--------
{ 暗黙モッド }
パワーチャージ1個ごとに雷ダメージの1%を追加混沌ダメージとして獲得する
--------
これを街または隠れ家にいるウィッカーマンのもとに持っていくと、取り付けることができる。
"""

VISCERA_LESSER_JP = """アイテムクラス: 臓器
彫刻された臀部 (低級)
--------
足
--------
アイテムレベル: 37
--------
{ 暗黙モッド }
トーテム設置スピードが13(10-15)%増加する
--------
これを街または隠れ家にいるウィッカーマンのもとに持っていくと、取り付けることができる。
"""


def test_viscera_query_uses_slot_and_grade_specific_implicit_exactly():
    item = parse_item_text(VISCERA_JP)
    entries = ({
        "id": "implicit.stat_3115319277",
        "text": "パワーチャージ1個ごとに雷ダメージの#%を追加混沌ダメージとして獲得する",
        "type": "implicit",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)

    assert len(filters) == 1
    assert filters[0].stat_id == "implicit.stat_3115319277"
    assert filters[0].enabled
    assert filters[0].exact
    assert filters[0].min_value == filters[0].max_value == 1.0
    assert filters[0].selection_reason == "臓器の等級固有Implicitを完全一致"

    query = build_search_query(item, item.base_type, filters)["query"]
    assert query["type"] == "テンプラーの旗"
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "viscera.body",
    }
    assert query["stats"] == [{
        "type": "and",
        "filters": [{
            "id": "implicit.stat_3115319277",
            "value": {"min": 1.0, "max": 1.0},
        }],
    }]
    assert "misc_filters" not in query["filters"]


def test_lesser_viscera_query_strips_grade_from_official_base_type():
    item = parse_item_text(VISCERA_LESSER_JP)
    entries = ({
        "id": "implicit.stat_3374165039",
        "text": "トーテム設置スピードが#%増加する",
        "type": "implicit",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)

    query = build_search_query(item, item.base_type, filters)["query"]

    assert item.properties["臓器等級"] == "低級"
    assert query["type"] == "彫刻された臀部"
    assert query["filters"]["type_filters"]["filters"]["category"] == {
        "option": "viscera.leg",
    }
    assert query["stats"][0]["filters"] == [{
        "id": "implicit.stat_3374165039",
        "value": {"min": 13.0, "max": 13.0},
    }]


def test_lesser_viscera_search_keeps_only_lesser_fetch_rows():
    item = parse_item_text(VISCERA_LESSER_JP)
    grade_filter = TradeStatFilter(
        "implicit.stat_3374165039", "低級固有Implicit", 13.0, "implicit",
        enabled=True, max_value=13.0, read_value=13.0, exact=True,
    )
    search = ({"id": "viscera-query", "result": ["lesser", "greater"]}, {})
    fetch = ({"result": [
        {
            "listing": {
                "price": {"amount": 2, "currency": "chaos"},
                "account": {"name": "lesser-seller"},
            },
            "item": {"baseType": "彫刻された臀部 (低級)"},
        },
        {
            "listing": {
                "price": {"amount": 9, "currency": "chaos"},
                "account": {"name": "greater-seller"},
            },
            "item": {"baseType": "彫刻された臀部 (上級)"},
        },
    ]}, {})

    _trade_response_cache.clear()
    with patch("src.poetore.trade._request_json", side_effect=[search, fetch]):
        result = search_prices(
            item, item.base_type, "Covens", stat_filters=(grade_filter,),
        )

    assert [(row.account, row.base_type, row.amount) for row in result.listings] == [
        ("lesser-seller", "彫刻された臀部 (低級)", 2.0),
    ]


def test_viscera_search_uses_japanese_api_and_discards_other_grade():
    item = parse_item_text(VISCERA_JP)
    grade_filter = TradeStatFilter(
        "implicit.stat_3115319277", "上級固有Implicit", 1.0, "implicit",
        enabled=True, max_value=1.0, read_value=1.0, exact=True,
    )
    search = ({"id": "viscera-query", "result": ["lesser", "greater"]}, {})
    fetch = ({"result": [
        {
            "listing": {
                "price": {"amount": 1, "currency": "chaos"},
                "account": {"name": "lesser-seller"},
            },
            "item": {"baseType": "テンプラーの旗 (下級)"},
        },
        {
            "listing": {
                "price": {"amount": 8, "currency": "chaos"},
                "account": {"name": "greater-seller"},
            },
            "item": {"baseType": "テンプラーの旗 (上級)"},
        },
    ]}, {})

    _trade_response_cache.clear()
    with patch(
        "src.poetore.trade._request_json", side_effect=[search, fetch],
    ) as request, patch(
        "src.poetore.trade.english_trade_identity",
    ) as english_identity:
        result = search_prices(
            item, item.base_type, "Covens", stat_filters=(grade_filter,),
        )

    english_identity.assert_not_called()
    assert request.call_count == 2
    assert request.call_args_list[0].args[0] == (
        "https://jp.pathofexile.com/api/trade/search/Covens"
    )
    assert request.call_args_list[1].args[0].startswith(
        "https://jp.pathofexile.com/api/trade/fetch/lesser,greater?query="
    )
    assert result.total == 2
    assert [(row.account, row.base_type, row.amount) for row in result.listings] == [
        ("greater-seller", "テンプラーの旗 (上級)", 8.0),
    ]


def test_unique_candidates_come_from_official_item_data():
    payload = {"result": [{"entries": [
        {"name": "The Example", "type": "Gold Amulet", "flags": {"unique": True}},
        {"name": "Another Example", "type": "Gold Amulet", "flags": {"unique": True}},
        {"name": "Not Unique", "type": "Gold Amulet", "flags": {}},
    ]}]}
    with patch("src.poetore.trade._item_entries_cache", None), patch(
        "src.poetore.trade._request_json", return_value=(payload, {}),
    ):
        assert unique_candidates("Gold Amulet") == ("Another Example", "The Example")


def test_unique_candidate_details_include_official_icon_urls():
    payload = {"result": [{"entries": [
        {"name": "The Example", "type": "Gold Amulet", "flags": {"unique": True}},
    ]}]}
    with patch("src.poetore.trade._item_entries_cache", None), patch(
        "src.poetore.trade._request_json", return_value=(payload, {}),
    ), patch(
        "src.poetore.trade.unique_icon_url",
        return_value="https://web.poecdn.com/example.png",
    ), patch(
        "src.poetore.trade._japanese_trade_item_name",
        return_value="日本語の例",
    ):
        assert unique_candidate_details("Gold Amulet") == (
            UniqueCandidate(
                "The Example",
                "https://web.poecdn.com/example.png",
                "日本語の例",
            ),
        )


def test_unique_candidate_details_keep_missing_official_icon_empty():
    payload = {"result": [{"entries": [
        {"name": "The Example", "type": "Gold Amulet", "flags": {"unique": True}},
    ]}]}
    with patch("src.poetore.trade._item_entries_cache", None), patch(
        "src.poetore.trade._request_json", return_value=(payload, {}),
    ), patch(
        "src.poetore.trade.unique_icon_url", return_value=None,
    ), patch(
        "src.poetore.trade._japanese_trade_item_name", return_value=None,
    ):
        assert unique_candidate_details("Gold Amulet") == (
            UniqueCandidate(
                "The Example",
                None,
                "The Example",
            ),
        )


def test_unique_variants_preserve_trade_discriminator():
    entries = (
        {"name": "Auxium", "type": "Chain Belt", "text": "Auxium Chain Belt", "flags": {"unique": True}},
        {"name": "Auxium", "type": "Chain Belt", "text": "Auxium Chain Belt (Legacy)", "disc": "legacy", "flags": {"unique": True}},
    )
    with patch("src.poetore.trade._item_entries_cache", entries):
        assert unique_variants("Auxium", "Chain Belt") == (
            ("Auxium Chain Belt", None), ("Auxium Chain Belt (Legacy)", "legacy"),
        )


def test_unique_variant_foil_and_foulborn_conditions_are_sent_exactly():
    foil = parse_item_text("""Item Class: Belts
Rarity: Unique
Auxium
Chain Belt
--------
Item Level: 70
--------
Foil
""")
    query = build_search_query(
        foil, "Chain Belt", trade_name="Auxium", trade_discriminator="legacy",
    )["query"]
    assert query["name"] == {"option": "Auxium", "discriminator": "legacy"}
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "uniquefoil"}

    plain_unique = build_search_query(
        foil, "Chain Belt", trade_name="Auxium", include_foil=False,
    )["query"]
    assert plain_unique["filters"]["type_filters"]["filters"]["rarity"] == {
        "option": "unique"
    }
    assert query["filters"]["misc_filters"]["filters"]["foulborn_item"] == {"option": "false"}

    foulborn = parse_item_text(foil.raw_text.replace("Foil", "Foulborn"))
    misc = build_search_query(foulborn, "Chain Belt", trade_name="Auxium")["query"]["filters"]["misc_filters"]["filters"]
    assert "foulborn_item" not in misc


def test_foulborn_unique_keeps_all_variable_explicit_mods_as_filters():
    item = parse_item_text("""アイテムクラス: 指輪
レアリティ: ユニーク
Foulborn Le Heup of All
Iron Ring
--------
アイテムレベル: 83
--------
{ 暗黙モッド }
1から4の物理ダメージをアタックに追加する
--------
{ ユニークモッド — 能力値 }
全ての能力値 +22(10-30)
{ ユニークモッド — 元素, 耐性 }
全ての元素耐性 +29(10-30)%
{ ユニークモッド — ドロップ }
見つかるアイテムのレアリティが16(10-30)%増加する
{ ファウルボーンユニークモッド — 防御 }
グローバル防御力が16(10-30)%増加する
""")
    filters = resolve_trade_stat_filters(item)
    assert item.name == "Le Heup of All"
    assert {row.stat_id for row in filters} >= {
        "explicit.stat_1379411836",
        "explicit.stat_2901986750",
        "explicit.stat_3917489142",
        "explicit.stat_1389153006",
    }
    assert all(row.enabled for row in filters if not row.hidden_reason)
    assert all(not row.enabled for row in filters if row.hidden_reason)
    query = build_search_query(
        item, "Iron Ring", trade_name=item.name,
        stat_filters=filters,
    )["query"]
    assert query["name"] == "Le Heup of All"
    assert "foulborn_item" not in query["filters"]["misc_filters"]["filters"]


def test_japanese_vestigial_unique_enables_implicit_and_uses_state_filter():
    item = parse_item_text("""アイテムクラス: 靴
レアリティ: ユニーク
ララケシュの短気
痕跡 リベットブーツ
--------
アーマー: 65
エナジーシールド: 14
--------
装備要求:
レベル: 40
筋力: 35
知性: 35
--------
ソケット: B
--------
アイテムレベル: 86
--------
{ 痕跡暗黙モッド — 元素, 火, 状態異常 }
近くの敵は焦げ状態になる
(Scorch: 焦げた敵は元素耐性が-10%される)
--------
{ ユニークモッド — 元素, 冷気, 耐性 }
冷気耐性 +21(15-25)%
{ ユニークモッド — 混沌, 耐性 }
混沌耐性 +20(15-25)%
{ ユニークモッド — スピード }
移動スピードが18(15-25)%増加する
{ ユニークモッド — 物理, 状態異常 }
穢れた血を付与されることがない
{ ユニークモッド }
パワーチャージを最大数持っているとして見なされる
--------
不死者にとって、
時代と瞬間に違いはあるのか？
--------
メモ: ~b/o 10 mirror
""")
    filters = resolve_trade_stat_filters(item)
    scorch = next(
        row for row in filters
        if row.stat_id == "implicit.stat_3733114005"
    )

    assert item.base_type == "リベットブーツ"
    assert scorch.generation == "vestigial"
    assert scorch.enabled
    query = build_search_query(
        item, "Riveted Boots", trade_name="Ralakesh's Impatience",
        stat_filters=filters,
    )["query"]
    assert query["name"] == "Ralakesh's Impatience"
    misc = query["filters"]["misc_filters"]["filters"]
    assert "vestigial" not in misc
    assert next(
        row for row in query["stats"][0]["filters"]
        if row["id"] == "implicit.stat_3733114005"
    )["value"] == {}

    plain = parse_item_text(item.raw_text.replace("痕跡 リベットブーツ", "リベットブーツ"))
    plain_misc = build_search_query(
        plain, "Riveted Boots", trade_name="Ralakesh's Impatience",
    )["query"]["filters"]["misc_filters"]["filters"]
    assert plain_misc["vestigial"] == {"option": "false"}


def test_foulborn_unique_keeps_fixed_replacement_mod_as_enabled_filter():
    item = parse_item_text("""アイテムクラス: 鉤爪
レアリティ: ユニーク
ファウルボーン 思考と動作の手
帝国の鉤爪
--------
アイテムレベル: 85
--------
{ ユニークモッド — 能力値 }
知性が12(8-12)%増加する
{ ユニークモッド — 能力値 }
器用さが11(8-12)%増加する
{ ファウルボーンユニークモッド }
知性25ごとに命中力が3%増加する
""")

    filters = resolve_trade_stat_filters(item)
    accuracy = next(
        row for row in filters
        if row.stat_id == "explicit.stat_4106889136"
    )

    assert accuracy.text == "知性25ごとに命中力が3%増加する"
    assert accuracy.min_value == 3
    assert accuracy.read_value == 3
    assert accuracy.generation == "foulborn"
    assert accuracy.enabled

    query = build_search_query(
        item, "Imperial Claw", trade_name="Hand of Thought and Motion",
        stat_filters=filters,
    )["query"]
    query_filter = next(
        row for row in query["stats"][0]["filters"]
        if row["id"] == "explicit.stat_4106889136"
    )
    assert query_filter["value"] == {"min": 3}


def test_foulborn_unique_localizes_name_for_japanese_trade_link():
    _trade_response_cache.clear()
    item = parse_item_text("""アイテムクラス: 指輪
レアリティ: ユニーク
Foulborn Le Heup of All
Iron Ring
--------
アイテムレベル: 83
--------
{ ユニークモッド — 能力値 }
全ての能力値 +22(10-30)
{ ユニークモッド — 元素, 耐性 }
全ての元素耐性 +29(10-30)%
{ ユニークモッド — ドロップ }
見つかるアイテムのレアリティが16(10-30)%増加する
{ ファウルボーンユニークモッド — 防御 }
グローバル防御力が16(10-30)%増加する
""")
    filters = resolve_trade_stat_filters(
        item, trade_base_type="Iron Ring", trade_name=item.name,
    )
    response = ({"id": "foulborn-query", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._japanese_trade_item_type", return_value="鉄の指輪",
    ), patch(
        "src.poetore.trade._japanese_trade_item_name", return_value="皆を繋ぐもの",
    ):
        result = search_prices(
            item, "Iron Ring", "Standard", stat_filters=filters,
            trade_name=item.name,
        )

    web_query = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])["query"]
    assert web_query["name"] == "皆を繋ぐもの"
    assert web_query["type"] == "鉄の指輪"
    assert len(web_query["stats"][0]["filters"]) == 4


def test_foulborn_repentance_uses_normal_unique_name_in_japanese_trade_link():
    _trade_response_cache.clear()
    item = parse_item_text("""アイテムクラス: 手袋
レアリティ: ユニーク
Foulborn Repentance
Crusader Gloves
--------
品質: +20% (augmented)
アーマー: 920 (augmented)
エナジーシールド: 185 (augmented)
--------
装備要求:
レベル: 66
筋力: 306 (augmented) (unmet)
知性: 306 (augmented)
--------
ソケット: B-B-B B
--------
アイテムレベル: 81
--------
{ ユニークモッド — キャスター }
アイアンウィル — スケールできない値
{ ユニークモッド — 防御, アーマー, エナジーシールド }
アーマーおよびエナジーシールドが472(400-500)%増加する
{ ユニークモッド }
要求能力値が500%増加する
{ ファウルボーンユニークモッド — 能力値 }
知性が16(12-16)%増加する
""")
    assert item.name == "Repentance"
    filters = resolve_trade_stat_filters(
        item, trade_base_type="Crusader Gloves", trade_name=item.name,
    )
    response = ({"id": "foulborn-repentance", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._japanese_trade_item_type", return_value="聖戦士のグローブ",
    ), patch(
        "src.poetore.trade._japanese_trade_item_name", return_value="悔恨",
    ):
        result = search_prices(
            item, "Crusader Gloves", "Standard", stat_filters=filters,
            trade_name=item.name,
        )

    web_query = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])["query"]
    assert web_query["name"] == "悔恨"
    assert web_query["type"] == "聖戦士のグローブ"
    assert any(
        row["id"] == "explicit.stat_656461285"
        for row in web_query["stats"][0]["filters"]
    )


def test_replica_dragonfang_uses_distinct_reservation_and_requirements_filters():
    item = parse_item_text("""アイテムクラス: アミュレット
レアリティ: ユニーク
Replica Dragonfang's Flight
Onyx Amulet
--------
アイテムレベル: 83
--------
{ 暗黙モッド — 能力値 }
全ての能力値 +15(10-16)
--------
{ ユニークモッド — 元素, 耐性 }
全ての元素耐性 +6(5-10)%
{ ユニークモッド }
スキルのリザーブ効率が6(5-10)%増加する
{ ユニークモッド }
アイテムおよびジェムの要求能力値が8(10-5)%減少する
""")
    filters = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in filters}
    assert set(by_id) == {
        "implicit.stat_1379411836",
        "explicit.stat_2901986750",
        "explicit.stat_2587176568",
        "explicit.stat_752930724",
        "property.quality",
    }
    assert by_id["explicit.stat_2587176568"].text.startswith("スキルのリザーブ効率")
    requirements = by_id["explicit.stat_752930724"]
    assert requirements.text.startswith("アイテムおよびジェムの要求能力値")
    assert requirements.min_value == 7.0
    assert requirements.inverted is True

    query = build_search_query(
        item, "Onyx Amulet", trade_name="Replica Dragonfang's Flight",
        stat_filters=tuple(replace(
            row, enabled=row.stat_id in {
                "explicit.stat_2587176568", "explicit.stat_752930724",
            },
        ) for row in filters),
    )["query"]
    stat_filters = [
        row for group in query["stats"] for row in group["filters"]
    ]
    by_query_id = {row["id"]: row["value"] for row in stat_filters}
    assert by_query_id["explicit.stat_2587176568"] == {"min": 5.0}
    assert by_query_id["explicit.stat_752930724"] == {"max": -7.0}


def test_replica_dragonfang_random_skill_is_visible_and_searchable():
    item = parse_item_text("""アイテムクラス: アミュレット
レアリティ: ユニーク
Replica Dragonfang's Flight
Onyx Amulet
--------
アイテムレベル: 83
--------
{ ユニークモッド }
全てのブレードブラスト(ファイヤーボール-マナインフューズスタッフ)ジェムのレベル +3
{ ユニークモッド }
スキルのリザーブ効率が6(5-10)%増加する
--------
「私たちがこれを作ったのですか？何故記録がないのでしょう？
何かが起こると警告はされていましたが……」
―管理者クォトラ
""")
    filters = resolve_trade_stat_filters(item)
    skill = next(
        row for row in filters
        if row.stat_id == "explicit.indexable_skill_217"
    )
    assert skill.text.startswith("全てのブレードブラスト")
    assert skill.read_value == 3
    assert skill.min_value == 2
    assert skill.enabled is True
    assert skill.hidden_reason == ""
    assert unresolved_modifier_warnings(item, filters) == ()

    query = build_search_query(
        item, "Onyx Amulet", trade_name="Replica Dragonfang's Flight",
        stat_filters=filters,
    )["query"]
    query_filters = [
        row for group in query["stats"] for row in group["filters"]
    ]
    assert {
        "id": "explicit.indexable_skill_217",
        "value": {"min": 2.0},
    } in query_filters


def test_forbidden_shako_random_supports_are_visible_and_searchable():
    for name, trade_name in (
        ("禁断のシャコー帽", "Forbidden Shako"),
        ("禁断のシャコー帽（レプリカ）", "Replica Forbidden Shako"),
    ):
        item = parse_item_text(f"""アイテムクラス: 兜
レアリティ: ユニーク
{name}
グレートクラウン
--------
アイテムレベル: 85
--------
{{ ユニークモッド }}
ソケットされたジェムはレベル8(1-10)クリティカルダメージ増加によりサポートされる
{{ ユニークモッド }}
ソケットされたジェムはレベル29(25-35)ミニオンスピードによりサポートされる
{{ ユニークモッド — 能力値 }}
全ての能力値 +29(25-30)
""")
        filters = resolve_trade_stat_filters(item, trade_name=trade_name)
        by_id = {row.stat_id: row for row in filters}

        low = by_id["explicit.indexable_support_67"]
        high = by_id["explicit.indexable_support_62"]
        assert (low.read_value, low.min_value, low.enabled) == (8, 7, True), name
        assert (high.read_value, high.min_value, high.enabled) == (29, 28, True), name
        assert unresolved_modifier_warnings(item, filters) == (), name

        query = build_search_query(
            item, "Great Crown", trade_name=trade_name,
            stat_filters=filters,
        )["query"]
        query_filters = [
            row for group in query["stats"] for row in group["filters"]
        ]
        assert {
            "id": "explicit.indexable_support_67",
            "value": {"min": 7.0},
        } in query_filters, name
        assert {
            "id": "explicit.indexable_support_62",
            "value": {"min": 28.0},
        } in query_filters, name


def test_forbidden_shako_advanced_japanese_support_names_are_searchable():
    item = parse_item_text("""アイテムクラス: 兜
レアリティ: ユニーク
禁断のシャコー帽
グレートクラウン
--------
アイテムレベル: 85
--------
{ ユニークモッド — ジェム }
ソケットされたジェムはレベル10(1-10)投射物追加(グレーター投射物追加-聖別)によりサポートされる
{ ユニークモッド — ジェム }
ソケットされたジェムはレベル25(25-35)元素伝染(グレーター投射物追加-聖別)によりサポートされる
""")
    filters = resolve_trade_stat_filters(item, trade_name="Forbidden Shako")
    by_id = {row.stat_id: row for row in filters}

    assert (by_id["explicit.indexable_support_55"].read_value,
            by_id["explicit.indexable_support_55"].min_value,
            by_id["explicit.indexable_support_55"].enabled) == (10, 10, True)
    assert (by_id["explicit.indexable_support_89"].read_value,
            by_id["explicit.indexable_support_89"].min_value,
            by_id["explicit.indexable_support_89"].enabled) == (25, 24, True)
    assert unresolved_modifier_warnings(item, filters) == ()

    query = build_search_query(
        item, "Great Crown", trade_name="Forbidden Shako",
        stat_filters=filters,
    )["query"]
    query_filters = [
        row for group in query["stats"] for row in group["filters"]
    ]
    assert {
        "id": "explicit.indexable_support_55", "value": {"min": 10.0},
    } in query_filters
    assert {
        "id": "explicit.indexable_support_89", "value": {"min": 24.0},
    } in query_filters


def test_embryonic_gift_uses_exact_search_without_unresolved_modifiers():
    item = parse_item_text("""アイテムクラス: 母胎ギフト
レアリティ: カレンシー
古代の母胎ギフト
--------
アイテムレベル: 83
1790のハイヴブラッドが必要
--------
創生の樹でユニークアイテムに成長させられる
--------
このアイテムを創生の樹の割り当て済みのユニークアイテムの母胎に配置する。右クリックで創生の樹から取り除ける。
""")

    assert uses_dedicated_exact_preset(item)
    assert default_trade_currency(item) == "chaos_divine"
    assert unresolved_modifier_warnings(item) == ()


def test_svalinn_fixed_lucky_block_is_not_an_unresolved_modifier():
    item = parse_item_text("""アイテムクラス: 盾
レアリティ: ユニーク
Svalinn
Girded Tower Shield
--------
品質: +12% (augmented)
ブロック率: 23%
アーマー: 458 (augmented)
ワード: 138 (augmented)
--------
ソケット: R-R-R
--------
アイテムレベル: 86
--------
{ 暗黙モッド — ライフ }
最大ライフ +20(10-20)
--------
{ ユニークモッド }
スペルブロック率が15(10-15)%
{ ユニークモッド — 防御 }
ワード +123(100-150)
{ ユニークモッド }
アタックブロック率の最大値 -10%
{ ユニークモッド }
スペルブロック率の最大値 -10%
{ ユニークモッド }
ブロック確率が幸運になる
(Lucky: 幸運は2度試行し、良いほうの結果を用いる)
{ ユニークモッド — キャスター, ジェム }
ブロック時にソケットされた元素スペルをトリガーする。クールダウンは0.25秒 — スケールできない値
""")
    filters = resolve_trade_stat_filters(item, trade_name="Svalinn")

    assert unique_fixed_stats("Svalinn") is None
    assert unresolved_modifier_warnings(item, filters) == ()


def test_dawnbreaker_shield_block_mod_uses_shield_specific_trade_stat():
    item = parse_item_text("""アイテムクラス: 盾
レアリティ: ユニーク
ドーンブレイカー
巨大なタワーシールド
--------
ブロック率: 45% (augmented)
アーマー: 2003 (augmented)
--------
アイテムレベル: 86
--------
{ 暗黙モッド — ライフ }
最大ライフ +17(10-20)
--------
{ ユニークモッド }
ブロック率 +22(20-25)%
""")
    filters = resolve_trade_stat_filters(item, trade_name="Dawnbreaker")

    block_modifier = next(
        modifier for modifier in item.modifiers
        if modifier.text == "ブロック率 +22(20-25)%"
    )
    assert block_modifier.stat_id == "explicit.stat_4253454700"
    assert any(row.stat_id == "property.block" for row in filters)
    block_filter = next(
        row for row in filters
        if row.stat_id == "explicit.stat_4253454700"
    )
    assert block_filter.text == "ブロック率 +22(20-25)%"
    assert block_filter.min_value == 21
    assert block_filter.hidden_reason == ""
    assert unresolved_modifier_warnings(item, filters) == ()


def test_sparse_item_with_crafted_affix_is_not_a_one_slot_finished_item():
    item = parse_item_text("""アイテムクラス: 指輪
レアリティ: レア
試作品
ルビーの指輪
--------
アイテムレベル: 85
--------
{ プレフィックスモッド「健康な」 (ティア: 1) }
最大ライフ +100(90-100)
{ マスタークラフト サフィックスモッド「製作の」 }
火耐性 +20%
""")
    empty = {row.stat_id: row.text for row in resolve_trade_stat_filters(item) if row.kind == "craft"}
    assert empty == {}


def test_six_mod_item_with_crafted_suffix_offers_empty_suffix_like_awakened():
    item = parse_item_text("""アイテムクラス: 指輪
レアリティ: レア
試作品
ルビーの指輪
--------
アイテムレベル: 85
--------
{ プレフィックスモッド「健康な」 (ティア: 1) }
最大ライフ +100(90-100)
{ プレフィックスモッド「強固な」 (ティア: 1) }
最大エナジーシールド +50(40-50)
{ プレフィックスモッド「頑丈な」 (ティア: 1) }
アーマー +100(90-100)
{ サフィックスモッド 「炎の」 (ティア: 1) }
火耐性 +40(36-40)%
{ サフィックスモッド 「氷の」 (ティア: 1) }
冷気耐性 +40(36-40)%
{ マスタークラフト サフィックスモッド「製作の」 }
雷耐性 +20%
""")
    empty = {row.stat_id: row.text for row in resolve_trade_stat_filters(item) if row.kind == "craft"}
    assert empty == {
        "pseudo.pseudo_number_of_empty_suffix_mods": "空きSuffix枠（現在1枠）",
    }


def test_four_mod_item_without_craft_does_not_offer_empty_affix_like_awakened():
    modifiers = tuple(
        ItemModifier(f"Prefix {index}", kind="prefix", affix="prefix", group=index)
        for index in range(2)
    ) + tuple(
        ItemModifier(f"Suffix {index}", kind="suffix", affix="suffix", group=100 + index)
        for index in range(2)
    )
    item = ParsedItem(
        item_class="Rings", rarity="Rare", name="Test", base_type="Ruby Ring",
        category="accessory", modifiers=modifiers,
    )
    assert not any(row.kind == "craft" for row in resolve_trade_stat_filters(item))


def test_one_empty_affix_is_optional_for_finished_and_required_for_base():
    modifiers = tuple(
        ItemModifier(f"Prefix {index}", kind="prefix", affix="prefix", group=index)
        for index in range(3)
    ) + tuple(
        ItemModifier(f"Suffix {index}", kind="suffix", affix="suffix", group=100 + index)
        for index in range(2)
    )
    item = ParsedItem(
        item_class="Rings", rarity="Rare", name="Test", base_type="Ruby Ring",
        category="accessory", item_level=85, modifiers=modifiers,
    )

    finished = next(
        row for row in resolve_trade_stat_filters(item, PRESET_FINISHED)
        if row.kind == "craft"
    )
    base = next(
        row for row in resolve_trade_stat_filters(item, PRESET_BASE)
        if row.kind == "craft"
    )

    assert (finished.stat_id, finished.min_value, finished.enabled) == (
        "pseudo.pseudo_number_of_empty_suffix_mods", 1.0, False,
    )
    assert (base.stat_id, base.min_value, base.enabled) == (
        "pseudo.pseudo_number_of_empty_suffix_mods", 1.0, True,
    )

    finished_query = build_search_query(
        item, "Ruby Ring", resolve_trade_stat_filters(item, PRESET_FINISHED),
        preset=PRESET_FINISHED,
    )["query"]
    base_query = build_search_query(
        item, "Ruby Ring", resolve_trade_stat_filters(item, PRESET_BASE),
        preset=PRESET_BASE,
    )["query"]
    assert finished_query["stats"][0]["filters"] == []
    assert base_query["stats"][0]["filters"] == [{
        "id": "pseudo.pseudo_number_of_empty_suffix_mods",
        "value": {"min": 1.0},
    }]


def test_rare_jewel_uses_two_prefix_and_two_suffix_limits():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: レア
Dusk Scar
Crimson Jewel
--------
アイテムレベル: 83
--------
{ プレフィックスモッド「轟く」 (ティア: 1) }
雷スキルのクリティカル率が14%増加する
{ プレフィックスモッド「電流の」 (ティア: 1) }
雷スキルのクリティカルダメージ倍率 +16%
{ サフィックスモッド 「抵抗力の」 (ティア: 1) }
全ての元素耐性 +9%
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。
""")
    empty = {row.stat_id: row.text for row in resolve_trade_stat_filters(item) if row.kind == "craft"}
    assert empty == {
        "pseudo.pseudo_number_of_empty_suffix_mods": "空きSuffix枠（現在1枠）",
    }


@pytest.mark.parametrize(
    ("category", "base_type", "prefixes", "suffixes", "expected_stat"),
    (
        ("accessory", "Cogwork Ring", 1, 4, "pseudo.pseudo_number_of_empty_prefix_mods"),
        ("accessory", "Geodesic Ring", 4, 1, "pseudo.pseudo_number_of_empty_suffix_mods"),
        ("accessory", "Manifold Ring", 3, 1, "pseudo.pseudo_number_of_empty_prefix_mods"),
        ("accessory", "Helical Ring", 1, 3, "pseudo.pseudo_number_of_empty_suffix_mods"),
        ("accessory", "Simplex Amulet", 1, 1, "pseudo.pseudo_number_of_empty_suffix_mods"),
        ("accessory", "Focused Amulet", 1, 1, "pseudo.pseudo_number_of_empty_prefix_mods"),
        ("abyss_jewel", "Ghastly Eye Jewel", 2, 1, "pseudo.pseudo_number_of_empty_suffix_mods"),
        ("cluster_jewel", "Large Cluster Jewel", 1, 2, "pseudo.pseudo_number_of_empty_prefix_mods"),
        ("map", "Strand Map", 3, 2, "pseudo.pseudo_number_of_empty_suffix_mods"),
    ),
)
def test_empty_affixes_use_category_and_special_base_limits(
    category, base_type, prefixes, suffixes, expected_stat,
):
    modifiers = tuple(
        ItemModifier(f"Prefix {index}", kind="prefix", affix="prefix", group=index)
        for index in range(prefixes)
    ) + tuple(
        ItemModifier(f"Suffix {index}", kind="suffix", affix="suffix", group=100 + index)
        for index in range(suffixes)
    )
    item = ParsedItem(
        item_class="Test", rarity="Rare", name="Test", base_type=base_type,
        category=category, modifiers=modifiers,
    )
    empty = {
        row.stat_id: int(row.text.removesuffix("枠）").rsplit("現在", 1)[1])
        for row in resolve_trade_stat_filters(item, trade_base_type=base_type)
        if row.kind == "craft"
    }
    assert empty == {expected_stat: 1}


@pytest.mark.parametrize("flag", ("corrupted", "mirrored"))
def test_uncraftable_rare_items_do_not_offer_empty_affix_filters(flag):
    item = ParsedItem(
        item_class="Rings", rarity="Rare", name="Test", base_type="Ruby Ring",
        category="accessory",
        modifiers=(
            ItemModifier("Prefix", kind="prefix", affix="prefix", group=1),
            ItemModifier("Suffix", kind="suffix", affix="suffix", group=2),
        ),
        flags=(flag,),
    )
    assert not any(
        row.kind == "craft" for row in resolve_trade_stat_filters(item)
    )


def test_magic_flask_does_not_offer_rare_empty_affix_filters():
    item = ParsedItem(
        item_class="Utility Flasks", rarity="Magic", name="Test",
        base_type="Granite Flask", category="flask",
        modifiers=(ItemModifier("Prefix", kind="prefix", affix="prefix", group=1),),
    )
    assert not any(
        row.kind == "craft" for row in resolve_trade_stat_filters(item)
    )


def test_trade_status_modes_map_to_official_api_options():
    item = parse_item_text(ITEM)
    assert build_search_query(item, trade_status="instant")["query"]["status"] == {"option": "securable"}
    assert build_search_query(item, trade_status="available")["query"]["status"] == {"option": "available"}
    assert build_search_query(item, trade_status="online")["query"]["status"] == {"option": "online"}


def test_unknown_trade_status_is_rejected():
    item = parse_item_text(ITEM)
    try:
        build_search_query(item, trade_status="carrier_pigeon")
    except ValueError as exc:
        assert "未対応の取引方式" in str(exc)
    else:
        raise AssertionError("unknown trade status was accepted")


def test_offline_and_listing_age_are_sent_to_trade_api():
    query = build_search_query(
        parse_item_text(ITEM), trade_status="offline", listed_within="1week",
    )["query"]
    assert query["status"] == {"option": "any"}
    assert query["filters"]["trade_filters"]["filters"]["indexed"] == {
        "option": "1week"
    }


def test_captured_beast_uses_exact_english_type_without_rarity_filter():
    item = parse_item_text("""Item Class: Captured Beasts
Rarity: Rare
Craicic Chimeral
Craicic Chimeral
--------
Right-click to add this to your bestiary.
""")
    query = build_search_query(item, "Craicic Chimeral")["query"]
    assert query["type"] == "Craicic Chimeral"
    assert "type_filters" not in query["filters"]


def test_current_japanese_captured_beast_uses_species_only_like_awakened():
    _trade_response_cache.clear()
    item = parse_item_text("""アイテムクラス: スタック可能カレンシー
レアリティ: レア
Bloodmauler the Drooling
Farric Lynx Alpha
--------
ジーナス: ヤマネコ
グループ: ネコ類
ファミリー: 原生林
--------
アイテムレベル: 83
--------
{ プレフィックスモッド「潰滅する」 (ティア: 1) }
ヒット時破砕
{ プレフィックスモッド「軽快な」 (ティア: 1) }
素早い
{ モンスターモッド }
ファルウルの存在感
{ モンスターモッド }
サテュロスの嵐
{ モンスターモッド }
霊体の猛撃
{ モンスターモッド }
血の祭壇で生贄にされた時に20%の確率で消費されない
--------
右クリックしてこのモンスターを怪獣園に追加する。
""")
    assert item.category == "captured_beast"
    assert item.base_type == "Farric Lynx Alpha"
    filters = resolve_trade_stat_filters(item)
    assert filters == ()
    assert unresolved_modifier_warnings(item, filters) == ()

    response = ({"id": "qid", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="ファルウルのリンクス・アルファ",
    ):
        result = search_prices(item, item.base_type, "Standard", stat_filters=filters)

    web_query = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])["query"]
    assert web_query["type"] == "ファルウルのリンクス・アルファ"
    assert web_query["filters"] == {
        "trade_filters": {"filters": {"collapse": {"option": "true"}}},
    }
    assert web_query["stats"] == [{"type": "and", "filters": []}]


def test_itemised_spectre_corpse_uses_awakened_exact_identity_without_mod_warnings():
    item = parse_item_text("""アイテムクラス: 死体
レアリティ: カレンシー
完全体のドルイド錬金術師
--------
死体レベル: 85
モンスターカテゴリー: 人型
--------
アイテムレベル: 85
--------
ポイゾナスコンコクションを投げる
フラスコの効果が200％増加する
所有者は3秒ごとにライフフラスコのチャージを1得る
--------
このアイテムを右クリックしてこの死体を生成する。
""")

    assert item.category == "corpse"
    assert uses_dedicated_exact_preset(item)
    filters = resolve_trade_stat_filters(item)
    assert [row.stat_id for row in filters] == ["property.item_level"]
    assert unresolved_modifier_warnings(item, filters) == ()

    query = build_search_query(
        item, item.base_type, stat_filters=filters, item_level_min=85,
    )["query"]
    assert query["type"] == "完全体のドルイド錬金術師"
    assert query["stats"] == [{"type": "and", "filters": []}]
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 85}

    query_without_ilvl = build_search_query(
        item, item.base_type, stat_filters=(), item_level_min=None,
    )["query"]
    assert "ilvl" not in query_without_ilvl["filters"]["misc_filters"]["filters"]


def test_japanese_local_physical_modifier_is_not_duplicated_after_pdps_aggregation():
    item = parse_item_text(ITEM.replace("74% increased Physical Damage", "物理ダメージが74%\u5897加する"))
    entries = ({"id": "explicit.stat_1509134228", "text": "物理ダメージが#%増加する", "type": "explicit"},)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    assert not any(row.stat_id == "explicit.stat_1509134228" for row in filters)
    assert any(row.stat_id == "property.physical_dps" for row in filters)


def test_hybrid_and_duplicate_stats_resolve_with_correct_values_and_sum():
    item = parse_item_text("""アイテムクラス: 両手剣
レアリティ: レア
地獄の破滅
略奪者の剣
--------
アイテムレベル: 67
--------
{ プレフィックスモッド「引き裂く者」(ティア: 6) }
物理ダメージが30(25-34)%増加する
命中力 +55(47-72)
{ プレフィックスモッド「重い」(ティア: 8) }
物理ダメージが44(40-49)%増加する
{ サフィックスモッド「吸収の」(ティア: 6) }
倒した敵1体ごとに4(4-6)のマナを獲得する
""")
    entries = (
        {"id": "explicit.phys", "text": "物理ダメージが#%増加する", "type": "explicit"},
        {"id": "explicit.accuracy", "text": "命中力 +# (ローカル)", "type": "explicit"},
        {"id": "explicit.mana", "text": "倒した敵1体ごとに#のマナを獲得する", "type": "explicit"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    assert [(row.stat_id, row.min_value) for row in filters if row.kind != "craft"] == [
        ("explicit.phys", 74), ("explicit.accuracy", 55), ("explicit.mana", 4),
    ]
    assert filters[0].text.endswith("(2行合計)")


def test_active_pc_league_skips_permanent_and_hard_modes():
    payload = {"result": [
        {"id": "Hardcore Mirage", "realm": "pc"},
        {"id": "Mirage", "realm": "pc"},
        {"id": "Standard", "realm": "pc"},
    ]}
    with patch("src.poetore.trade._request_json", return_value=(payload, {})):
        assert active_pc_league() == "Mirage"


def test_available_pc_leagues_matches_awakened_filters():
    payload = [
        {"id": "Standard", "realm": "pc", "rules": []},
        {"id": "Hardcore", "realm": "pc", "rules": [{"id": "Hardcore"}]},
        {"id": "Mirage", "realm": "pc", "rules": []},
        {"id": "Hardcore Mirage", "realm": "pc", "rules": [{"id": "Hardcore"}]},
        {"id": "SSF Mirage", "realm": "pc", "rules": [{"id": "NoParties"}]},
        {"id": "Ruthless", "realm": "pc", "rules": [{"id": "HardMode"}]},
    ]
    with patch("src.poetore.trade._request_json", return_value=(payload, {})):
        leagues = available_pc_leagues()
    assert [(league.id, league.hardcore) for league in leagues] == [
        ("Standard", False), ("Mirage", False), ("Hardcore Mirage", True),
    ]
    assert default_pc_league(leagues) == "Mirage"


def test_price_result_calculates_median_per_currency():
    result = PriceResult("Mirage", "q", 3, (
        PriceListing(3, "chaos"), PriceListing(7, "chaos"), PriceListing(1, "divine")
    ))
    assert result.median_by_currency() == {"chaos": 5, "divine": 1}


def test_same_seller_same_price_is_grouped_before_median():
    grouped = _group_price_listings([
        PriceListing(1, "chaos", "price-fixer"),
        PriceListing(1, "chaos", "price-fixer"),
        PriceListing(1, "chaos", "price-fixer"),
        PriceListing(8, "chaos", "seller-a"),
        PriceListing(10, "chaos", "seller-b"),
    ])
    assert [(row.amount, row.account, row.listed_times) for row in grouped] == [
        (1, "price-fixer", 3),
        (8, "seller-a", 1),
        (10, "seller-b", 1),
    ]
    assert PriceResult("Mirage", "q", 5, grouped).median_by_currency() == {
        "chaos": 8,
    }


def test_common_search_range_recalculates_from_read_value():
    row = TradeStatFilter(
        "explicit.life", "最大ライフ +100", 90, "explicit", True,
        read_value=100,
    )
    assert apply_search_range((row,), 0)[0].min_value == 100
    assert apply_search_range((row,), 20)[0].min_value == 80


def test_poe2_tier_minimum_uses_direct_mod_tier_and_fallback_for_aggregates():
    direct = TradeStatFilter(
        "explicit.fire", "+43% to Fire Resistance", 43, "explicit", True,
        read_value=43, tier=3, roll_min=40, roll_max=49, better=1,
    )
    pseudo = TradeStatFilter(
        "pseudo.elemental", "合計元素耐性 +75%", 75, "pseudo", True,
        read_value=75, roll_min=70, roll_max=80, better=1,
    )

    direct_result, pseudo_result = apply_search_range(
        (direct, pseudo), 10, poe2_rules=True, tier_minimum=True,
    )

    assert direct_result.min_value == 40
    assert pseudo_result.min_value == 67


def test_poe2_tier_minimum_uses_worst_same_tier_bound_for_lower_is_better():
    row = TradeStatFilter(
        "explicit.inverted", "効果時間が38%減少", None, "explicit", True,
        max_value=38, read_value=38, tier=2, roll_min=33, roll_max=38,
        better=-1, inverted=True,
    )

    result = apply_search_range(
        (row,), 20, poe2_rules=True, tier_minimum=True,
    )[0]

    assert (result.min_value, result.max_value) == (None, 38)


@pytest.mark.parametrize("rarity", ["rare", "レア", "magic", "マジック"])
def test_non_unique_search_range_uses_current_value_not_tier_width(rarity):
    item = ParsedItem("Spear", rarity, "Test", "Test Spear", "weapon")
    row = TradeStatFilter(
        "explicit.strength", "筋力 +33", 33, "explicit", True,
        read_value=33, roll_min=31, roll_max=33,
    )

    assert apply_search_range((row,), 10, item)[0].min_value == 29


@pytest.mark.parametrize("rarity", ["unique", "ユニーク"])
def test_unique_search_range_keeps_variable_roll_width(rarity):
    item = ParsedItem("Spear", rarity, "Test", "Test Spear", "weapon")
    row = TradeStatFilter(
        "explicit.strength", "筋力 +33", 33, "explicit", True,
        read_value=33, roll_min=31, roll_max=33,
    )

    assert apply_search_range((row,), 10, item)[0].min_value == 32


def test_search_range_does_not_reduce_discrete_link_count():
    item = parse_item_text("""アイテムクラス: 両手斧
レアリティ: レア
魂の引き裂き
ヴァールアックス
--------
ソケット: R-R-R-W-G W
--------
アイテムレベル: 85
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item)
    adjusted = {
        row.stat_id: row
        for row in apply_search_range(filters, 10, item)
        if row.stat_id.startswith("property.")
    }
    assert "property.sockets" not in adjusted
    assert adjusted["property.links"].min_value == 5
    assert "property.white_sockets" not in adjusted


def test_search_prices_keeps_item_and_seller_for_list_display():
    class Trace:
        def __init__(self):
            self.events = []

        def mark(self, event, **details):
            self.events.append((event, details))

    trace = Trace()
    _trade_response_cache.clear()
    search = ({"id": "query1", "result": ["item1"]}, {"X-Rate-Limit-Ip-State": "1:10:0"})
    fetch = ({"result": [{
        "listing": {
            "price": {"amount": 4, "currency": "chaos"},
            "account": {"name": "seller"},
            "indexed": "2026-07-22T09:21:00Z",
        },
        "item": {
            "name": "Doom Sever", "baseType": "Reaver Sword", "ilvl": 86,
            "stackSize": 3,
            "properties": [
                {"name": "Level", "values": [["20", 0]]},
                {"name": "Quality", "values": [["+23%", 1]]},
            ],
        },
    }]}, {})
    with patch(
        "src.poetore.trade._request_json", side_effect=[search, fetch],
    ), patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="略奪者の剣",
    ):
        result = search_prices(
            parse_item_text(ITEM), "Reaver Sword", "Mirage",
            performance_trace=trace,
        )
    assert result.listings == (
        PriceListing(
            4, "chaos", "seller", "Doom Sever", "Reaver Sword",
            "2026-07-22T09:21:00Z", 86, 20, 23, 3,
        ),
    )
    events = [event for event, _details in trace.events]
    assert events == [
        "trade_worker_started",
        "trade_identity_resolved",
        "trade_query_built",
        "trade_search_request_started",
        "trade_search_response",
        "trade_fetch_started",
        "trade_fetch_response",
        "trade_listings_built",
        "trade_worker_completed",
    ]
    assert trace.events[4][1]["candidates"] == 1
    assert trace.events[6][1]["rows"] == 1


def test_search_query_collapses_same_seller_at_official_trade_api():
    payload = build_search_query(
        parse_item_text(ITEM), "Reaver Sword", trade_status="available",
    )

    assert payload["query"]["filters"]["trade_filters"]["filters"]["collapse"] == {
        "option": "true",
    }


def test_search_and_japanese_trade_link_keep_seller_collapse_enabled():
    _trade_response_cache.clear()
    response = ({"id": "qid", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response) as request:
        result = search_prices(
            parse_item_text(ITEM), "Reaver Sword", "Standard",
        )

    api_payload = request.call_args.args[1]
    web_payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    expected = {"option": "true"}
    assert api_payload["query"]["filters"]["trade_filters"]["filters"]["collapse"] == expected
    assert web_payload["query"]["filters"]["trade_filters"]["filters"]["collapse"] == expected


def test_search_prices_classifies_face_to_face_instant_and_unpriced_listings():
    _trade_response_cache.clear()
    search = (
        {"id": "query1", "result": ["face", "instant", "unpriced"]},
        {},
    )
    fetch = ({"result": [
        {
            "listing": {
                "price": {"amount": 4, "currency": "chaos"},
                "account": {"name": "face-seller"},
            },
            "item": {"baseType": "Reaver Sword", "note": "~price 4 chaos"},
        },
        {
            "listing": {
                "price": {"amount": 5, "currency": "chaos"},
                "fee": 1,
                "account": {"name": "instant-seller"},
            },
            "item": {"baseType": "Reaver Sword"},
        },
        {
            "listing": {"account": {"name": "stash-seller"}},
            "item": {"baseType": "Reaver Sword"},
        },
    ]}, {})
    with patch(
        "src.poetore.trade._request_json", side_effect=[search, fetch],
    ), patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="略奪者の剣",
    ):
        result = search_prices(parse_item_text(ITEM), "Reaver Sword", "Mirage")

    assert [row.pricing_method for row in result.listings] == [
        "face_to_face", "instant", "unpriced",
    ]
    assert result.median_by_currency() == {"chaos": 4.5}


def test_search_prices_fetches_exactly_twenty_results():
    _trade_response_cache.clear()
    search = ({"id": "query1", "result": [f"item{i}" for i in range(30)]}, {})

    def block(start):
        return ({"result": [{
            "listing": {
                "price": {"amount": start + index + 1, "currency": "chaos"},
                "account": {"name": f"seller-{start + index}"},
            },
            "item": {"baseType": "Reaver Sword"},
        } for index in range(10)]}, {})

    partial_results = []
    with patch(
        "src.poetore.trade._request_json",
        side_effect=[search, block(0), block(10)],
    ) as request, patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="略奪者の剣",
    ):
        result = search_prices(
            parse_item_text(ITEM), "Reaver Sword", "Mirage",
            partial_result_callback=partial_results.append,
        )

    assert request.call_count == 3
    assert len(partial_results) == 1
    assert len(partial_results[0].listings) == 10
    assert partial_results[0].web_url == ""
    assert len(result.listings) == 20


def test_poe1_search_cancelled_before_post_sends_no_request():
    _trade_response_cache.clear()
    cancelled = threading.Event()
    cancelled.set()

    with patch("src.poetore.trade._request_json") as request:
        with pytest.raises(TradeSearchCancelled):
            search_prices(
                parse_item_text(ITEM), "Reaver Sword", "Mirage",
                cancelled=cancelled.is_set,
            )

    request.assert_not_called()


def test_poe1_search_cancelled_after_post_skips_fetch():
    _trade_response_cache.clear()
    cancelled = threading.Event()

    def request(*_args, **_kwargs):
        cancelled.set()
        return {"id": "query1", "result": ["item1"]}, {}

    with patch("src.poetore.trade._request_json", side_effect=request) as mocked:
        with pytest.raises(TradeSearchCancelled):
            search_prices(
                parse_item_text(ITEM), "Reaver Sword", "Mirage",
                cancelled=cancelled.is_set,
            )

    assert mocked.call_count == 1


def test_poe1_search_cancelled_after_first_fetch_skips_second_fetch_and_partial_result():
    _trade_response_cache.clear()
    cancelled = threading.Event()
    partial_results = []
    search = ({"id": "query1", "result": [f"item{i}" for i in range(20)]}, {})
    fetch = ({"result": []}, {})

    def request(*_args, **_kwargs):
        if request.calls == 0:
            response = search
        else:
            cancelled.set()
            response = fetch
        request.calls += 1
        return response

    request.calls = 0
    with patch("src.poetore.trade._request_json", side_effect=request) as mocked:
        with pytest.raises(TradeSearchCancelled):
            search_prices(
                parse_item_text(ITEM), "Reaver Sword", "Mirage",
                partial_result_callback=partial_results.append,
                cancelled=cancelled.is_set,
            )

    assert mocked.call_count == 2
    assert partial_results == []


def test_poe1_single_search_with_cancellation_check_keeps_normal_request_count():
    _trade_response_cache.clear()
    search = ({"id": "query1", "result": [f"item{i}" for i in range(20)]}, {})
    fetch = ({"result": []}, {})

    with patch(
        "src.poetore.trade._request_json", side_effect=[search, fetch, fetch],
    ) as request, patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="略奪者の剣",
    ):
        result = search_prices(
            parse_item_text(ITEM), "Reaver Sword", "Mirage",
            cancelled=lambda: False,
        )

    assert result.query_id == "query1"
    assert request.call_count == 3
    assert all(call.kwargs["cancelled"]() is False for call in request.call_args_list)


def test_search_prices_stops_at_twenty_even_when_sellers_are_grouped():
    _trade_response_cache.clear()
    search = ({"id": "query1", "result": [f"item{i}" for i in range(100)]}, {})

    def block(start):
        return ({"result": [{
            "listing": {
                "price": {"amount": 10, "currency": "divine"},
                "account": {"name": "same-seller"},
            },
            "item": {"baseType": "Reaver Sword"},
        } for _index in range(10)]}, {})

    with patch(
        "src.poetore.trade._request_json",
        side_effect=[search, block(0), block(10)],
    ) as request, patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="略奪者の剣",
    ):
        result = search_prices(
            parse_item_text(ITEM), "Reaver Sword", "Mirage",
        )

    assert request.call_count == 3
    assert len(result.listings) == 1
    assert result.listings[0].listed_times == 20


def test_awakened_style_rate_limit_rejects_new_queue_without_sleeping():
    _trade_rate_limiter.reset()
    try:
        _trade_rate_limiter.adjust("search", {
            "X-Rate-Limit-Rules": "trade-search-request-limit",
            "X-Rate-Limit-trade-search-request-limit": "1:10:60",
            "X-Rate-Limit-trade-search-request-limit-State": "1:10:0",
        })

        with pytest.raises(TradeApiError, match=r"約12秒後"):
            _prevent_trade_queue()
    finally:
        _trade_rate_limiter.reset()


def test_awakened_style_rate_limit_does_not_delay_available_requests():
    _trade_rate_limiter.reset()
    response = SimpleNamespace(
        status=200,
        headers={
            "X-Rate-Limit-Rules": "trade-search-request-limit",
            "X-Rate-Limit-trade-search-request-limit": "10:10:60",
            "X-Rate-Limit-trade-search-request-limit-State": "1:10:0",
        },
        data=b'{"id":"query1","result":[]}',
    )
    try:
        with patch(
            "src.poetore.trade._trade_http_pool.request",
            return_value=response,
        ), patch("src.poetore.trade.time.sleep") as sleep:
            _request_json(
                "https://www.pathofexile.com/api/trade/search/Standard",
                {"query": {}},
            )
            _request_json(
                "https://www.pathofexile.com/api/trade/search/Standard",
                {"query": {}},
            )
        sleep.assert_not_called()
    finally:
        _trade_rate_limiter.reset()


def test_trade2_rate_limit_is_separate_from_poe1_trade_limit():
    _trade_rate_limiter.reset()
    _trade2_rate_limiter.reset()
    try:
        _trade2_rate_limiter.adjust("search", {
            "X-Rate-Limit-Rules": "trade2-search-request-limit",
            "X-Rate-Limit-trade2-search-request-limit": "1:10:60",
            "X-Rate-Limit-trade2-search-request-limit-State": "1:10:0",
        })

        _prevent_trade_queue(
            "https://www.pathofexile.com/api/trade/search/Standard"
        )
        with pytest.raises(TradeApiError, match=r"約12秒後"):
            _prevent_trade_queue(
                "https://www.pathofexile.com/api/trade2/search/Standard"
            )
    finally:
        _trade_rate_limiter.reset()
        _trade2_rate_limiter.reset()


def test_search_prices_logs_request_payload_and_response_summary(capsys):
    _trade_response_cache.clear()
    search = ({"id": "query1", "result": ["item1"]}, {"X-Rate-Limit-Ip-State": "1:10:0"})
    fetch = ({"result": [{
        "listing": {"price": {"amount": 4, "currency": "chaos"}},
        "item": {"baseType": "Reaver Sword"},
    }]}, {})
    with patch("src.poetore.trade._request_json", side_effect=[search, fetch]):
        search_prices(
            parse_item_text(ITEM), "Reaver Sword", "Mirage",
            trade_status="available",
        )

    output = capsys.readouterr().out
    assert "[POETORE TRADE] search: league='Mirage'" in output
    assert "trade_status='available' api_status='available'" in output
    assert '"type": "Reaver Sword"' in output
    assert '"status": {' in output
    assert '"option": "available"' in output
    assert "search response: query_id='query1' candidates=1" in output
    assert "priced_listings=1 rate_limit='1:10:0'" in output


def test_search_result_exposes_japanese_trade_url_and_reuses_cache():
    _trade_response_cache.clear()
    response = ({"id": "qid", "result": [], "total": 0}, {})
    item = replace(parse_item_text(ITEM), name="破滅の切断", base_type="上質な 略奪者の剣")
    with patch("src.poetore.trade._request_json", return_value=response) as request:
        first = search_prices(item, "Reaver Sword", "Standard")
        second = search_prices(item, "Reaver Sword", "Standard")
    assert request.call_count == 1
    assert first.cached is False and second.cached is True
    parsed_url = urlsplit(first.web_url)
    assert parsed_url.scheme == "https"
    assert parsed_url.netloc == "jp.pathofexile.com"
    assert parsed_url.path == "/trade/search/Standard"
    web_payload = json.loads(parse_qs(parsed_url.query)["q"][0])
    assert web_payload["query"]["type"] == "略奪者の剣"
    assert "qid" not in first.web_url


@pytest.mark.parametrize(("english_name", "japanese_name"), (
    ("Eternal Damnation", "永遠の破滅"),
    ("Voll's Devotion", "ヴォールの献身"),
))
def test_unidentified_unique_candidate_is_kept_in_japanese_trade_url(
    english_name, japanese_name,
):
    _trade_response_cache.clear()
    item = parse_item_text("""アイテムクラス: アミュレット
レアリティ: ユニーク
瑪瑙のアミュレット
--------
アイテムレベル: 85
--------
未鑑定
""")
    response = ({"id": "qid", "result": [], "total": 0}, {})
    with (
        patch("src.poetore.trade._request_json", return_value=response),
        patch(
            "src.poetore.trade._english_trade_item_type",
            return_value="Agate Amulet",
        ),
        patch(
            "src.poetore.trade._japanese_trade_item_type",
            return_value="瑪瑙のアミュレット",
        ),
        patch(
            "src.poetore.trade._japanese_trade_item_name",
            return_value=japanese_name,
        ) as localize_name,
    ):
        result = search_prices(
            item,
            "Agate Amulet",
            "Standard",
            trade_name=english_name,
            include_unidentified=True,
        )

    web_payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    assert web_payload["query"]["name"] == japanese_name
    assert web_payload["query"]["type"] == "瑪瑙のアミュレット"
    assert web_payload["query"]["filters"]["misc_filters"]["filters"]["identified"] == {
        "option": "false",
    }
    localize_name.assert_called_with(english_name)


def test_magic_base_jewel_web_url_does_not_add_affixed_name_as_type():
    _trade_response_cache.clear()
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: マジック
凶悪な 避難所の ビリジアンジュエル
--------
アイテムレベル: 82
--------
{ プレフィックスモッド「凶悪な」 (ティア: 1) — ダメージ, アタック }
剣によるダメージが14(14-16)%増加する
{ サフィックスモッド 「避難所の」 (ティア: 1) — 元素, 冷気, 雷, 耐性 }
冷気および雷耐性 +12(10-12)%
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。
""")
    filters = (
        TradeStatFilter(
            "explicit.stat_83050999",
            "剣によるダメージが14(14-16)%増加する",
            12.6, "prefix", True,
        ),
        TradeStatFilter(
            "explicit.stat_4277795662",
            "冷気および雷耐性 +12(10-12)%",
            10.8, "suffix", True,
        ),
    )
    response = ({"id": "qid", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response):
        result = search_prices(
            item, "Viridian Jewel", "Standard", stat_filters=filters,
            exact_base_type=False,
        )

    web_payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    web_query = web_payload["query"]
    assert "type" not in web_query
    assert web_query["filters"]["type_filters"]["filters"] == {
        "rarity": {"option": "magic"},
        "category": {"option": "jewel.base"},
    }
    assert [row["id"] for row in web_query["stats"][0]["filters"]] == [
        "explicit.stat_83050999",
        "explicit.stat_4277795662",
    ]


def test_current_japanese_flask_resolves_reduced_duration_and_opens_localized_trade():
    _trade_response_cache.clear()
    item = parse_item_text("""アイテムクラス: ユーティリティフラスコ
レアリティ: マジック
Abecedarian's Jade Flask of Depletion
--------
3.70 (augmented)秒間持続
使用時に60中30チャージを消費
現在0チャージ
回避力 +1500
--------
装備要求:
レベル: 27
--------
アイテムレベル: 42
--------
{ プレフィックスモッド「初学者の」 (ティア: 3) }
持続時間が38(38-33)%減少する
効果が25%増加する
{ サフィックスモッド 「消費の」 (ティア: 4) — 防御, エナジーシールド, キャスター }
効果中はスペルダメージの0.5%をエナジーシールドとしてリーチする
""")
    filters = resolve_trade_stat_filters(item)
    duration = next(row for row in filters if row.stat_id == "explicit.stat_1256719186")
    assert duration.ref == "#% increased Duration"
    assert duration.inverted is True
    assert unresolved_modifier_warnings(item, filters) == ()
    ilvl = next(row for row in filters if row.stat_id == "property.item_level")
    assert ilvl.enabled is False

    response = ({"id": "qid", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._trade_item_entries",
        return_value=({"type": "Jade Flask"},),
    ), patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="翡翠のフラスコ",
    ) as localize:
        result = search_prices(
            item, item.base_type, "Standard",
            stat_filters=(replace(duration, enabled=True),),
        )

    localize.assert_called_once_with("Jade Flask")
    web_query = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])["query"]
    assert web_query["type"] == "翡翠のフラスコ"
    assert web_query["stats"][0]["filters"] == [{
        "id": "explicit.stat_1256719186",
        "value": {"max": -38.0},
    }]


def test_current_japanese_tincture_opens_localized_trade_without_affixed_type():
    _trade_response_cache.clear()
    item = parse_item_text("""アイテムクラス: チンキ
レアリティ: マジック
Tenacious Blood Sap Tincture of Battering
--------
毎秒0.85 (augmented)のマナ燃焼を付与する
不活性化時のクールダウン 6秒
--------
装備要求:
レベル: 45
--------
アイテムレベル: 47
--------
{ プレフィックスモッド「固く握った」 (ティア: 3) }
マナ燃焼レートが18(20-18)%減少する
{ サフィックスモッド 「殴打の」 (ティア: 3) — ダメージ, 物理, アタック }
近接武器は30(30-39)%の確率で敵物理ダメージ軽減を無視する
""")
    filters = resolve_trade_stat_filters(item)
    mana_burn = next(row for row in filters if row.stat_id == "explicit.stat_116232170")
    assert mana_burn.inverted is False
    assert unresolved_modifier_warnings(item, filters) == ()
    assert next(
        row for row in filters if row.stat_id == "property.item_level"
    ).enabled is False

    response = ({"id": "qid", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._trade_item_entries",
        return_value=({"type": "Blood Sap Tincture"},),
    ), patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="血の樹液のチンキ",
    ) as localize:
        result = search_prices(
            item, item.base_type, "Standard",
            stat_filters=(replace(mana_burn, enabled=True),),
        )

    localize.assert_called_once_with("Blood Sap Tincture")
    web_query = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])["query"]
    assert web_query["type"] == "血の樹液のチンキ"
    assert web_query["stats"][0]["filters"] == [{
        "id": "explicit.stat_116232170",
        "value": {"min": 16.0},
    }]


def test_tincture_effect_uses_tincture_specific_duplicate_trade_stat():
    item = parse_item_text("""アイテムクラス: チンキ
レアリティ: マジック
強い 液状化の 血の樹液のチンキ
--------
毎秒0.43 (augmented)のマナ燃焼を付与する
不活性化時のクールダウン 6秒
--------
装備要求:
レベル: 46
--------
アイテムレベル: 84
--------
{ 暗黙モッド — ダメージ, 物理, アタック, 状態異常 - 35%増加 }
近接武器により20%の確率で出血を付与する
近接武器による出血ダメージが85(60-90)%増加する
--------
{ プレフィックスモッド「強い」 (ティア: 3) - 35%増加 }
効果が35%増加する
マナ燃焼レートが48(47-51)%増加する
{ サフィックスモッド 「液状化の」 (ティア: 3) — ダメージ, アタック - 35%増加 }
近接武器によるアタックの継続ダメージ倍率 +23(19-23)%
""")
    duplicate_entries = (
        {
            "id": "explicit.stat_2448920197",
            "text": "効果が#%増加する",
            "type": "explicit",
        },
        {
            "id": "explicit.stat_3529940209",
            "text": "効果が#%増加する",
            "type": "explicit",
        },
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=duplicate_entries):
        filters = resolve_trade_stat_filters(item)

    effect = next(row for row in filters if row.text == "効果が35%増加する")
    assert effect.stat_id == "explicit.stat_3529940209"
    assert effect.min_value == 35
    assert not any(row.stat_id == "explicit.stat_2448920197" for row in filters)

    query = build_search_query(
        item, "Blood Sap Tincture",
        stat_filters=(replace(effect, enabled=True),),
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "explicit.stat_3529940209",
        "value": {"min": 35},
    }]


def test_transfigured_gem_web_url_uses_localized_base_type_with_discriminator():
    _trade_response_cache.clear()
    item = _gem_item("爆撃するクローンのミラーアロー", level=14, quality=0)
    response = ({"id": "qid", "result": [], "total": 0}, {})
    jp_items = (
        {"type": "ミラーアロー"},
        {
            "type": "ミラーアロー",
            "text": "爆撃するクローンのミラーアロー",
            "disc": "alt_x",
        },
    )
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._jp_trade_item_entries", return_value=jp_items,
    ):
        result = search_prices(
            item, "Mirror Arrow of Bombarding Clones", "Standard",
        )

    web_payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    assert web_payload["query"]["type"] == {
        "option": "ミラーアロー",
        "discriminator": "alt_x",
    }


def test_japanese_transfigured_gem_text_resolves_to_english_variant_identity():
    item = _gem_item("動地のグラウンドスラム", level=20, quality=20)
    aligned_items = ((
        {
            "type": "Ground Slam",
            "text": "Ground Slam of Earthshaking",
            "disc": "alt_x",
        },
        {
            "type": "グラウンドスラム",
            "text": "動地のグラウンドスラム",
            "disc": "alt_x",
        },
    ),)
    with patch(
        "src.poetore.trade._aligned_trade_item_pairs",
        return_value=iter(aligned_items),
    ):
        trade_type, trade_name = english_trade_identity(item)

    assert trade_type == "Ground Slam of Earthshaking"
    assert trade_name is None
    query = build_search_query(item, trade_type)["query"]
    assert query["type"] == {
        "option": "Ground Slam",
        "discriminator": "alt_x",
    }


def test_vaal_gem_detailed_copy_searches_the_vaal_item_not_the_normal_gem():
    item = parse_item_text("""Item Class: Skill Gems
Rarity: Gem
Molten Strike
--------
Attack, Projectile, Area, Melee, Strike, Fire, Chaining, Vaal
Level: 1
--------
Vaal Molten Strike
--------
Souls Per Use: 15
Can Store 3 Uses
--------
Corrupted
""")

    query = build_search_query(item, item.base_type)["query"]

    assert item.base_type == "Vaal Molten Strike"
    assert query["type"] == "Vaal Molten Strike"

    response = ({"id": "qid", "result": [], "total": 0}, {})
    jp_items = ({"type": "ヴァールモルテンストライク"},)
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._jp_trade_item_entries", return_value=jp_items,
    ):
        result = search_prices(item, item.base_type, "Standard")

    web_payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    assert web_payload["query"]["type"] == "ヴァールモルテンストライク"


def test_scrying_orb_searches_the_official_map_area_variant():
    item = parse_item_text("""アイテムクラス: スタック可能カレンシー
レアリティ: カレンシー
透視のオーブ
--------
マップエリア: 岸辺
--------
アトラス上のマップを透視する
--------
このアイテムを右クリックして、アトラス上のマップを左クリックする。
--------
メモ: ~b/o 4 chaos
""")
    aligned = ((
        {"type": "10021", "text": "Scrying Orb (Strand)", "disc": "scrying_orb"},
        {"type": "10021", "text": "透視のオーブ (岸辺)", "disc": "scrying_orb"},
    ),)

    with patch(
        "src.poetore.trade._aligned_trade_item_pairs",
        side_effect=lambda: iter(aligned),
    ):
        trade_type, trade_name = english_trade_identity(item)
        query = build_search_query(item, trade_type)["query"]

    assert trade_type == "10021"
    assert trade_name is None
    assert query["type"] == {"option": "10021", "discriminator": "scrying_orb"}


def test_japanese_vaal_grace_copy_builds_a_vaal_grace_query():
    item = parse_item_text("""アイテムクラス: スキルジェム
レアリティ: ジェム
グレース
--------
オーラ, スペル, 範囲効果, 持続時間, ヴァール
レベル: 1
--------
ヴァールグレース
--------
使用ごとの必要ソウル: 50
1回分保持可能
--------
コラプト状態
""")

    query = build_search_query(item, item.base_type)["query"]

    assert item.base_type == "Vaal Grace"
    assert query["type"] == "Vaal Grace"


@pytest.mark.parametrize(
    ("oils", "expected_visible"),
    [
        ((10, 10, 10), False),  # 黒色のみ
        ((10, 11, 10), True),   # 乳白色
        ((10, 12, 10), True),   # 銀色
        ((10, 13, 10), True),   # 金色
    ],
)
def test_modifiable_amulet_shows_anointments_using_valuable_oils(
    oils, expected_visible,
):
    item = ParsedItem(
        item_class="アミュレット",
        rarity="レア",
        name="試験用",
        base_type="オニキスのアミュレット",
        category="accessory",
        modifiers=(
            ItemModifier(
                "処刑人 を割り当てる",
                kind="enchant",
                ref="Allocates #",
                stat_id="enchant.allocates",
                option_value=10016,
                oils=oils,
            ),
        ),
    )
    entries = ({"id": "enchant.allocates", "type": "enchant", "text": "# を割り当てる"},)

    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)

    enchant_rows = tuple(
        row for row in filters if row.stat_id == "enchant.allocates"
    )
    assert bool(enchant_rows) is expected_visible
    assert any(row.stat_id == "property.quality" for row in filters)
    if expected_visible:
        assert enchant_rows[0].oils == oils
        assert enchant_rows[0].enabled is False


def test_query_supports_option_not_count_and_special_item_states():
    item = parse_item_text(ITEM)
    item = replace(item, flags=item.flags + ("searing_item", "tangled_item", "veiled"))
    filters = (
        TradeStatFilter("enchant.allocates", "処刑人 を割り当てる", None, "enchant", True,
                        option_value=10016),
        TradeStatFilter("explicit.bad", "除外", None, "explicit", True,
                        group_type="not", group_key="exclude"),
        TradeStatFilter("explicit.one", "候補1", None, "explicit", True,
                        group_type="count", group_key="either", group_min=1),
        TradeStatFilter("explicit.two", "候補2", None, "explicit", True,
                        group_type="count", group_key="either", group_min=1),
    )
    query = build_search_query(item, stat_filters=filters)["query"]
    assert query["stats"][0]["filters"][0] == {
        "id": "enchant.allocates", "value": {"option": 10016},
    }
    assert {group["type"] for group in query["stats"]} == {"and", "not", "count"}
    count = next(group for group in query["stats"] if group["type"] == "count")
    assert count["value"] == {"min": 1}
    misc = query["filters"]["misc_filters"]["filters"]
    assert misc["searing_item"] == misc["tangled_item"] == {"option": "true"}
    assert "veiled" not in misc
    without_veiled = build_search_query(
        item, stat_filters=filters, include_veiled=False,
    )["query"]
    assert "veiled" not in without_veiled["filters"]["misc_filters"]["filters"]


def test_eldritch_item_filters_can_be_disabled_independently():
    item = replace(
        parse_item_text(ITEM),
        flags=parse_item_text(ITEM).flags + ("searing_item", "tangled_item"),
    )

    initial = build_search_query(item)["query"]
    initial_misc = initial["filters"]["misc_filters"]["filters"]
    assert initial_misc["searing_item"] == {"option": "true"}
    assert initial_misc["tangled_item"] == {"option": "true"}

    eater_disabled = build_search_query(
        item, include_searing=True, include_tangled=False,
    )["query"]
    eater_disabled_misc = eater_disabled["filters"]["misc_filters"]["filters"]
    assert eater_disabled_misc["searing_item"] == {"option": "true"}
    assert "tangled_item" not in eater_disabled_misc

    both_disabled = build_search_query(
        item, include_searing=False, include_tangled=False,
    )["query"]
    both_disabled_misc = both_disabled["filters"]["misc_filters"]["filters"]
    assert "searing_item" not in both_disabled_misc
    assert "tangled_item" not in both_disabled_misc


def test_option_stat_query_does_not_include_numeric_bounds():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: レア
思案する瞳
クラスタージュエル (小)
--------
アイテムレベル: 83
--------
パッシブスキルを2個追加する (enchant)
追加される通常パッシブスキルは付与: 回避力が15%増加する (enchant)
""")
    filters = resolve_trade_stat_filters(
        item, PRESET_FINISHED, "Small Cluster Jewel",
    )
    base_effect = next(
        row for row in filters
        if row.stat_id.split("|", 1)[0] == "enchant.stat_3948993189"
    )
    assert base_effect.option_value == 43
    assert base_effect.min_value == 15

    query = build_search_query(
        item, stat_filters=(replace(base_effect, enabled=True),),
    )["query"]
    sent = query["stats"][0]["filters"][0]
    assert sent == {
        "id": "enchant.stat_3948993189",
        "value": {"option": 43},
    }


def test_dark_monarch_holy_armaments_variant_is_enabled_and_sent_exactly():
    item = parse_item_text("""アイテムクラス: 兜
レアリティ: ユニーク
闇の王
リッチのサークレット
--------
エナジーシールド: 205 (augmented)
--------
アイテムレベル: 86
--------
{ ユニークモッド — 防御, エナジーシールド }
最大エナジーシールド +76(50-100)
{ ユニークモッド — ミニオン, ジェム }
全てのミニオンスキルジェムのレベル +1
{ ユニークモッド — 混沌, 耐性 }
混沌耐性 +33(27-37)%
{ ユニークモッド }
光半径が50%減少する
{ ユニークモッド }
スケルトン召喚(アニメイトウェポン-ホーリーアーマメント)の最大数が二倍になる
スケルトン召喚(アニメイトウェポン-ホーリーアーマメント)以外のミニオンを召喚できない
""")

    filters = resolve_trade_stat_filters(item, trade_name="The Dark Monarch")
    variant = next(
        row for row in filters
        if row.stat_id == "explicit.stat_56473917|16"
    )
    assert variant.enabled
    assert not variant.hidden_reason

    query = build_search_query(
        item, "Lich's Circlet", filters, trade_name="The Dark Monarch",
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "explicit.stat_56473917|16",
        "value": {},
    }]


def test_forbidden_flame_ascendancy_uses_trade_site_composite_stat_id():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: ユニーク
禁じられた炎
クリムゾンジュエル
--------
アイテムレベル: 86
--------
禁じられた炎に一致するモッドがあれば元素の要塞を割り当てる
""")

    filters = resolve_trade_stat_filters(item, trade_name="Forbidden Flame")
    ascendancy = next(
        row for row in filters
        if row.stat_id == "explicit.stat_2460506030|4917"
    )
    assert ascendancy.enabled
    assert ascendancy.option_value is None

    query = build_search_query(
        item, "Crimson Jewel", (ascendancy,), trade_name="Forbidden Flame",
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "explicit.stat_2460506030|4917",
        "value": {},
    }]


def test_veiled_chip_uses_matching_veiled_stat_ids_like_awakened():
    item = parse_item_text("""Item Class: Body Armours
Rarity: Rare
Test Mantle
Vaal Regalia
--------
Item Level: 86
--------
{ Prefix Modifier "Catarina's Veiled" }
Veiled Prefix
{ Suffix Modifier "of Aisling's Veil" }
Veiled Suffix
""")
    veiled = [modifier for modifier in item.modifiers if modifier.kind == "veiled"]
    assert [(modifier.ref, modifier.stat_id) for modifier in veiled] == [
        ("Catarina's Veiled", "veiled.mod_63772"),
        ("of Aisling's Veil", "veiled.mod_48007"),
    ]

    enabled = build_search_query(item, include_veiled=True)["query"]
    assert enabled["stats"][0]["filters"] == [
        {"id": "veiled.mod_63772", "value": {}},
        {"id": "veiled.mod_48007", "value": {}},
    ]
    assert "veiled" not in enabled["filters"]["misc_filters"]["filters"]

    disabled = build_search_query(item, include_veiled=False)["query"]
    assert disabled["stats"][0]["filters"] == []


def test_veiled_item_starts_with_only_its_veiled_type_enabled():
    item = ParsedItem(
        "Body Armours", "Rare", "Test Mantle", "Vaal Regalia", "armour",
        item_level=86, flags=("veiled",),
        modifiers=(
            ItemModifier(
                "Catarina's Veiled", kind="veiled",
                ref="Catarina's Veiled", stat_id="veiled.mod_63772",
            ),
            ItemModifier(
                "+100 to maximum Life", (100,), kind="prefix", tier=1,
                ref="+# to maximum Life", stat_id="explicit.life",
            ),
        ),
    )
    entries = ({
        "id": "explicit.life", "text": "+# to maximum Life", "type": "explicit",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    assert filters
    assert not any(row.enabled for row in filters)

    query = build_search_query(
        item, "Vaal Regalia", filters,
        include_veiled=True, preset=PRESET_FINISHED,
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "veiled.mod_63772",
        "value": {},
    }]


def test_japanese_veiled_header_resolves_its_specific_stat_id():
    item = parse_item_text("""アイテムクラス: 鎧
レアリティ: レア
試験の衣
ヴァールレガリア
--------
アイテムレベル: 86
--------
{ プレフィックスモッド「ヴェールされた」 }
ヴェールされたプレフィックス
""")
    veiled = next(modifier for modifier in item.modifiers if modifier.kind == "veiled")
    assert veiled.ref == "Veiled"
    assert veiled.stat_id == "veiled.mod_65000"


def _gem_item(name="アーク", level=20, quality=20, corrupted=False):
    return parse_item_text(f"""アイテムクラス: スキルジェム
レアリティ: ジェム
{name}
--------
レベル: {level}
品質: +{quality}%
--------
アイテムレベル: 1
--------
{"コラプト状態" if corrupted else ""}
""")


def test_gem_filters_use_awakened_max_level_quality_and_corruption_rules():
    normal = _gem_item(level=20, quality=16)
    filters = {row.stat_id: row for row in resolve_trade_stat_filters(normal, trade_base_type="Arc")}
    assert filters["property.gem_level"].enabled is True
    assert filters["property.quality"].enabled is True
    query = build_search_query(normal, "Arc", tuple(filters.values()))["query"]
    assert query["filters"]["misc_filters"]["filters"] == {
        "corrupted": {"option": "false"}, "gem_level": {"min": 20.0}, "quality": {"min": 16.0},
    }

    corrupted_only = build_search_query(
        normal, "Arc", tuple(filters.values()), include_corrupted="only",
    )["query"]
    assert corrupted_only["filters"]["misc_filters"]["filters"]["corrupted"] == {
        "option": "true"
    }

    both = build_search_query(
        normal, "Arc", tuple(filters.values()), include_corrupted=True,
    )["query"]
    assert "corrupted" not in both["filters"]["misc_filters"]["filters"]

    low = _gem_item(level=19, quality=15)
    assert all(not row.enabled for row in resolve_trade_stat_filters(low, trade_base_type="Arc"))


def test_gem_filter_uses_gem_level_instead_of_requirement_level():
    item = parse_item_text("""アイテムクラス: サポートジェム
レアリティ: ジェム
範囲ダメージ集中サポート
--------
レベル: 3
--------
装備条件:
レベル: 26
知性: 45
--------
次のレベル:
レベル: 29
知性: 49
""")
    level_filter = next(
        row for row in resolve_trade_stat_filters(
            item, trade_base_type="Concentrated Effect Support",
        ) if row.stat_id == "property.gem_level"
    )
    assert level_filter.read_value == 3
    assert level_filter.min_value == 3


def test_explicit_gem_level_minimum_overrides_stat_filter():
    item = _gem_item(level=20, quality=0)
    legacy = TradeStatFilter(
        "property.gem_level", "ジェムレベル", 20.0, "gem", True,
    )
    query = build_search_query(
        item, "Arc", stat_filters=(legacy,), gem_level_min=18,
    )["query"]
    assert query["filters"]["misc_filters"]["filters"]["gem_level"] == {"min": 18}


def test_explicit_gem_level_range_overrides_stat_filter():
    item = _gem_item(level=20, quality=0)
    legacy = TradeStatFilter(
        "property.gem_level", "ジェムレベル", 20.0, "gem", True,
    )
    query = build_search_query(
        item, "Arc", stat_filters=(legacy,),
        gem_level_min=16, gem_level_max=16,
    )["query"]
    assert query["filters"]["misc_filters"]["filters"]["gem_level"] == {
        "min": 16, "max": 16,
    }


def test_explicit_gem_quality_minimum_overrides_stat_filter():
    item = _gem_item(level=20, quality=16)
    legacy = TradeStatFilter(
        "property.quality", "品質", 16.0, "gem", True,
    )
    query = build_search_query(
        item, "Arc", stat_filters=(legacy,), quality_min=20,
    )["query"]
    assert query["filters"]["misc_filters"]["filters"]["quality"] == {"min": 20}


def test_explicit_link_minimum_overrides_stat_filter():
    item = parse_item_text(ITEM)
    legacy = TradeStatFilter(
        "property.links", "最大リンク数", 6.0, "socket", True,
    )
    query = build_search_query(
        item, stat_filters=(legacy,), links_min=5,
    )["query"]
    assert query["filters"]["socket_filters"]["filters"]["links"] == {"min": 5}


def test_transfigured_vaal_awakened_and_exceptional_gem_identity():
    transfigured = _gem_item("サージングのアーク", 20, 16)
    filters = resolve_trade_stat_filters(transfigured, trade_base_type="Arc of Surging")
    assert next(row for row in filters if row.stat_id == "property.quality").enabled is False
    query = build_search_query(transfigured, "Arc of Surging", filters)["query"]
    assert query["type"] == {"option": "Arc", "discriminator": "alt_x"}

    empower = _gem_item("エンパワーサポート", 3, 0)
    level = next(row for row in resolve_trade_stat_filters(empower, trade_base_type="Empower Support")
                 if row.stat_id == "property.gem_level")
    assert level.enabled is True
    awakened = _gem_item("覚醒のエンパワーサポート", 3, 0)
    awakened_level = next(row for row in resolve_trade_stat_filters(
        awakened, trade_base_type="Awakened Empower Support"
    ) if row.stat_id == "property.gem_level")
    assert awakened_level.enabled is False
    assert build_search_query(_gem_item("ヴァールアーク", 20, 20, True), "Vaal Arc")["query"]["type"] == "Vaal Arc"


def test_unique_item_level_exceptions_match_awakened():
    watchers = replace(parse_item_text("""Item Class: Jewels
Rarity: Unique
Prismatic Jewel
--------
Item Level: 86
--------
Unidentified
"""), name="Watcher's Eye")
    query = build_search_query(watchers, "Prismatic Jewel", trade_name="Watcher's Eye")["query"]
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 86}

    agnerod = replace(watchers, name="Agnerod West", flags=(), item_level=81)
    filters = resolve_trade_stat_filters(agnerod)
    level = next(row for row in filters if row.stat_id == "property.item_level")
    assert level.min_value == 80
    query = build_search_query(agnerod, "Imperial Staff", filters, trade_name="Agnerod West")["query"]
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 80.0}


def test_map_properties_blight_and_valdo_safety_filters():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
ブライトに破壊された峡谷マップ
峡谷マップ
--------
マップティア: 16
アイテム数量: +120%
アイテムレアリティ: +75%
モンスターパックサイズ: +42%
追加マップ: +25%
追加スカラベ: +30%
マップ完了報酬: Mageblood
--------
アイテムレベル: 83
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(item)
    enabled = {row.stat_id: row for row in filters if row.enabled}
    assert enabled["property.map_tier"].min_value == 16
    # AwakenedのBlighted Map ExactはMap本体条件だけを使い、rolled map statsは出さない。
    assert "property.map_quantity" not in enabled
    assert "property.map_rarity" not in enabled
    assert "property.map_pack_size" not in enabled
    assert "pseudo.pseudo_map_more_map_drops" not in enabled
    assert "pseudo.pseudo_map_more_scarab_drops" not in enabled
    assert enabled["property.map_uberblighted"].enabled
    assert "explicit.stat_1095765106" not in enabled
    query = build_search_query(item, "Canyon Map", filters)["query"]
    map_filters = query["filters"]["map_filters"]["filters"]
    assert map_filters["map_tier"] == {"min": 16.0}
    assert map_filters["map_uberblighted"] == {"option": "true"}
    assert map_filters["map_completion_reward"] == {"option": "Mageblood"}


def test_blighted_map_ignores_all_map_mods_and_unresolved_warnings():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
Glyph Stone
Blighted Map (Tier 16)
--------
マップエリア: 干上がった海
アイテム数量: +75% (augmented)
アイテムレアリティ: +45% (augmented)
モンスターパックサイズ: +29% (augmented)
--------
アイテムレベル: 83
--------
モンスターレベル：83
--------
{ 暗黙モッド }
エリアは真菌に覆われている
マップのアイテムの数量のモッドはその数値の20%がブライトチェストにも影響する
3回アノイントすることができる — スケールできない値
このエリアに元々生息していた生物はいなくなる — スケールできない値
--------
{ プレフィックスモッド「多様な」 (ティア: 1) }
エリアのモンスターの種類が増える — スケールできない値
{ プレフィックスモッド「装甲付き」 (ティア: 1) — 物理 }
モンスターの物理ダメージ軽減率 +40%
{ プレフィックスモッド「電撃の」 (ティア: 1) — ダメージ, 物理, 元素, 雷 }
モンスターは物理ダメージの97(90-110)%を追加雷ダメージとして与える
{ サフィックスモッド 「耐久力の」 (ティア: 1) }
モンスターはヒット時にエンデュランスチャージを1個獲得する
{ サフィックスモッド 「虐殺の」 (ティア: 1) }
モンスターはアタックによるヒット時に重傷を付与する
{ サフィックスモッド 「干魃の」 (ティア: 1) }
全てのプレイヤーの獲得フラスコチャージが50%減少する
""")
    filters = resolve_trade_stat_filters(item)
    assert {row.stat_id for row in filters} == {
        "property.map_tier", "property.map_blighted",
    }
    assert unresolved_modifier_warnings(item, filters) == ()


def test_330_japanese_blighted_map_uses_area_variant_and_true_filter():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: ノーマル
ブライトに覆われたマップ (ティア 3)
--------
マップエリア: 熱帯の島
--------
アイテムレベル: 72
--------
モンスターレベル：70
--------
{ 暗黙モッド }
エリアは成長する真菌に寄生されている
最大3回アノイントできる — スケールできない値
このエリアに元々生息していた生物はいなくなる — スケールできない値
--------
自身のマップデバイスで使用することでこのティアまたはそれよりティアの低いマップに移動する。マップは一度のみ使用できる。""")
    aligned = ((
        {"type": "5647", "text": "Blighted Map (Tropical Island)", "disc": "blighted"},
        {"type": "5647", "text": "ブライトマップ (熱帯の島)", "disc": "blighted"},
    ),)

    with patch(
        "src.poetore.trade._aligned_trade_item_pairs",
        side_effect=lambda: iter(aligned),
    ):
        trade_type, trade_name = english_trade_identity(item)
        filters = resolve_trade_stat_filters(item)
        query = build_search_query(item, trade_type, filters)["query"]

    assert trade_type == "5647"
    assert trade_name is None
    assert {row.stat_id for row in filters} == {
        "property.map_tier", "property.map_blighted",
    }
    assert query["type"] == {"option": "5647", "discriminator": "blighted"}
    map_filters = query["filters"]["map_filters"]["filters"]
    assert map_filters["map_tier"] == {"min": 3.0}
    assert map_filters["map_blighted"] == {"option": "true"}
    assert "map_uberblighted" not in map_filters

    with patch(
        "src.poetore.trade._aligned_trade_item_pairs",
        side_effect=lambda: iter(()),
    ):
        fallback_type, fallback_name = english_trade_identity(item)
        fallback_query = build_search_query(
            item, fallback_type, filters, trade_name=fallback_name,
        )["query"]

    assert fallback_type is None
    assert fallback_name is None
    assert "type" not in fallback_query
    assert fallback_query["filters"]["map_filters"]["filters"]["map_blighted"] == {
        "option": "true",
    }


def test_valdo_reward_and_multiline_mods_use_official_exact_filters():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
Befuddling Frontier
Valdo Map
--------
報酬: フォイル 魅惑
--------
アイテムレベル: 100
--------
{ ユニークモッド }
ビヨンドからのモンスターは冒涜領域を生成する
ビヨンドボスはスポーンしない
{ ユニークモッド }
モンスターはプレイヤーから2m以内にいる時だけダメージを受ける
プレイヤーの光半径に対するモッドはこの範囲にも適用される
--------
フォイル (天体の翠玉)
""")
    filters = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in filters}
    assert by_id["property.map_completion_reward"].option_value == "Allure"
    assert by_id["property.map_completion_reward"].option_text == "魅惑"
    assert by_id["explicit.stat_2624514051"].enabled is True
    assert by_id["explicit.stat_3791071930"].enabled is True
    assert by_id["explicit.stat_1095765106"].group_type == "not"
    assert unresolved_modifier_warnings(item, filters) == ()


CONQUEROR_CITADEL_STATS = (
    (
        "バラン",
        "implicit.stat_2563183002|1",
        "エリアにはバランの砦が出現する\n"
        "アイテムの数量はその数値の20%がバランのドロップするアイテムの量を増加させる",
    ),
    (
        "ヴェリタニア",
        "implicit.stat_2563183002|2",
        "エリアにはヴェリタニアの砦が出現する\n"
        "アイテムの数量はその数値の20%がヴェリタニアのドロップするアイテムの量を増加させる",
    ),
    (
        "アル・ヘズミン",
        "implicit.stat_2563183002|3",
        "エリアにはアル・ヘズミンの砦が出現する\n"
        "アイテムの数量はその数値の20%がアル・ヘズミンのドロップするアイテムの量を増加させる",
    ),
    (
        "ドロックス",
        "implicit.stat_2563183002|4",
        "エリアにはドロックスの砦が出現する\n"
        "アイテムの数量はその数値の20%がドロックスのドロップするアイテムの量を増加させる",
    ),
)


@pytest.mark.parametrize(("conqueror", "stat_id", "stat_text"), CONQUEROR_CITADEL_STATS)
def test_conqueror_citadel_multiline_implicit_uses_single_official_filter(
    conqueror, stat_id, stat_text,
):
    item = parse_item_text(f"""アイテムクラス: マップ
レアリティ: レア
悪夢の努力
マップ (ティア 16)
--------
アイテム数量: +49% (augmented)
アイテムレアリティ: +29% (augmented)
モンスターパックサイズ: +19% (augmented)
--------
アイテムレベル: 83
--------
モンスターレベル：83
--------
{{ 暗黙モッド }}
エリアには{conqueror}の砦が出現する
アイテムの数量はその数値の20%が{conqueror}のドロップするアイテムの量を増加させる
--------
""")
    entries = ({"id": stat_id, "text": stat_text, "type": "implicit"},)

    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)

    citadel = next(row for row in filters if row.stat_id == stat_id)
    assert citadel.text == stat_text
    assert citadel.enabled is True
    assert citadel.min_value is None
    assert citadel.max_value is None
    assert unresolved_modifier_warnings(item, filters) == ()
    query = build_search_query(item, stat_filters=filters)
    query_filters = {
        row["id"]: row
        for group in query["query"]["stats"]
        for row in group["filters"]
    }
    assert query_filters[stat_id]["value"] == {}


def test_veritania_citadel_full_japanese_copy_has_no_unresolved_warning():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
悪夢の努力
マップ (ティア 16)
--------
アイテム数量: +49% (augmented)
アイテムレアリティ: +29% (augmented)
モンスターパックサイズ: +19% (augmented)
--------
アイテムレベル: 83
--------
モンスターレベル：83
--------
{ 暗黙モッド }
エリアにはヴェリタニアの砦が出現する
アイテムの数量はその数値の20%がヴェリタニアのドロップするアイテムの量を増加させる
--------
{ プレフィックスモッド「鏡の」 (ティア: 1) — ダメージ, 元素 }
レアモンスターは元素の棘を持ち1500の元素ダメージを反射する
{ プレフィックスモッド「燃える」 (ティア: 1) — ダメージ, 物理, 元素, 火 }
モンスターは物理ダメージの107(90-110)%を追加火ダメージとして与える
{ プレフィックスモッド「力ある」 (ティア: 1) — 元素, 火, 冷気, 雷, 状態異常 }
モンスターはヒット時に20%の確率で発火、凍結および感電を付与する
{ サフィックスモッド 「均衡の」 (ティア: 1) — ダメージ, 元素 }
プレイヤーは曝露を付与することができない
--------
自身のマップデバイスで使用することでこのティアまたはそれよりティアの低いマップに移動する。マップは一度のみ使用できる。
""")
    _, stat_id, stat_text = CONQUEROR_CITADEL_STATS[1]
    entries = ({"id": stat_id, "text": stat_text, "type": "implicit"},)

    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)

    assert any(row.stat_id == stat_id and row.enabled for row in filters)
    assert unresolved_modifier_warnings(item, filters) == ()


GUARDIAN_MAP_STATS = (
    {
        "id": "implicit.stat_1792283443|1",
        "text": "エリアはシェイパーのインフルエンスを受けている",
        "type": "implicit",
    },
    {
        "id": "implicit.stat_1792283443|2",
        "text": "エリアはエルダーのインフルエンスを受けている",
        "type": "implicit",
    },
    *(
        {
            "id": f"implicit.stat_3624393862|{option}",
            "text": f"マップは{name}に支配されている",
            "type": "implicit",
        }
        for option, name in enumerate((
            "エンスレイバー", "エラディケイター", "コンストリクター", "プリファイヤー",
        ), start=1)
    ),
)


def test_shaper_guardian_map_enables_influence_identity_implicit():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
災いの召喚
シェイパーガーディアンマップ
--------
アイテムレベル: 83
--------
モンスターレベル：83
--------
{ 暗黙モッド }
エリアはシェイパーのインフルエンスを受けている — スケールできない値
--------
""")

    with patch("src.poetore.trade._trade_stat_entries", return_value=GUARDIAN_MAP_STATS):
        filters = resolve_trade_stat_filters(item)

    influence = next(
        row for row in filters if row.stat_id == "implicit.stat_1792283443|1"
    )
    assert influence.enabled is True
    assert influence.selection_reason == "Guardian Map固有の暗黙条件"
    assert unresolved_modifier_warnings(item, filters) == ()
    query_filters = {
        row["id"]: row
        for group in build_search_query(item, stat_filters=filters)["query"]["stats"]
        for row in group["filters"]
    }
    assert query_filters[influence.stat_id]["value"] == {}


@pytest.mark.parametrize(("guardian", "option", "copied_suffix"), (
    ("エンスレイバー", 1, ""),
    ("エラディケイター", 2, "(...)"),
    ("コンストリクター", 3, ""),
    ("プリファイヤー", 4, ""),
))
def test_elder_guardian_map_enables_influence_and_occupied_implicits(
    guardian, option, copied_suffix,
):
    item = parse_item_text(f"""アイテムクラス: マップ
レアリティ: レア
古臭い辺境
マップ (ティア 16)
--------
アイテムレベル: 83
--------
モンスターレベル：83
--------
{{ 暗黙モッド }}
エリアはエルダーのインフルエンスを受けている — スケールできない値
マップは{guardian}{copied_suffix}に支配されている — スケールできない値
--------
""")

    with patch("src.poetore.trade._trade_stat_entries", return_value=GUARDIAN_MAP_STATS):
        filters = resolve_trade_stat_filters(item)

    expected_ids = {
        "implicit.stat_1792283443|2",
        f"implicit.stat_3624393862|{option}",
    }
    selected = {row.stat_id for row in filters if row.enabled}
    assert expected_ids <= selected
    assert unresolved_modifier_warnings(item, filters) == ()
    query_filters = {
        row["id"]: row
        for group in build_search_query(item, stat_filters=filters)["query"]["stats"]
        for row in group["filters"]
    }
    assert all(query_filters[stat_id]["value"] == {} for stat_id in expected_ids)


def test_valdo_reward_uses_english_api_value_and_japanese_web_value():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
Befuddling Frontier
Valdo Map
--------
報酬: フォイル 魅惑
--------
アイテムレベル: 100
--------
フォイル (天体の翠玉)
""")
    response = ({"id": "qid", "result": [], "total": 0}, {})
    with patch(
        "src.poetore.trade._english_trade_item_name", return_value="Allure"
    ), patch(
        "src.poetore.trade._japanese_trade_item_type", return_value="ヴァルドマップ"
    ), patch("src.poetore.trade._request_json", return_value=response) as request:
        filters = resolve_trade_stat_filters(item)
        result = search_prices(
            item, "Valdo Map", "Standard", stat_filters=filters,
            include_foil=True,
        )

    api_payload = request.call_args.args[1]
    assert api_payload["query"]["filters"]["map_filters"]["filters"][
        "map_completion_reward"
    ] == {"option": "Allure"}
    web_payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    assert web_payload["query"]["type"] == "ヴァルドマップ"
    assert web_payload["query"]["filters"]["map_filters"]["filters"][
        "map_completion_reward"
    ] == {"option": "魅惑"}


def test_detailed_generic_map_type_is_not_sent_as_trade_base_type():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
Insane Intent
Map (Tier 16)
--------
アイテム数量: +65% (augmented)
アイテムレアリティ: +39% (augmented)
モンスターパックサイズ: +25% (augmented)
--------
アイテムレベル: 85
--------
モンスターレベル：83
--------
{ プレフィックスモッド「凍りつく」 (ティア: 1) }
モンスターは物理ダメージの98(90-110)%を追加冷気ダメージとして与える
""")
    filters = resolve_trade_stat_filters(item, trade_base_type=item.base_type)
    query = build_search_query(item, item.base_type, filters)["query"]

    assert "type" not in query
    assert query["filters"]["map_filters"]["filters"]["map_tier"] == {"min": 16.0}


def test_unique_generic_map_matches_awakened_identity_and_ignores_rolls():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: ユニーク
オバの呪われた財宝
マップ (ティア 16)
--------
アイテム数量: +40% (augmented)
--------
アイテムレベル: 84
--------
モンスターレベル：83
--------
{ ユニークモッド — ライフ }
モンスターのライフが42(40-50)%上昇する
{ ユニークモッド — ダメージ }
モンスターのダメージが35(30-40)%増加する
{ ユニークモッド — ダメージ, 混沌 }
エリアには冒涜領域がまだらに存在する
{ ユニークモッド }
エリアは時間が経つと致命的になる
""")
    filters = resolve_trade_stat_filters(item, trade_base_type="Map")
    assert [
        row.stat_id for row in filters if row.enabled
    ] == ["property.map_tier"]

    tier = next(row for row in filters if row.stat_id == "property.map_tier")
    query = build_search_query(
        item,
        "Map",
        (replace(tier, max_value=tier.min_value),),
        trade_name="Oba's Cursed Trove",
    )["query"]

    exact_map = {"option": "Map", "discriminator": "map"}
    exact_name = {"option": "Oba's Cursed Trove", "discriminator": "map"}
    assert query["type"] == exact_map
    assert query["name"] == exact_name
    assert query["stats"] == [{"type": "and", "filters": []}]
    assert query["filters"]["map_filters"]["filters"]["map_tier"] == {
        "min": 16.0, "max": 16.0,
    }


@pytest.mark.parametrize("text", [
    """アイテムクラス: マップ
レアリティ: ノーマル
Map (Tier 16)
--------
アイテムレベル: 85
--------
モンスターレベル：83
""",
    """Item Class: Maps
Rarity: Unique
The Coward's Trial
Cursed Crypt Map
--------
Map Tier: 16
Item Level: 83
""",
    """アイテムクラス: マップ
レアリティ: レア
ブライトマップ
峡谷マップ
--------
マップティア: 16
アイテムレベル: 83
""",
    """アイテムクラス: マップ
レアリティ: レア
Befuddling Frontier
Valdo Map
--------
報酬: フォイル 魅惑
アイテムレベル: 100
""",
])
def test_all_map_variants_never_send_item_level(text):
    item = parse_item_text(text)
    filters = resolve_trade_stat_filters(item)
    assert all(row.stat_id != "property.item_level" for row in filters)

    stale_filters = filters + (TradeStatFilter(
        "property.item_level", "古いilvl条件", float(item.item_level), "base", True,
    ),)
    query = build_search_query(
        item, item.base_type, stale_filters,
        item_level_min=item.item_level,
    )["query"]
    misc = query.get("filters", {}).get("misc_filters", {}).get("filters", {})
    assert "ilvl" not in misc


def test_dedicated_exact_normal_item_uses_nonunique_ilvl_and_exact_stats_only():
    item = parse_item_text("""Item Class: Two Hand Swords
Rarity: Normal
Reaver Sword
--------
Item Level: 85
--------
Quality: +20%
Sockets: R-R-R-R-R-R
""")
    filters = resolve_trade_stat_filters(item, trade_base_type="Reaver Sword")
    ids = {row.stat_id: row for row in filters}
    assert ids["property.item_level"].enabled and ids["property.item_level"].min_value == 85
    assert "property.total_dps" not in ids
    assert "pseudo.pseudo_number_of_empty_prefix_mods" not in ids
    query = build_search_query(item, "Reaver Sword", filters)["query"]
    assert query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "nonunique"}
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 85.0}


@pytest.mark.parametrize("category,rarity", [
    ("map", "Rare"), ("memory_line", "Rare"), ("invitation", "Normal"),
    ("heist_contract", "Rare"), ("heist_blueprint", "Rare"),
    ("expedition_logbook", "Rare"), ("flask", "Magic"), ("tincture", "Magic"),
    ("sanctum_relic", "Rare"), ("charm", "Rare"), ("idol", "Rare"),
    ("captured_beast", "Rare"),
])
def test_awakened_supported_categories_use_dedicated_exact(category, rarity):
    item = ParsedItem("Test", rarity, "Test", "Test", category)
    assert uses_dedicated_exact_preset(item)


def test_misc_map_boss_invitation_ignores_fixed_reward_quantity_implicit():
    item = parse_item_text("""アイテムクラス: その他マップアイテム
レアリティ: ノーマル
極性の招待状
--------
アイテムレベル: 83
--------
{ 暗黙モッド }
アイテムの数量のモッドはボスからドロップする報酬の量に影響する
--------
一度ブラック・スターに捕まれば、
逃げ場はない。
--------
自身のマップデバイスで使用することで、極性の虚無へのポータルを開く。
""")
    filters = resolve_trade_stat_filters(item)

    assert item.category == "invitation"
    assert all(row.kind != "implicit" for row in filters)
    assert unresolved_modifier_warnings(item, filters) == ()


@pytest.mark.parametrize(("text", "stat_id", "expected_min"), [
    (
        "自身のアクションスピードは最低でも基礎値の90%となる",
        "explicit.stat_179010262",
        None,
    ),
    (
        "プレイヤーにより凍結させられた敵が受けるダメージが20%増加する",
        "explicit.stat_849085925",
        None,
    ),
    (
        "敵の蠢く虫は2秒ごとにスポーンする",
        "explicit.stat_933024928",
        None,
    ),
    (
        "エルダーアイテムを4個装備していれば反射物理ダメージを受けることがない",
        "explicit.stat_609019022",
        None,
    ),
    (
        "クリティカル時に混沌の力を4秒間獲得する",
        "explicit.stat_1183009081",
        4,
    ),
    (
        "120m以内のレアおよびユニークの敵はミニマップアイコンを持つ",
        "explicit.stat_2543266731",
        120,
    ),
    (
        "レアモンスターを倒すとそのモッドの全てを60秒間獲得する",
        "explicit.stat_2913235441",
        60,
    ),
])
def test_only_api_verified_fixed_number_stats_omit_numeric_bounds(
    text, stat_id, expected_min,
):
    item = parse_item_text(f"""アイテムクラス: 指輪
レアリティ: ユニーク
ファウルボーン テスト
鉄の指輪
--------
アイテムレベル: 85
--------
{{ ファウルボーンユニークモッド }}
{text}
""")

    row = next(
        row for row in resolve_trade_stat_filters(item, trade_base_type="Iron Ring")
        if row.stat_id == stat_id
    )
    assert row.min_value == expected_min
    assert row.max_value is None


@pytest.mark.parametrize("category", ["sentinel"])
def test_product_exclusions_do_not_enter_dedicated_exact(category):
    item = ParsedItem("Test", "Rare", "Test", "Test", category)
    assert not uses_dedicated_exact_preset(item)


def test_dedicated_exact_magic_flask_keeps_t1_t2_and_crafted_only():
    item = ParsedItem(
        item_class="Utility Flasks", rarity="Magic", name="Test", base_type="Granite Flask",
        category="flask", item_level=84,
        modifiers=(
            ItemModifier("T1", (35,), kind="prefix", tier=1, stat_id="explicit.t1"),
            ItemModifier("T3", (20,), kind="suffix", tier=3, stat_id="explicit.t3"),
            ItemModifier("Crafted", (10,), kind="crafted", stat_id="crafted.one"),
        ),
    )
    entries = (
        {"id": "explicit.t1", "text": "T1", "type": "explicit"},
        {"id": "explicit.t3", "text": "T3", "type": "explicit"},
        {"id": "crafted.one", "text": "Crafted", "type": "crafted"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    rows = {row.stat_id: row for row in filters}
    assert rows["explicit.t1"].enabled is True
    assert rows["explicit.t3"].enabled is False
    assert rows["crafted.one"].enabled is True
    assert rows["property.item_level"].enabled is False


def test_dedicated_exact_magic_flask_hides_instilling_enchantment():
    item = parse_item_text("""アイテムクラス: ユーティリティフラスコ
レアリティ: マジック
検査者の 虹の シルバーフラスコ
--------
アイテムレベル: 85
--------
チャージがフルになった時に使用される (enchant)
--------
{ プレフィックスモッド「検査者の」 (ティア: 3) }
持続時間が27(26-30)%増加する
{ サフィックスモッド 「虹の」 (ティア: 1) }
効果中は20(18-20)%の元素耐性が追加される
""")

    filters = resolve_trade_stat_filters(item)
    rows = {row.stat_id: row for row in filters}
    enchant = rows["enchant.stat_3287581721"]
    assert enchant.text == "チャージがフルになった時に使用される (enchant)"
    assert enchant.enabled is False
    assert enchant.hidden_reason
    assert enchant.min_value is None

    query = build_search_query(
        item, "Silver Flask", filters, preset=PRESET_FINISHED,
    )["query"]
    assert not any(
        row["id"] == "enchant.stat_3287581721"
        for row in query["stats"][0]["filters"]
    )


def test_dedicated_exact_magic_flask_keeps_enkindling_enchantment():
    item = ParsedItem(
        "Utility Flasks", "Magic", "Test", "Granite Flask", "flask",
        item_level=84,
        modifiers=(
            ItemModifier(
                "70% increased effect\nGains no Charges during Flask Effect",
                (70,), kind="enchant",
                ref="Gains no Charges during Flask Effect",
                stat_id="enchant.enkindling",
            ),
        ),
    )
    entries = ({
        "id": "enchant.enkindling",
        "text": "#% increased effect\\nGains no Charges during Flask Effect",
        "type": "enchant",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    enchant = next(row for row in filters if row.stat_id == "enchant.enkindling")
    assert enchant.enabled is True
    assert not enchant.hidden_reason


def test_forbidden_tome_below_83_uses_exact_area_level_range():
    item = ParsedItem(
        item_class="Misc Map Items", rarity="Normal", name="Forbidden Tome",
        base_type="Forbidden Tome", category="unknown", item_level=None,
        properties={"Area Level": "78"}, raw_text="Area Level: 78",
    )
    filters = resolve_trade_stat_filters(item)
    area = next(row for row in filters if row.stat_id == "property.area_level")
    assert area.min_value == 78 and area.max_value == 78 and area.enabled


def test_inscribed_ultimatum_uses_name_only_without_detail_filters():
    item = ParsedItem(
        item_class="Misc Map Items", rarity="Currency",
        name="アルティメイタムの刻印", base_type="Inscribed Ultimatum",
        category="currency", properties={
            "クリア条件": "敵のウェーブを倒せ", "エリアレベル": "83",
            "必要な生贄": "消去のオーブ x4", "報酬": "捧げたカレンシーを倍にする",
        }, modifiers=(ItemModifier("モンスターのダメージが20%増加する", (20,)),),
    )

    assert is_inscribed_ultimatum(item)
    assert resolve_trade_stat_filters(item) == ()
    query = build_search_query(item, "Inscribed Ultimatum")["query"]
    assert query["type"] == "Inscribed Ultimatum"
    assert query["stats"] == [{"type": "and", "filters": []}]
    assert query["filters"] == {
        "trade_filters": {"filters": {"collapse": {"option": "true"}}},
    }


def test_heist_blueprint_contract_and_logbook_rules():
    blueprint = parse_item_text("""アイテムクラス: 設計図
レアリティ: レア
試作品
設計図
--------
エリアレベル: 83
情報を聞いた区画数: 4
--------
アイテムレベル: 83
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(blueprint)
    ids = {row.stat_id: row for row in filters}
    assert ids["property.area_level"].enabled
    assert ids["property.heist_wings"].min_value == 4
    assert ids["pseudo.pseudo_number_of_enchant_mods"].group_type == "not"
    query = build_search_query(blueprint, "Blueprint", filters)["query"]
    assert query["filters"]["heist_filters"]["filters"]["heist_wings"] == {"min": 4.0}

    contract = parse_item_text("""アイテムクラス: 契約書
レアリティ: レア
試作品
契約書
--------
エリアレベル: 81
必要なジョブ: 知覚能力 レベル 3
依頼書目標の価値: プライスレス
--------
アイテムレベル: 81
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(contract)
    ids = {row.stat_id: row for row in filters}
    assert ids["property.heist_perception"].min_value == 3
    assert ids["property.heist_objective_value"].option_value == "priceless"


def test_current_japanese_blueprint_copy_uses_revealed_wings_like_awakened():
    blueprint = parse_item_text("""アイテムクラス: 計画書
レアリティ: マジック
Stoic Blueprint: Underbelly
--------
エリアレベル: 83
情報を聞いた区画: 1/4
情報を聞いた脱出ルート: 1/8
情報を聞いた報酬部屋: 3/28
必要ジョブ 怪力 (レベル 1)
必要ジョブ 敏捷性 (レベル 1)
必要ジョブ 欺瞞 (レベル 5)
アイテム数量: +16% (augmented)
アイテムレアリティ: +9% (augmented)
アラートレベル減少: +6% (augmented)
ロックダウンまでの時間: +6% (augmented)
活動可能な増援の最大数: +6% (augmented)
--------
アイテムレベル: 83
--------
{ プレフィックスモッド「克己する」 (ティア: 1) }
ガードが受けるダメージが29(30-27)%減少する
--------
ローグハーバーにいる特定のNPCに話しかけ、諜報を使って追加の区画や部屋の情報を聞くことができます。
""")

    assert blueprint.properties["情報を聞いた区画"] == "1/4"
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(blueprint)
    ids = {row.stat_id: row for row in filters}
    assert ids["property.area_level"].min_value == 83
    assert ids["property.heist_wings"].min_value == 1
    assert "property.item_level" not in ids
    assert not any(
        row.stat_id.startswith("property.heist_")
        and row.stat_id != "property.heist_wings"
        for row in filters
    )
    assert not any(row.kind in {"prefix", "suffix"} for row in filters)
    assert unresolved_modifier_warnings(blueprint, filters) == ()

    query = build_search_query(blueprint, "Blueprint: Underbelly", filters)["query"]
    assert query["filters"]["heist_filters"]["filters"]["heist_wings"] == {"min": 1.0}
    assert "ilvl" not in query.get("filters", {}).get("misc_filters", {}).get("filters", {})

    _trade_response_cache.clear()
    response = ({"id": "blueprint-query", "result": [], "total": 0}, {})
    with patch("src.poetore.trade._request_json", return_value=response), patch(
        "src.poetore.trade._japanese_trade_item_type",
        return_value="計画書: 無法地帯",
    ):
        result = search_prices(
            blueprint, "Blueprint: Underbelly", "Standard", stat_filters=filters,
        )
    web_payload = json.loads(parse_qs(urlsplit(result.web_url).query)["q"][0])
    assert web_payload["query"]["type"] == "計画書: 無法地帯"
    assert web_payload["query"]["filters"]["heist_filters"]["filters"][
        "heist_wings"
    ] == {"min": 1.0}

    logbook = parse_item_text("""アイテムクラス: ログブック
レアリティ: レア
遠征ログブック
ログブック
--------
エリアレベル: 82
--------
アイテムレベル: 82
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(logbook)
    assert next(row for row in filters if row.stat_id == "property.area_level").min_value == 81


def test_current_japanese_contract_copy_uses_required_job_like_awakened():
    contract = parse_item_text("""アイテムクラス: 依頼書
レアリティ: レア
Vengeance Pact
Contract: Underbelly
--------
依頼人: 真夜中の修理人
ハイスト目標: アリモルの腕 (中程度な価値)
エリアレベル: 49
必要ジョブ 工作 (レベル 1)
アイテム数量: +64% (augmented)
--------
アイテムレベル: 49
--------
{ プレフィックスモッド「燃える」 (ティア: 4) }
モンスターは物理ダメージの31(30-49)%を追加火ダメージとして与える
{ プレフィックスモッド「連鎖する」 (ティア: 2) }
モンスターのスキルは追加で1回連鎖する
{ プレフィックスモッド「敵愾心の」 (ティア: 4) }
報酬部屋のモンスターが受けるダメージが17(18-16)%減少する
{ サフィックスモッド 「悩みの」 (ティア: 4) }
アラートレベル25%ごとにプレイヤーのアーマーが5%低下する
""")

    assert contract.category == "heist_contract"
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(contract)
    ids = {row.stat_id: row for row in filters}
    assert ids["property.area_level"].min_value == 49
    assert ids["property.heist_engineering"].min_value == 1
    assert ids["property.heist_engineering"].enabled
    assert "property.item_level" not in ids
    assert "property.heist_objective_value" not in ids
    assert not any(row.kind in {"prefix", "suffix"} for row in filters)
    assert unresolved_modifier_warnings(contract, filters) == ()

    query = build_search_query(contract, "Contract: Underbelly", filters)["query"]
    assert query["filters"]["heist_filters"]["filters"]["heist_engineering"] == {
        "min": 1.0,
    }
    assert "ilvl" not in query.get("filters", {}).get("misc_filters", {}).get("filters", {})


def test_logbook_factions_are_parsed_and_only_first_area_is_initially_active():
    item = parse_item_text("""Item Class: Expedition Logbooks
Rarity: Rare
Expedition Logbook
--------
Area Level: 83
--------
Black Scythe Mercenaries
Area contains an Expedition Boss (1)
--------
Druids of the Broken Circle
""")
    entries = (
        {"id": "pseudo.pseudo_logbook_faction_mercenaries", "text": "ログブックは次の組織を含む: 黒い鎌の傭兵団", "type": "pseudo"},
        {"id": "pseudo.pseudo_logbook_faction_druids", "text": "ログブックは次の組織を含む: 壊れた環の祭司", "type": "pseudo"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(item)
    factions = [row for row in filters if row.stat_id.startswith("pseudo.pseudo_logbook_faction_")]
    assert [row.stat_id for row in factions] == [
        "pseudo.pseudo_logbook_faction_mercenaries",
        "pseudo.pseudo_logbook_faction_druids",
    ]
    assert [row.enabled for row in factions] == [True, False]


def test_flask_hybrid_cluster_and_special_area_rules():
    flask = ParsedItem(
        item_class="Utility Flasks", rarity="Magic", name="Test", base_type="Granite Flask",
        category="flask", item_level=84,
        modifiers=(ItemModifier(
            "20% increased Charge Recovery", (20,), ref="#% increased Charge Recovery",
            stat_id="explicit.stat_3196823591",
        ),),
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(flask)
    hybrid = next(row for row in filters if row.kind == "flask hybrid")
    assert hybrid.group_type == "not" and hybrid.enabled
    assert hybrid.text == "効果減少を含む複合Modを除外"

    reduced_hybrid = parse_item_text("""アイテムクラス: ユーティリティフラスコ
レアリティ: マジック
割り当てられた ダイヤモンドフラスコ
--------
アイテムレベル: 85
--------
{ プレフィックスモッド「割り当てられた」 (ティア: 2) }
チャージ回復量が60(55-60)%増加する
効果が25%減少する
""")
    reduced_filters = resolve_trade_stat_filters(reduced_hybrid)
    reduced_effect = next(
        row for row in reduced_filters
        if row.stat_id == "explicit.stat_2448920197"
    )
    assert reduced_effect.inverted and reduced_effect.enabled
    assert not any(row.kind == "flask hybrid" for row in reduced_filters)
    assert unresolved_modifier_warnings(reduced_hybrid, reduced_filters) == ()

    cluster = parse_item_text("""Item Class: Cluster Jewels
Rarity: Rare
Test
Large Cluster Jewel
--------
Item Level: 72
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(cluster)
    level = next(row for row in filters if row.stat_id == "property.item_level")
    assert (level.min_value, level.max_value, level.enabled) == (68, 74, True)

    chronicle = parse_item_text("""アイテムクラス: インカージョンアイテム
レアリティ: ノーマル
アトゾアトルの年代記
--------
エリアレベル: 79
--------
アイテムレベル: 1
""")
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        filters = resolve_trade_stat_filters(chronicle)
    assert next(row for row in filters if row.stat_id == "property.area_level").min_value == 78


def test_atzoatl_room_rules_apply_value_classes_and_preserve_open_state():
    def room(stat_id, ref, option=1):
        return TradeStatFilter(
            stat_id, ref, None, "pseudo", True,
            ref=ref, option_value=option,
        )

    area = TradeStatFilter(
        "property.area_level", "エリアレベル", 78, "special", True,
    )
    rows = _apply_atzoatl_room_rules([
        area,
        room("pseudo.pseudo_temple_banquet_hall", "Has Room: Banquet Hall"),
        room("pseudo.pseudo_temple_corruption_room_1", "Has Room: Corruption Chamber (Tier 1)"),
        room("pseudo.pseudo_temple_corruption_room_3", "Has Room: Locus of Corruption (Tier 3)"),
        room("pseudo.pseudo_temple_queens_chambers_3", "Has Room: Cradle of Creation (Tier 3)"),
        room("pseudo.pseudo_temple_currency_vault_3", "Has Room: Wealth of the Vaal (Tier 3)"),
        room("pseudo.pseudo_temple_cartography_room_3", "Has Room: Atlas of Worlds (Tier 3)"),
        room("pseudo.pseudo_temple_currency_vault_2", "Has Room: Treasury (Tier 2)"),
        room("pseudo.pseudo_temple_currency_vault_1", "Has Room: Vault (Tier 1)"),
        room("pseudo.pseudo_temple_storm_room_3", "Has Room: Storm of Corruption (Tier 3)"),
    ])
    by_ref = {row.ref: row for row in rows if row.ref}

    assert area in rows
    assert "Has Room: Banquet Hall" not in by_ref
    assert "Has Room: Corruption Chamber (Tier 1)" not in by_ref
    assert by_ref["Has Room: Locus of Corruption (Tier 3)"].enabled
    assert by_ref["Has Room: Cradle of Creation (Tier 3)"].enabled
    assert by_ref["Has Room: Wealth of the Vaal (Tier 3)"].enabled
    assert by_ref["Has Room: Atlas of Worlds (Tier 3)"].enabled
    assert not by_ref["Has Room: Treasury (Tier 2)"].enabled
    assert not by_ref["Has Room: Vault (Tier 1)"].enabled
    assert not by_ref["Has Room: Storm of Corruption (Tier 3)"].enabled
    assert all(row.option_value == 1 for row in by_ref.values())
    assert not by_ref["Has Room: Treasury (Tier 2)"].hidden_reason
    assert by_ref["Has Room: Vault (Tier 1)"].hidden_reason
    assert by_ref["Has Room: Storm of Corruption (Tier 3)"].hidden_reason

    current_api_room = TradeStatFilter(
        "pseudo.pseudo_temple_corruption_room_3",
        "腐敗の根源 (ティア3)", None, "pseudo", True,
        option_value=1,
    )
    [current_api_room] = _apply_atzoatl_room_rules([current_api_room])
    assert current_api_room.enabled
    assert current_api_room.option_value == 1
    assert current_api_room.selection_reason == "Atzoatlの主要部屋"


def test_current_japanese_atzoatl_chronicle_resolves_rooms_and_area_level():
    chronicle = parse_item_text("""アイテムクラス: その他マップアイテム
レアリティ: カレンシー
アッツォアトルの歴史書
--------
エリアレベル: 76
--------
開放された部屋:
生贄の間 (ティア1)
毒性の木立 (ティア3)
王者の広間 (ティア3)
宝石細工師の工房 (ティア1)
鎧工房 (ティア1)
強化の祭壇 (ティア1)
廊下
罠の工房 (ティア1)
王家の鍛造場 (ティア2)
工房 (ティア1)
控えの間
アッツォアトルの頂点
塞がれた部屋:
強化の祭壇 (ティア1)
--------
右クリックでアッツォアトル寺院を見ることができます。
""")
    entries = (
        {"id": "pseudo.pseudo_temple_sacrifice_room_1", "type": "pseudo",
         "text": "次の部屋を持つ : 生贄の間 (ティア1)"},
        {"id": "pseudo.pseudo_temple_poison_room_3", "type": "pseudo",
         "text": "次の部屋を持つ : 毒性の木立 (ティア3)"},
        {"id": "pseudo.pseudo_temple_weapon_room_3", "type": "pseudo",
         "text": "次の部屋を持つ : 王者の広間 (ティア3)"},
        {"id": "pseudo.pseudo_temple_gem_room_1", "type": "pseudo",
         "text": "次の部屋を持つ : 宝石細工師の工房 (ティア1)"},
        {"id": "pseudo.pseudo_temple_armour_room_1", "type": "pseudo",
         "text": "次の部屋を持つ : 鎧工房 (ティア1)"},
        {"id": "pseudo.pseudo_temple_empowering_room_1", "type": "pseudo",
         "text": "次の部屋を持つ : 強化の祭壇 (ティア1)"},
        {"id": "pseudo.pseudo_temple_passageways", "type": "pseudo",
         "text": "次の部屋を持つ : 廊下"},
        {"id": "pseudo.pseudo_temple_trap_room_1", "type": "pseudo",
         "text": "次の部屋を持つ : 罠の工房 (ティア1)"},
        {"id": "pseudo.pseudo_temple_boss_fire_2", "type": "pseudo",
         "text": "次の部屋を持つ : オムニテクト鍛造場 (ティア2)"},
        {"id": "pseudo.pseudo_temple_workshop_1", "type": "pseudo",
         "text": "次の部屋を持つ : 工房 (ティア1)"},
        {"id": "pseudo.pseudo_temple_antechamber", "type": "pseudo",
         "text": "次の部屋を持つ : 控えの間"},
        {"id": "pseudo.pseudo_temple_apex", "type": "pseudo",
         "text": "次の部屋を持つ : アッツォアトルの頂点"},
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(chronicle)

    area = next(row for row in filters if row.stat_id == "property.area_level")
    assert (area.min_value, area.enabled) == (75, True)
    rooms = {
        row.stat_id: row for row in filters
        if row.stat_id.startswith("pseudo.pseudo_temple_")
    }
    assert set(rooms) == {
        "pseudo.pseudo_temple_poison_room_3",
        "pseudo.pseudo_temple_weapon_room_3",
        "pseudo.pseudo_temple_apex",
    }
    assert all(row.option_value == 1 for row in rooms.values())
    assert rooms["pseudo.pseudo_temple_poison_room_3"].hidden_reason
    assert rooms["pseudo.pseudo_temple_weapon_room_3"].hidden_reason
    assert not rooms["pseudo.pseudo_temple_apex"].hidden_reason
    assert {
        row.stat_id for row in rooms.values() if row.enabled
    } == {"pseudo.pseudo_temple_apex"}

    query = build_search_query(
        chronicle, "Chronicle of Atzoatl", tuple(filters),
    )["query"]
    sent_rooms = {
        row["id"]: row["value"]
        for group in query["stats"]
        for row in group["filters"]
        if row["id"].startswith("pseudo.pseudo_temple_")
    }
    assert set(sent_rooms) == {"pseudo.pseudo_temple_apex"}
    assert all(value == {"option": 1} for value in sent_rooms.values())

    poison_only = tuple(
        replace(row, enabled=row.stat_id == "pseudo.pseudo_temple_poison_room_3")
        if row.stat_id.startswith("pseudo.pseudo_temple_") else row
        for row in filters
    )
    poison_query = build_search_query(
        chronicle, "Chronicle of Atzoatl", poison_only,
    )["query"]
    sent_poison = [
        row
        for group in poison_query["stats"]
        for row in group["filters"]
        if row["id"].startswith("pseudo.pseudo_temple_")
    ]
    assert sent_poison == [{
        "id": "pseudo.pseudo_temple_poison_room_3",
        "value": {"option": 1},
    }]


def test_english_atzoatl_open_apex_keeps_official_trade_option():
    chronicle = parse_item_text("""Item Class: Misc Map Items
Rarity: Currency
Chronicle of Atzoatl
--------
Area Level: 83
--------
Open Rooms:
Apex of Atzoatl
Obstructed Rooms:
Treasury (Tier 2)
--------
Right click this item to view the Temple of Atzoatl.
""")
    entries = (
        {
            "id": "pseudo.pseudo_temple_apex",
            "type": "pseudo",
            "text": "Has Room: Apex of Atzoatl",
            "option": {"options": [
                {"id": 1, "text": "Open Room"},
                {"id": 2, "text": "Closed Room"},
            ]},
        },
        {
            "id": "pseudo.pseudo_temple_currency_vault_2",
            "type": "pseudo",
            "text": "Has Room: Treasury (Tier 2)",
            "option": {"options": [
                {"id": 1, "text": "Open Room"},
                {"id": 2, "text": "Closed Room"},
            ]},
        },
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(chronicle)

    rooms = {
        row.stat_id: row for row in filters
        if row.stat_id.startswith("pseudo.pseudo_temple_")
    }
    assert set(rooms) == {"pseudo.pseudo_temple_apex"}
    assert rooms["pseudo.pseudo_temple_apex"].enabled
    assert rooms["pseudo.pseudo_temple_apex"].option_value == 1
    assert rooms["pseudo.pseudo_temple_apex"].option_text == "Open Room"

    query = build_search_query(
        chronicle, "Chronicle of Atzoatl", tuple(filters),
    )["query"]
    sent_rooms = [
        row
        for group in query["stats"]
        for row in group["filters"]
        if row["id"].startswith("pseudo.pseudo_temple_")
    ]
    assert sent_rooms == [{
        "id": "pseudo.pseudo_temple_apex",
        "value": {"option": 1},
    }]


def test_atzoatl_open_explosives_keeps_obstructed_apex_searchable():
    chronicle = parse_item_text("""アイテムクラス: その他マップアイテム
レアリティ: カレンシー
アッツォアトルの歴史書
--------
エリアレベル: 83
--------
開放された部屋:
爆発物保管庫 (ティア1)
塞がれた部屋:
アッツォアトルの頂点
--------
右クリックでアッツォアトル寺院を見ることができます。
""")
    entries = (
        {
            "id": "pseudo.pseudo_temple_explosives_room_1",
            "type": "pseudo",
            "text": "次の部屋を持つ : 爆発物保管庫 (ティア1)",
        },
        {
            "id": "pseudo.pseudo_temple_apex",
            "type": "pseudo",
            "text": "次の部屋を持つ : アッツォアトルの頂点",
        },
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(chronicle)

    rooms = [
        row for row in filters
        if row.stat_id.startswith("pseudo.pseudo_temple_")
    ]
    assert len(rooms) == 1
    assert rooms[0].stat_id == "pseudo.pseudo_temple_apex"
    assert rooms[0].enabled
    assert rooms[0].option_value is None

    query = build_search_query(
        chronicle, "Chronicle of Atzoatl", tuple(filters),
    )["query"]
    sent_rooms = [
        row
        for group in query["stats"]
        for row in group["filters"]
        if row["id"].startswith("pseudo.pseudo_temple_")
    ]
    assert sent_rooms == [{
        "id": "pseudo.pseudo_temple_apex",
        "value": {},
    }]


def test_current_japanese_atzoatl_room_aliases_resolve_to_correct_trade_stats():
    aliases = (
        ("創造の揺りかご (ティア1)",
         "pseudo.pseudo_temple_queens_chambers_1", "謁見の間 (ティア1)"),
        ("アノマリー研究ラボ (ティア1)",
         "pseudo.pseudo_temple_breach_room_1", "ブリーチ研究所 (ティア1)"),
        ("創造の揺りかご (ティア2)",
         "pseudo.pseudo_temple_queens_chambers_2", "君主の間 (ティア2)"),
        ("武器庫 (ティア2)",
         "pseudo.pseudo_temple_armour_room_2", "造兵廠 (ティア2)"),
        ("王家の鍛造場 (ティア2)",
         "pseudo.pseudo_temple_boss_fire_2", "オムニテクト鍛造場 (ティア2)"),
        ("大規模動力室 (ティア2)",
         "pseudo.pseudo_temple_boss_lightning_2", "オムニテクト動力室 (ティア2)"),
        ("創造の揺りかご (ティア3)",
         "pseudo.pseudo_temple_queens_chambers_3", "アトジリの玉座 (ティア3)"),
    )
    entries = tuple({
        "id": stat_id,
        "type": "pseudo",
        "text": f"次の部屋を持つ : {trade_name}",
    } for _, stat_id, trade_name in aliases)
    raw_rooms = "\n".join(game_name for game_name, _, _ in aliases)
    chronicle = parse_item_text(f"""アイテムクラス: その他マップアイテム
レアリティ: カレンシー
アッツォアトルの歴史書
--------
エリアレベル: 83
--------
開放された部屋:
{raw_rooms}
--------
右クリックでアッツォアトル寺院を見ることができます。
""")

    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        filters = resolve_trade_stat_filters(chronicle)

    rooms = {
        row.stat_id: row for row in filters
        if row.stat_id.startswith("pseudo.pseudo_temple_")
    }
    assert set(rooms) == {
        "pseudo.pseudo_temple_queens_chambers_1",
        "pseudo.pseudo_temple_queens_chambers_2",
        "pseudo.pseudo_temple_queens_chambers_3",
    }
    assert {
        (row.text, row.stat_id) for row in rooms.values()
    } == {
        (game_name, stat_id) for game_name, stat_id, _ in aliases
        if stat_id in rooms
    }
    assert rooms["pseudo.pseudo_temple_queens_chambers_3"].enabled
    for _, stat_id, _ in aliases:
        if stat_id not in rooms:
            continue
        selected = tuple(
            replace(row, enabled=row.stat_id == stat_id)
            if row.stat_id.startswith("pseudo.pseudo_temple_") else row
            for row in filters
        )
        query = build_search_query(
            chronicle, "Chronicle of Atzoatl", selected,
        )["query"]
        sent_rooms = [
            row
            for group in query["stats"]
            for row in group["filters"]
            if row["id"].startswith("pseudo.pseudo_temple_")
        ]
        assert sent_rooms == [{"id": stat_id, "value": {"option": 1}}]


def test_atzoatl_obstructed_room_requires_open_explosives():
    def room(stat_id, ref, option):
        return TradeStatFilter(
            stat_id, ref, None, "pseudo", True,
            ref=ref, option_value=option,
        )

    rows = _apply_atzoatl_room_rules([
        room(
            "pseudo.pseudo_temple_currency_vault_2",
            "Has Room: Treasury (Tier 2)",
            2,
        ),
    ])
    assert rows == []

    rows = _apply_atzoatl_room_rules([
        room(
            "pseudo.pseudo_temple_explosives_room_1",
            "Has Room: Explosives Room (Tier 1)",
            1,
        ),
        room(
            "pseudo.pseudo_temple_apex",
            "Has Room: Apex of Atzoatl",
            2,
        ),
    ])
    assert len(rows) == 1
    assert rows[0].ref == "Has Room: Apex of Atzoatl"
    assert rows[0].option_value is None
    assert rows[0].enabled is True


@pytest.mark.parametrize(("japanese", "english"), (
    ("オリジネーターの高貴なオーブ", "Originator's Exalted Orb"),
    ("原初の高貴なオーブ", "Primordial Exalted Orb"),
))
def test_new_exalted_orbs_use_exact_trade_identity(japanese, english):
    item = parse_item_text(f"""アイテムクラス: スタック可能カレンシー
レアリティ: カレンシー
{japanese}
--------
スタック数: 1/20
""")

    assert item.category == "currency"
    assert _english_trade_item_type(japanese, "currency") == english
    assert english_trade_identity(item) == (english, None)


def test_cluster_uses_finished_and_base_presets_and_flask_tincture_ilvl_is_disabled():
    cluster = ParsedItem("Cluster Jewels", "Rare", "Test", "Large Cluster Jewel",
                         "cluster_jewel", item_level=84)
    assert not uses_dedicated_exact_preset(cluster)
    assert available_trade_presets(cluster) == (PRESET_FINISHED, PRESET_BASE)
    for category, item_class, base in (
        ("flask", "Utility Flasks", "Granite Flask"),
        ("tincture", "Tinctures", "Prismatic Tincture"),
    ):
        item = ParsedItem(item_class, "Magic", "Test", base, category, item_level=84)
        with patch("src.poetore.trade._trade_stat_entries", return_value=()):
            rows = resolve_trade_stat_filters(item)
        ilvl = next(row for row in rows if row.stat_id == "property.item_level")
        assert ilvl.enabled is False


def test_rare_jewel_mods_start_off_and_magic_affixes_start_on():
    entries = (
        {"id": "explicit.life", "text": "+# to maximum Life", "type": "explicit"},
    )
    modifier = ItemModifier(
        "+20 to maximum Life", (20,), kind="prefix", ref="+# to maximum Life",
        stat_id="explicit.life",
    )
    for rarity, expected in (("Rare", False), ("Magic", True)):
        item = ParsedItem("Jewels", rarity, "Test", "Crimson Jewel", "jewel",
                          modifiers=(modifier,))
        with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
            rows = resolve_trade_stat_filters(item)
        assert next(row for row in rows if row.stat_id == "explicit.life").enabled is expected


def test_exact_map_starts_with_tier_and_only_t1_t2_explicit_mods_on():
    item = ParsedItem(
        "Maps", "Rare", "Test", "Cemetery Map", "map",
        properties={"Map Tier": "16", "Item Quantity": "+100%"},
        modifiers=(
            ItemModifier(
                "T1 Map Mod", (100,), kind="prefix", tier=1,
                stat_id="explicit.map_t1",
            ),
            ItemModifier(
                "T2 Map Mod", (80,), kind="suffix", tier=2,
                stat_id="explicit.map_t2",
            ),
            ItemModifier(
                "T3 Map Mod", (60,), kind="explicit", tier=3,
                stat_id="explicit.map_t3",
            ),
        ),
    )
    entries = tuple(
        {"id": f"explicit.map_t{tier}", "text": f"T{tier} Map Mod", "type": "explicit"}
        for tier in (1, 2, 3)
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        rows = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in rows}
    assert by_id["property.map_tier"].enabled is True
    assert by_id["property.map_quantity"].enabled is True
    assert by_id["explicit.map_t1"].enabled is True
    assert by_id["explicit.map_t2"].enabled is True
    assert by_id["explicit.map_t3"].enabled is False
    query = build_search_query(
        item, "Cemetery Map", rows, preset=PRESET_FINISHED,
    )["query"]
    assert [row["id"] for row in query["stats"][0]["filters"]] == [
        "explicit.map_t1", "explicit.map_t2",
    ]
    map_filters = query["filters"]["map_filters"]["filters"]
    assert map_filters["map_blighted"] == {"option": "false"}
    assert map_filters["map_uberblighted"] == {"option": "false"}


def test_non_corrupted_japanese_map_keeps_value_properties_in_search():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
古臭い名残
マップ (ティア 16)
--------
アイテム数量: +90% (augmented)
アイテムレアリティ: +53% (augmented)
モンスターパックサイズ: +34% (augmented)
--------
アイテムレベル: 85
--------
モンスターレベル：83
--------
{ プレフィックスモッド「双生の」 (ティア: 1) }
エリアには2体のユニークボスがいる — スケールできない値
{ プレフィックスモッド「揺るがぬ」 (ティア: 1) — ライフ }
モンスターのライフが29(25-30)%上昇する
モンスターはスタンを受けることがない — スケールできない値
{ プレフィックスモッド「耐呪の」 (ティア: 1) — キャスター, 呪い }
モンスターはヘックスプルーフを持つ — スケールできない値
{ サフィックスモッド 「停滞の」 (ティア: 1) — ライフ, マナ, 防御, エナジーシールド }
全てのプレイヤーはライフ、マナおよびエナジーシールドを自動回復することができない — スケールできない値
{ サフィックスモッド 「弱体化の」 (ティア: 1) — キャスター, 呪い }
プレイヤーはエンフィーブルの呪いを受ける
(エンフィーブルの呪術の一種で、対象の命中力を10%、ダメージを15%(レアやユニーク相手の場合9%)減少させる。持続時間は8秒)
{ サフィックスモッド 「巨人の」 (ティア: 1) }
モンスターの効果範囲が100%増加する
--------
自身のマップデバイスで使用することでこのティアまたはそれよりティアの低いマップに移動する。マップは一度のみ使用できる。
""")

    rows = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in rows}
    expected = {
        "property.map_quantity": 90.0,
        "property.map_rarity": 53.0,
        "property.map_pack_size": 34.0,
    }
    for stat_id, value in expected.items():
        assert by_id[stat_id].min_value == value
        assert by_id[stat_id].enabled is True

    query = build_search_query(item, item.base_type, rows)["query"]
    map_filters = query["filters"]["map_filters"]["filters"]
    assert map_filters["map_iiq"] == {"min": 90.0}
    assert map_filters["map_iir"] == {"min": 53.0}
    assert map_filters["map_packsize"] == {"min": 34.0}


def test_corrupted_map_value_properties_start_on():
    item = ParsedItem(
        "Maps", "Rare", "Test", "Cemetery Map", "map",
        properties={
            "Map Tier": "16", "Item Quantity": "+100%",
            "Item Rarity": "+55%", "Monster Pack Size": "+32%",
        },
        flags=("corrupted",),
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in rows}
    for stat_id in (
        "property.map_quantity", "property.map_rarity",
        "property.map_pack_size",
    ):
        assert by_id[stat_id].enabled is True


def test_more_drops_map_keeps_value_pseudos_off_by_default():
    item = ParsedItem(
        "Maps", "Rare", "Test", "Cemetery Map", "map",
        properties={
            "Map Tier": "16", "Item Quantity": "+100%",
            "Item Rarity": "+55%", "Monster Pack Size": "+32%",
            "More Scarabs": "150%",
        },
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in rows}
    assert by_id["property.map_quantity"].enabled is True
    assert by_id["property.map_rarity"].enabled is False
    assert by_id["property.map_pack_size"].enabled is True
    assert by_id["pseudo.pseudo_map_more_scarab_drops"].enabled is False


def test_japanese_nightmare_map_new_more_drop_labels_and_mods_resolve():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
黒焦げの覚悟
ナイトメアマップ
--------
アイテム数量: +101% (augmented)
アイテムレアリティ: +63% (augmented)
モンスターパックサイズ: +53% (augmented)
マップ量が上昇: +35% (augmented)
スカラベ量が上昇: +88% (augmented)
--------
アイテムレベル: 85
--------
{ プレフィックスモッド「不安定な」 (ティア: 1) }
レアモンスターはボラタイルコアを持つ
{ サフィックスモッド 「ぬかるみの」 (ティア: 1) }
プレイヤーの防御力が30(30-25)%低下する
(アーマー、回避力、エナジーシールドは標準的な防御力である)
{ サフィックスモッド 「耐久力の」 }
モンスターはヒット時にエンデュランスチャージを1個獲得する
{ サフィックスモッド 「ぬかるみの」 — アタック }
全てのプレイヤーはスペルダメージを抑制して防ぐダメージ割合が-20%される
(抑制したヒットによるダメージとそのヒットが付与した
状態異常によるダメージの40%を防ぐ)
--------
コラプト状態
""")
    rows = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in rows}

    assert by_id["pseudo.pseudo_map_more_map_drops"].min_value == 35
    assert by_id["pseudo.pseudo_map_more_map_drops"].text == "マップ量"
    assert by_id["pseudo.pseudo_map_more_scarab_drops"].min_value == 88
    assert by_id["pseudo.pseudo_map_more_scarab_drops"].text == "スカラベ量"
    assert by_id["property.map_rarity"].enabled is False
    assert by_id["explicit.stat_1706239920"].min_value == 100
    assert by_id["explicit.stat_943960754"].min_value == 30
    assert by_id["explicit.stat_943960754"].inverted is True
    assert by_id["explicit.stat_687813731"].min_value == 100
    assert by_id["explicit.stat_286947568"].min_value == -20
    assert unresolved_modifier_warnings(item, rows) == ()
    query = build_search_query(item, "Nightmare Map", rows)["query"]
    api_rows = {
        row["id"]: row.get("value", {})
        for group in query["stats"] for row in group["filters"]
    }
    assert api_rows["explicit.stat_943960754"] == {"max": -30.0}


def test_japanese_map_new_currency_and_divination_card_drop_labels_resolve():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
苦悩する中核
マップ (ティア 16)
--------
アイテム数量: +80% (augmented)
アイテムレアリティ: +41% (augmented)
モンスターパックサイズ: +26% (augmented)
カレンシー量が上昇: +139% (augmented)
占いカード増加: +50% (augmented)
品質 (占いカード): +20% (augmented)
--------
アイテムレベル: 85
--------
モンスターレベル：83
--------
{ 暗黙モッド }
エリアはオリジネイターのメモリーインフルエンスを受けている
--------
コラプト状態
""")
    rows = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in rows}

    currency = by_id["pseudo.pseudo_map_more_currency_drops"]
    assert currency.text == "カレンシー量"
    assert currency.min_value == 139
    assert currency.enabled is False

    cards = by_id["pseudo.pseudo_map_more_card_drops"]
    assert cards.text == "占いカード量"
    assert cards.min_value == 50
    assert cards.enabled is False

    query = build_search_query(item, item.base_type, rows)["query"]
    api_rows = {
        row["id"]: row.get("value", {})
        for group in query["stats"] for row in group["filters"]
    }
    assert "pseudo.pseudo_map_more_currency_drops" not in api_rows
    assert "pseudo.pseudo_map_more_card_drops" not in api_rows

    selected = tuple(
        replace(row, enabled=True)
        if row.stat_id == "pseudo.pseudo_map_more_currency_drops" else row
        for row in rows
    )
    selected_query = build_search_query(item, item.base_type, selected)["query"]
    selected_rows = {
        row["id"]: row.get("value", {})
        for group in selected_query["stats"] for row in group["filters"]
    }
    assert selected_rows["pseudo.pseudo_map_more_currency_drops"] == {"min": 139.0}


@pytest.mark.parametrize("modifier_count", (8, 9))
def test_corrupted_eight_or_nine_mod_map_enables_modifier_count_pseudo(modifier_count):
    modifiers = tuple(
        ItemModifier(
            f"Map modifier {index}", (index,),
            kind="fractured" if index == 0 else "prefix" if index < 5 else "suffix",
        )
        for index in range(modifier_count)
    )
    item = ParsedItem(
        "Maps", "Rare", "Test", "Cemetery Map", "map",
        properties={"Map Tier": "16", "Item Quantity": "+100%"},
        modifiers=modifiers, flags=("corrupted",),
    )
    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        rows = resolve_trade_stat_filters(item)
    count = next(
        row for row in rows
        if row.stat_id == "pseudo.pseudo_number_of_affix_mods"
    )
    assert count.enabled is True
    assert count.min_value == modifier_count
    assert count.max_value is None
    query = build_search_query(
        item, "Cemetery Map", rows, preset=PRESET_FINISHED,
    )["query"]
    assert query["stats"][0]["filters"] == [{
        "id": "pseudo.pseudo_number_of_affix_mods",
        "value": {"min": float(modifier_count)},
    }]


def test_reworked_map_atlas_drops_threads_and_rare_only_are_searchable():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
穢れた道
マップ (ティア 16)
--------
アトラスドロップ: +113% (augmented)
アイテムレアリティ: +113% (augmented)
モンスターパックサイズ: +43% (augmented)
マップ量が上昇: +35% (augmented)
スレッド量が上昇: +35% (augmented)
--------
アイテムレベル: 85
--------
モンスターレベル：83
--------
{ プレフィックスモッド「保護された」 (ティア: 1) }
モンスターは最大ライフの77(70-80)%を追加最大エナジーシールドとして獲得する
{ プレフィックスモッド「タイタンの」 — ライフ }
ユニークボスのライフが35%増加する
ユニークボスの効果範囲が70%増加する
{ プレフィックスモッド「拡大する」 (ティア: 1) }
モンスターの効果範囲が100%増加する
モンスターは投射物を追加で2個放つ
{ プレフィックスモッド「串刺す」 }
モンスターアタックはヒット時に60%の確率で串刺しを付与する
{ サフィックスモッド 「ぬかるみの」 (ティア: 1) }
プレイヤーの防御力が30(30-25)%低下する
{ サフィックスモッド 「時の鎖の」 — キャスター, 呪い }
プレイヤーはテンポラルチェーンの呪いを受ける
{ レアのみ }
エリアにデリリウムの鏡が出現する — スケールできない値
{ サフィックスモッド 「不正確さの」 }
全てのプレイヤーの命中力が25%低下する
--------
コラプト状態
""")

    rare_only = next(
        modifier for modifier in item.modifiers
        if modifier.text == "エリアにデリリウムの鏡が出現する"
    )
    assert rare_only.kind == "rareonly"
    assert rare_only.stat_id == "explicit.stat_2398157267"
    assert rare_only.generation == "rareonly"

    entries = ({
        "id": "explicit.stat_2398157267",
        "text": "エリアにデリリウムの鏡が出現する",
        "type": "explicit",
    },)
    with patch("src.poetore.trade._trade_stat_entries", return_value=entries):
        rows = resolve_trade_stat_filters(item)
    by_id = {row.stat_id: row for row in rows}
    assert by_id["property.map_bonus"].min_value == 113
    assert by_id["property.map_bonus"].enabled is True
    assert by_id["pseudo.pseudo_map_more_scarab_drops"].text == "スレッド量"
    assert by_id["pseudo.pseudo_map_more_scarab_drops"].min_value == 35
    assert by_id["pseudo.pseudo_map_more_scarab_drops"].enabled is True
    assert by_id["explicit.stat_2398157267"].enabled is True
    count = by_id["pseudo.pseudo_number_of_affix_mods"]
    assert count.enabled is True
    assert count.min_value == 8
    assert count.max_value is None

    query = build_search_query(item, item.base_type, rows)["query"]
    assert query["filters"]["map_filters"]["filters"]["map_bonus"] == {"min": 113.0}
    api_rows = {
        row["id"]: row.get("value", {})
        for group in query["stats"] for row in group["filters"]
    }
    assert api_rows["pseudo.pseudo_map_more_scarab_drops"] == {"min": 35.0}
    assert api_rows["pseudo.pseudo_number_of_affix_mods"] == {"min": 8.0}
    assert "explicit.stat_2398157267" in api_rows


def test_rare_only_header_does_not_misclassify_named_prefix_as_desecrated():
    item = parse_item_text("""アイテムクラス: マップ
レアリティ: レア
夕暮れの長旅
マップ (ティア 16)
--------
アトラスドロップ: +111% (augmented)
--------
アイテムレベル: 85
--------
{ プレフィックスモッド「冒涜的な」 (ティア: 1) — ダメージ, 物理, 混沌 }
モンスターはその物理ダメージの31(31-35)%を追加混沌ダメージとして獲得する
モンスターによるヒット時に衰弱を2秒間付与する
{ レアのみ (ティア: 1) }
エリアにミラージュが出現する
--------
二重コラプト
""")

    prefix = item.modifiers[0]
    assert prefix.kind == "prefix"
    assert prefix.generation is None
    mirage = next(modifier for modifier in item.modifiers if "ミラージュ" in modifier.text)
    assert mirage.kind == "rareonly"
    assert mirage.stat_id == "explicit.stat_2436559047"


def test_twice_corrupted_state_and_normal_corrupted_exclusion_are_distinct():
    base = """アイテムクラス: 靴
レアリティ: レア
勝利の要請
カーナルブーツ
--------
アイテムレベル: 69
--------
{{ コラプト暗黙モッド — ジェム }}
ソケットされたウォークライジェムのレベル +2
--------
{state}
"""
    twice = parse_item_text(base.format(state="二重コラプト"))
    normal = parse_item_text(base.format(state="コラプト状態"))

    assert {"corrupted", "twice_corrupted"}.issubset(twice.flags)
    assert normal.flags == ("corrupted",)
    twice_misc = build_search_query(
        twice, twice.base_type, include_corrupted="only",
    )["query"]["filters"]["misc_filters"]["filters"]
    normal_misc = build_search_query(
        normal, normal.base_type, include_corrupted="only",
    )["query"]["filters"]["misc_filters"]["filters"]
    assert "twice_corrupted" not in twice_misc
    assert normal_misc["twice_corrupted"] == {"option": "false"}


def test_not_catalysed_ring_filter_defaults_on_but_quality_ring_does_not_get_it():
    no_quality = parse_item_text("""アイテムクラス: 指輪
レアリティ: レア
獣の螺層
パウア貝の指輪
--------
装備要求:
レベル: 16
--------
アイテムレベル: 57
--------
{ 暗黙モッド — マナ }
最大マナ +23(20-30)
""")
    catalysed = parse_item_text("""アイテムクラス: 指輪
レアリティ: レア
妖精の螺層
二つ石の指輪
--------
品質 (キャスターモッド): +20% (augmented)
--------
アイテムレベル: 73
""")

    with patch("src.poetore.trade._trade_stat_entries", return_value=()):
        plain_rows = resolve_trade_stat_filters(no_quality)
        quality_rows = resolve_trade_stat_filters(catalysed)
    no_catalyst = next(row for row in plain_rows if row.stat_id == "property.quality")
    assert no_catalyst.text == "未Catalyst"
    assert no_catalyst.enabled is True
    assert no_catalyst.min_value is None
    assert no_catalyst.max_value == 0
    assert not any(row.text == "未Catalyst" for row in quality_rows)

    query = build_search_query(no_quality, no_quality.base_type, plain_rows)["query"]
    assert query["filters"]["misc_filters"]["filters"]["quality"] == {"max": 0}


def test_japanese_elegant_hubris_advanced_copy_uses_exact_caspiro_seed():
    item = parse_item_text("""アイテムクラス: ジュエル
レアリティ: ユニーク
上品な慢心
タイムレスジュエル
--------
アイテムレベル: 80
--------
カスピロの記念コインを18920個鋳造した (カディーロ-ヴィクタリオ)
範囲内のパッシブスキルは永遠なる帝国により征服される
--------
パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。
""")

    rows = resolve_trade_stat_filters(item, trade_name="Elegant Hubris")
    caspiro = next(
        row for row in rows
        if row.stat_id == "explicit.pseudo_timeless_jewel_caspiro"
    )
    assert caspiro.enabled is True
    assert caspiro.min_value == 18920
    assert caspiro.max_value == 18920
    assert unresolved_modifier_warnings(item, rows) == ()

    query = build_search_query(item, "Timeless Jewel", rows)["query"]
    assert {
        "id": "explicit.pseudo_timeless_jewel_caspiro",
        "value": {"min": 18920.0, "max": 18920.0},
    } in query["stats"][0]["filters"]
