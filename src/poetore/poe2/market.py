"""PoE2 Marketの条件指定検索モデル。"""

from __future__ import annotations

from dataclasses import dataclass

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


Number = int | float


@dataclass(frozen=True)
class MarketSearchCriteria:
    """The first Market slice shared by UI and Trade2 payload tests."""

    item_type: str = ""
    status: str = "securable"
    category: str | None = None
    rarity: str | None = None
    item_level_min: Number | None = None
    item_level_max: Number | None = None
    quality_min: Number | None = None
    quality_max: Number | None = None
    pdps_min: Number | None = None
    pdps_max: Number | None = None


def _range_filter(minimum: Number | None, maximum: Number | None) -> dict:
    values = {}
    if minimum is not None:
        values["min"] = minimum
    if maximum is not None:
        values["max"] = maximum
    return values


def build_market_search_payload(criteria: MarketSearchCriteria) -> dict:
    """Build a minimal official Trade2 payload, omitting every blank group."""
    query = {
        "status": {"option": criteria.status},
        "stats": [{"type": "and", "filters": []}],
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

    equipment_filters = {}
    pdps = _range_filter(criteria.pdps_min, criteria.pdps_max)
    if pdps:
        equipment_filters["pdps"] = pdps
    if equipment_filters:
        query["filters"]["equipment_filters"] = {"filters": equipment_filters}

    return {"query": query, "sort": {"price": "asc"}}
