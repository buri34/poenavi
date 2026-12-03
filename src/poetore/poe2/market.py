"""PoE2 Marketの条件指定検索モデル。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from .metadata import stat_entries

# Official Trade2 `/data/filters` Japanese snapshot (2026-08-09), kept in
# `vendor-sources/poe2-trade-api-2026-08-09/filters_ja.json`.
STATUS_OPTIONS = (
    ("インスタントバイアウトおよび対面トレード", "available"),
    ("インスタントバイアウト", "securable"),
    ("対面トレード（リーグにオンライン）", "onlineleague"),
    ("対面トレード（オンライン）", "online"),
    ("指定なし", "any"),
)

CATEGORY_OPTIONS = (
    ("指定なし", None),
    ("いずれかの武器", "weapon"),
    ("いずれかの片手近接武器", "weapon.onemelee"),
    ("素手", "weapon.unarmed"),
    ("鉤爪", "weapon.claw"),
    ("短剣", "weapon.dagger"),
    ("片手剣", "weapon.onesword"),
    ("片手斧", "weapon.oneaxe"),
    ("片手メイス", "weapon.onemace"),
    ("槍", "weapon.spear"),
    ("フレイル", "weapon.flail"),
    ("いずれかの両手近接武器", "weapon.twomelee"),
    ("両手剣", "weapon.twosword"),
    ("両手斧", "weapon.twoaxe"),
    ("両手メイス", "weapon.twomace"),
    ("クォータースタッフ", "weapon.warstaff"),
    ("タリスマン", "weapon.talisman"),
    ("いずれかの遠距離武器", "weapon.ranged"),
    ("弓", "weapon.bow"),
    ("クロスボウ", "weapon.crossbow"),
    ("いずれかのキャスター武器", "weapon.caster"),
    ("ワンド", "weapon.wand"),
    ("セプター", "weapon.sceptre"),
    ("スタッフ", "weapon.staff"),
    ("釣り竿", "weapon.rod"),
    ("いずれかの防具", "armour"),
    ("兜", "armour.helmet"),
    ("鎧", "armour.chest"),
    ("手袋", "armour.gloves"),
    ("靴", "armour.boots"),
    ("矢筒", "armour.quiver"),
    ("盾", "armour.shield"),
    ("フォーカス", "armour.focus"),
    ("バックラー", "armour.buckler"),
    ("いずれかの宝飾品", "accessory"),
    ("アミュレット", "accessory.amulet"),
    ("ベルト", "accessory.belt"),
    ("指輪", "accessory.ring"),
    ("いずれかのジェム", "gem"),
    ("スキルジェム", "gem.activegem"),
    ("サポートジェム", "gem.supportgem"),
    ("メタジェム", "gem.metagem"),
    ("いずれかのジュエル", "jewel"),
    ("いずれかのフラスコ", "flask"),
    ("ライフフラスコ", "flask.life"),
    ("マナフラスコ", "flask.mana"),
    ("チャーム", "flask.charm"),
    ("いずれかのエンドゲームアイテム", "map"),
    ("ウェイストーン", "map.waystone"),
    ("マップフラグメント", "map.fragment"),
    ("ログブック", "map.logbook"),
    ("ブリーチストーン", "map.breachstone"),
    ("バリャ", "map.barya"),
    ("ピナクルキー", "map.bosskey"),
    ("アルティメイタムキー", "map.ultimatum"),
    ("石板", "map.tablet"),
    ("占いカード", "card"),
    ("レリック", "sanctum.relic"),
    ("いずれかのカレンシー", "currency"),
    ("お告げ", "currency.omen"),
    ("いずれかのオーグメント", "currency.socketable"),
    ("ルーン", "currency.rune"),
    ("ソウルコア", "currency.soulcore"),
    ("アイドル", "currency.idol"),
)

RARITY_OPTIONS = (
    ("指定なし", None),
    ("ノーマル", "normal"),
    ("マジック", "magic"),
    ("レア", "rare"),
    ("ユニーク", "unique"),
    ("ユニーク（フォイル）", "uniquefoil"),
    ("いずれかの非ユニーク", "nonunique"),
)

# Current official Trade2 `/api/trade2/data/filters` order, verified from the
# Japanese endpoint on 2026-12-01. The final field was added after the archived
# 2026-08-09 snapshot.
EQUIPMENT_FILTER_OPTIONS = (
    ("damage", "ダメージ", ""),
    ("aps", "1秒あたりのアタック回数", ""),
    ("crit", "クリティカル率", ""),
    ("dps", "1秒あたりのダメージ", ""),
    ("pdps", "物理DPS", ""),
    ("edps", "元素DPS", ""),
    ("reload_time", "リロード時間", ""),
    ("ar", "アーマー", "基礎数値、ローカルModおよび最大品質を含む"),
    ("ev", "回避力", "基礎数値、ローカルModおよび最大品質を含む"),
    ("es", "エナジーシールド", "基礎数値、ローカルModおよび最大品質を含む"),
    ("ward", "ルーンワード", "基礎数値、ローカルModおよび最大品質を含む"),
    ("block", "ブロック", "基礎数値およびローカルModを含む"),
    ("spirit", "スピリット", "基礎数値、ローカルModおよび最大品質を含む"),
    ("rune_sockets", "オーグメント可能ソケット", ""),
    (
        "total_augment_sockets",
        "合計オーグメントソケット",
        "ソケットバウンドオーグメントをはめられているソケットを含む",
    ),
)

REQUIREMENT_FILTER_OPTIONS = (
    ("lvl", "レベル", ""),
    ("str", "筋力", ""),
    ("dex", "器用さ", ""),
    ("int", "知性", ""),
)

ENDGAME_RANGE_FILTER_OPTIONS = (
    ("map_tier", "ウェイストーンティア", ""),
    ("map_packsize", "ウェイストーンパックサイズ", ""),
    ("map_magic_monsters", "モンスターエフェクティブ", ""),
    ("map_iir", "ウェイストーンIIR", "アイテムレアリティ増加（IIR）"),
    ("map_rare_monsters", "モンスターレアリティ", ""),
    ("map_revives", "ウェイストーン復活回数", ""),
    ("map_bonus", "ウェイストーンドロップ率", ""),
    ("map_gold", "ウェイストーンゴールド", ""),
    ("map_experience", "ウェイストーン経験値", ""),
)

ULTIMATUM_HINT_OPTIONS = (
    ("指定なし", None),
    ("勝利の", "Victorious"),
    ("臆病者の", "Cowardly"),
    ("致命的な", "Deadly"),
)

MISC_RANGE_FILTER_OPTIONS = (
    ("gem_level", "ジェムレベル", ""),
    ("gem_sockets", "ジェムソケット", ""),
    ("area_level", "エリアレベル", ""),
    ("stack_size", "スタックサイズ", ""),
    ("sanctum_gold", "バリャの神聖な水", ""),
    ("unidentified_tier", "未鑑定ティア", ""),
)

MISC_OPTION_FILTER_OPTIONS = (
    ("identified", "鑑定済み"),
    ("fractured_item", "フラクチャー"),
    ("corrupted", "コラプト状態"),
    ("sanctified", "聖別化された"),
    ("twice_corrupted", "二重コラプト"),
    ("mutated", "培養済みヴァールユニーク"),
    ("veiled", "未発現"),
    ("desecrated", "冒涜された"),
    ("crafted", "クラフト済み"),
    ("foreseeing", "予見"),
    ("mirrored", "ミラー化"),
)

YES_NO_OPTIONS = (
    ("指定なし", None),
    ("はい", "true"),
    ("いいえ", "false"),
)

INDEXED_OPTIONS = (
    ("いつでも", None),
    ("最大1時間前", "1hour"),
    ("最大3時間前", "3hours"),
    ("最大12時間前", "12hours"),
    ("1日前まで", "1day"),
    ("3日前まで", "3days"),
    ("1週間前まで", "1week"),
    ("2週間前まで", "2weeks"),
    ("1ヶ月前まで", "1month"),
    ("2ヶ月前まで", "2months"),
)

SALE_TYPE_OPTIONS = (
    ("バイアウトまたは固定価格", None),
    ("指定なし", "any"),
    ("メモ付きの価格", "priced_with_info"),
    ("価格提示なし", "unpriced"),
)

PRICE_CURRENCY_OPTIONS = (
    ("高貴なオーブ同等物", None),
    ("高貴なまたは神のオーブ", "exalted_divine"),
    ("増強のオーブ", "aug"),
    ("変成のオーブ", "transmute"),
    ("高貴なオーブ", "exalted"),
    ("王者のオーブ", "regal"),
    ("カオスオーブ", "chaos"),
    ("ヴァールオーブ", "vaal"),
    ("錬金術のオーブ", "alch"),
    ("神のオーブ", "divine"),
    ("消去のオーブ", "annul"),
    ("カランドラの鏡", "mirror"),
)

# Verified against the live Trade2 search endpoint on 2026-12-01.
SORT_OPTIONS = (
    ("価格が安い順", "price", "asc"),
    ("価格が高い順", "price", "desc"),
    ("総DPSが高い順", "dps", "desc"),
    ("物理DPSが高い順", "pdps", "desc"),
    ("元素DPSが高い順", "edps", "desc"),
    ("掲載が新しい順", "indexed", "desc"),
)


Number = int | float


@dataclass(frozen=True)
class MarketRangeFilter:
    filter_id: str
    minimum: Number | None = None
    maximum: Number | None = None


@dataclass(frozen=True)
class MarketOptionFilter:
    filter_id: str
    option: str | None = None


@dataclass(frozen=True)
class MarketStatDefinition:
    stat_id: str
    stat_type: str
    text: str


@dataclass(frozen=True)
class MarketStatFilter:
    stat_id: str
    minimum: Number | None = None
    maximum: Number | None = None
    enabled: bool = True


@dataclass(frozen=True)
class MarketSearchCriteria:
    """Market conditions shared by UI and Trade2 payload tests."""

    item_type: str = ""
    status: str = "securable"
    category: str | None = None
    rarity: str | None = None
    item_level_min: Number | None = None
    item_level_max: Number | None = None
    quality_min: Number | None = None
    quality_max: Number | None = None
    equipment_filters: tuple[MarketRangeFilter, ...] = ()
    requirement_filters: tuple[MarketRangeFilter, ...] = ()
    endgame_range_filters: tuple[MarketRangeFilter, ...] = ()
    ultimatum_hint: str | None = None
    misc_range_filters: tuple[MarketRangeFilter, ...] = ()
    misc_option_filters: tuple[MarketOptionFilter, ...] = ()
    seller_account: str = ""
    collapse_listings: bool = False
    indexed: str | None = None
    sale_type: str | None = None
    gold_fee_min: Number | None = None
    gold_fee_max: Number | None = None
    buyout_price_min: Number | None = None
    buyout_price_max: Number | None = None
    buyout_currency: str | None = None
    stat_filters: tuple[MarketStatFilter, ...] = ()
    sort_key: str = "price"
    sort_direction: str = "asc"


def _range_filter(minimum: Number | None, maximum: Number | None) -> dict:
    values = {}
    if minimum is not None:
        values["min"] = minimum
    if maximum is not None:
        values["max"] = maximum
    return values


def _stat_filter_payload(selected: MarketStatFilter) -> dict:
    row = {"id": selected.stat_id}
    values = _range_filter(selected.minimum, selected.maximum)
    if values:
        row["value"] = values
    return row


@lru_cache(maxsize=1)
def market_stat_definitions() -> tuple[MarketStatDefinition, ...]:
    """Expose the bundled PoE2 catalog without falling back to PoE1 stats."""
    rows = []
    for entry in stat_entries():
        stat_id = str(entry.get("id", "")).strip()
        text = str((entry.get("text") or {}).get("ja", "")).strip()
        if stat_id and text:
            rows.append(MarketStatDefinition(
                stat_id=stat_id,
                stat_type=str(entry.get("type", "")),
                text=text,
            ))
    return tuple(rows)


def search_market_stat_definitions(
    query: str, *, limit: int = 100,
) -> tuple[MarketStatDefinition, ...]:
    """Find PoE2 stats by every whitespace-separated fragment."""
    terms = tuple(part.casefold() for part in query.split() if part)
    if not terms or limit <= 0:
        return ()
    matches = []
    for position, row in enumerate(market_stat_definitions()):
        haystack = f"{row.stat_type} {row.text}".casefold()
        if not all(term in haystack for term in terms):
            continue
        text = row.text.casefold()
        rank = 0 if text.startswith(terms[0]) else 1
        matches.append((rank, position, row))
    matches.sort(key=lambda match: match[:2])
    return tuple(row for _rank, _position, row in matches[:limit])


def build_market_search_payload(criteria: MarketSearchCriteria) -> dict:
    """Build a minimal official Trade2 payload, omitting every blank group."""
    query = {
        "status": {"option": criteria.status},
        "stats": [{
            "type": "and",
            "filters": [
                _stat_filter_payload(selected)
                for selected in criteria.stat_filters
                if selected.enabled and selected.stat_id
            ],
        }],
        "filters": {},
    }
    item_type = criteria.item_type.strip()
    if item_type:
        query["type"] = item_type

    type_filters = {}
    if criteria.category:
        type_filters["category"] = {"option": criteria.category}
    if criteria.rarity:
        type_filters["rarity"] = {"option": criteria.rarity}
    item_level = _range_filter(criteria.item_level_min, criteria.item_level_max)
    if item_level:
        type_filters["ilvl"] = item_level
    quality = _range_filter(criteria.quality_min, criteria.quality_max)
    if quality:
        type_filters["quality"] = quality
    if type_filters:
        query["filters"]["type_filters"] = {"filters": type_filters}

    known_equipment_ids = {row[0] for row in EQUIPMENT_FILTER_OPTIONS}
    equipment_filters = {}
    for selected in criteria.equipment_filters:
        if selected.filter_id not in known_equipment_ids:
            raise ValueError(f"PoE2装備フィルターID未対応: {selected.filter_id}")
        values = _range_filter(selected.minimum, selected.maximum)
        if values:
            equipment_filters[selected.filter_id] = values
    if equipment_filters:
        query["filters"]["equipment_filters"] = {"filters": equipment_filters}

    known_requirement_ids = {row[0] for row in REQUIREMENT_FILTER_OPTIONS}
    requirement_filters = {}
    for selected in criteria.requirement_filters:
        if selected.filter_id not in known_requirement_ids:
            raise ValueError(f"PoE2装備要求フィルターID未対応: {selected.filter_id}")
        values = _range_filter(selected.minimum, selected.maximum)
        if values:
            requirement_filters[selected.filter_id] = values
    if requirement_filters:
        query["filters"]["req_filters"] = {"filters": requirement_filters}

    known_endgame_ids = {row[0] for row in ENDGAME_RANGE_FILTER_OPTIONS}
    endgame_filters = {}
    for selected in criteria.endgame_range_filters:
        if selected.filter_id not in known_endgame_ids:
            raise ValueError(
                f"PoE2エンドゲームフィルターID未対応: {selected.filter_id}"
            )
        values = _range_filter(selected.minimum, selected.maximum)
        if values:
            endgame_filters[selected.filter_id] = values
    known_hints = {value for _label, value in ULTIMATUM_HINT_OPTIONS}
    if criteria.ultimatum_hint not in known_hints:
        raise ValueError(
            f"PoE2アルティメイタムヒント未対応: {criteria.ultimatum_hint}"
        )
    if criteria.ultimatum_hint is not None:
        endgame_filters["ultimatum_hint"] = {"option": criteria.ultimatum_hint}
    if endgame_filters:
        query["filters"]["map_filters"] = {"filters": endgame_filters}

    known_misc_range_ids = {row[0] for row in MISC_RANGE_FILTER_OPTIONS}
    known_misc_option_ids = {row[0] for row in MISC_OPTION_FILTER_OPTIONS}
    misc_filters = {}
    for selected in criteria.misc_range_filters:
        if selected.filter_id not in known_misc_range_ids:
            raise ValueError(f"PoE2その他範囲フィルターID未対応: {selected.filter_id}")
        values = _range_filter(selected.minimum, selected.maximum)
        if values:
            misc_filters[selected.filter_id] = values
    for selected in criteria.misc_option_filters:
        if selected.filter_id not in known_misc_option_ids:
            raise ValueError(f"PoE2その他選択フィルターID未対応: {selected.filter_id}")
        if selected.option is not None:
            misc_filters[selected.filter_id] = {"option": selected.option}
    if misc_filters:
        query["filters"]["misc_filters"] = {"filters": misc_filters}

    trade_filters = {}
    seller_account = criteria.seller_account.strip()
    if seller_account:
        trade_filters["account"] = {"input": seller_account}
    if criteria.collapse_listings:
        trade_filters["collapse"] = {"option": "true"}
    if criteria.indexed is not None:
        trade_filters["indexed"] = {"option": criteria.indexed}
    if criteria.sale_type is not None:
        trade_filters["sale_type"] = {"option": criteria.sale_type}
    fee = _range_filter(criteria.gold_fee_min, criteria.gold_fee_max)
    if fee:
        trade_filters["fee"] = fee
    price = _range_filter(criteria.buyout_price_min, criteria.buyout_price_max)
    if criteria.buyout_currency is not None:
        price["option"] = criteria.buyout_currency
    if price:
        trade_filters["price"] = price
    if trade_filters:
        query["filters"]["trade_filters"] = {"filters": trade_filters}

    result_sort = (criteria.sort_key, criteria.sort_direction)
    known_sorts = {(key, direction) for _label, key, direction in SORT_OPTIONS}
    if result_sort not in known_sorts:
        raise ValueError(
            f"PoE2検索結果の並べ替え未対応: {criteria.sort_key} "
            f"{criteria.sort_direction}"
        )
    return {"query": query, "sort": {criteria.sort_key: criteria.sort_direction}}
