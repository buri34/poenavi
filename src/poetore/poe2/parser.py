from __future__ import annotations

from itertools import combinations_with_replacement, product
import re
import unicodedata

from ..models import ItemModifier, ParsedItem
from .metadata import (
    augment_entries,
    resolve_identity,
    resolve_identity_candidates,
    resolve_identity_fragments,
    resolve_stat_group_candidates,
    resolve_stat_line_candidates,
)


_AUGMENT_CATEGORY_BY_CATEGORY = {
    "bow": "Bow", "crossbow": "Crossbow", "spear": "Spear", "flail": "Flail",
    "staff": "Staff", "quarterstaff": "Warstaff", "wand": "Wand",
    "sceptre": "Sceptre", "one_mace": "One Hand Mace", "two_mace": "Two Hand Mace",
    "one_sword": "One Hand Sword", "two_sword": "Two Hand Sword",
    "one_axe": "One Hand Axe", "two_axe": "Two Hand Axe", "dagger": "Dagger",
    "trap": "Trap",
    "focus": "Focus", "buckler": "Buckler", "shield": "Shield",
    "body_armour": "Body Armour", "helmet": "Helmet", "gloves": "Gloves",
    "boots": "Boots", "talisman": "Talisman",
}

_BOND_SUPPORT_STAT_IDS = {
    "rune.stat_2174462855", "rune.stat_2861770798",
}


def identify_installed_augments(
    modifiers: list[ItemModifier], category: str, socket_count: int, *,
    _require_unique_refs: bool = True,
) -> tuple[str, ...]:
    """Return the unique minimum augment composition explaining all Stat lines.

    An empty tuple means no composition could be proven uniquely.  Pricing must
    stay hidden in that case rather than guessing which socketed material was
    used.
    """
    if socket_count <= 0:
        return ()
    augment_category = _AUGMENT_CATEGORY_BY_CATEGORY.get(category)
    if augment_category is None:
        return ()

    observed: dict[str, tuple[float, ...]] = {}
    for modifier in modifiers:
        if (
            modifier.kind != "augment"
            or not modifier.stat_id
            or modifier.stat_id in _BOND_SUPPORT_STAT_IDS
        ):
            continue
        values = tuple(float(value) for value in modifier.values)
        previous = observed.get(modifier.stat_id)
        if previous is None:
            observed[modifier.stat_id] = values
        elif len(previous) == len(values):
            observed[modifier.stat_id] = tuple(
                left + right for left, right in zip(previous, values)
            )
    if not observed:
        return ()

    def effect_value_options(effect: dict) -> tuple[tuple[float, ...], ...]:
        values = tuple(float(value) for value in effect.get("values", ()))
        texts = effect.get("text") or {}
        placeholders = max(str(text).count("#") for text in texts.values())
        if placeholders <= 0 or not values:
            return ((),)
        if placeholders == 1:
            options = {(value,) for value in values}
            options.add((sum(values) / len(values),))
            return tuple(sorted(options))
        return (values[:placeholders],) if len(values) >= placeholders else ()

    candidate_vectors: dict[
        tuple[tuple[str, tuple[float, ...]], ...], set[str]
    ] = {}
    for entry in augment_entries():
        effect_options = []
        for effect in entry.get("effects", ()):
            if augment_category not in (effect.get("categories") or ()):
                continue
            trade_ids = tuple(
                stat_id for stat_id in (effect.get("trade_ids") or ())
                if stat_id in observed
            )
            value_options = effect_value_options(effect)
            options = tuple(product(trade_ids, value_options))
            if not options:
                effect_options = []
                break
            effect_options.append(options)
        if not effect_options:
            continue
        for selected_effects in product(*effect_options):
            vector: dict[str, tuple[float, ...]] = {}
            valid = True
            for stat_id, values in selected_effects:
                previous = vector.get(stat_id)
                if previous is None:
                    vector[stat_id] = values
                elif len(previous) == len(values):
                    vector[stat_id] = tuple(
                        left + right for left, right in zip(previous, values)
                    )
                else:
                    valid = False
                    break
            if valid:
                key = tuple(sorted(vector.items()))
                candidate_vectors.setdefault(key, set()).add(str(entry["ref_name"]))

    candidate_rows = tuple(
        (dict(vector), tuple(sorted(ref_names)))
        for vector, ref_names in candidate_vectors.items()
    )
    candidates = tuple(vector for vector, _ref_names in candidate_rows)
    if not candidates or len(candidates) > 8:
        return ()

    def combination_matches(indexes: tuple[int, ...]) -> bool:
        combined: dict[str, tuple[float, ...]] = {}
        for index in indexes:
            for stat_id, values in candidates[index].items():
                previous = combined.get(stat_id)
                if previous is None:
                    combined[stat_id] = values
                elif len(previous) == len(values):
                    combined[stat_id] = tuple(
                        left + right for left, right in zip(previous, values)
                    )
                else:
                    return False
        if combined.keys() != observed.keys():
            return False
        return all(
            len(combined[stat_id]) == len(values)
            and all(abs(left - right) < 1e-9 for left, right in zip(combined[stat_id], values))
            for stat_id, values in observed.items()
        )

    for count in range(1, min(socket_count, 6) + 1):
        matches: set[tuple[str, ...]] = set()
        for indexes in combinations_with_replacement(range(len(candidates)), count):
            if not combination_matches(indexes):
                continue
            ref_options = [candidate_rows[index][1] for index in indexes]
            for refs in product(*ref_options):
                matches.add(tuple(sorted(refs)))
                if _require_unique_refs and len(matches) > 1:
                    return ()
        if matches:
            return next(iter(matches))
    return ()


def _aggregate_augment_count(
    modifiers: list[ItemModifier], category: str, socket_count: int,
) -> int:
    """Infer the minimum installed augments that exactly explain their Stat lines."""
    return len(identify_installed_augments(
        modifiers, category, socket_count, _require_unique_refs=False,
    ))


class Poe2ItemParseError(ValueError):
    """PoE2コピー文面から最低限のidentityを取得できない場合。"""


_LABELS = {
    "Item Class": "item_class",
    "アイテムクラス": "item_class",
    "Rarity": "rarity",
    "レアリティ": "rarity",
}
_ITEM_LEVEL = re.compile(r"^(?:Item Level|アイテムレベル):\s*(\d+)\s*$")
_UNIDENTIFIED_TIER_LINE = re.compile(
    r"^(?:Unidentified|未鑑定)\s*[（(]\s*(?:Tier|ティア)\s*[:：]?\s*(\d+)\s*[）)]$",
    re.IGNORECASE,
)
_CLASS_CATEGORY = {
    "Currency": "currency",
    "カレンシー": "currency",
    "Omens": "currency", "Omen": "currency", "お告げ": "currency",
    "Life Flasks": "flask", "Life Flask": "flask", "ライフフラスコ": "flask",
    "Mana Flasks": "flask", "Mana Flask": "flask", "マナフラスコ": "flask",
    "Flask": "flask",
    "Map Fragments": "map_fragment", "Map Fragment": "map_fragment",
    "マップフラグメント": "map_fragment",
    "Expedition Logbooks": "expedition_logbook",
    "Expedition Logbook": "expedition_logbook", "エクスペディションログブック": "expedition_logbook",
    "Breachstones": "breachstone", "Breachstone": "breachstone", "ブリーチストーン": "breachstone",
    "Wombgifts": "wombgift", "Wombgift": "wombgift",
    "ウォンブギフト": "wombgift", "母胎ギフト": "wombgift",
    "Uncut Skill Gems": "uncut_gem",
    "スキルジェムの原石": "uncut_gem",
    "Bows": "bow",
    "弓": "bow",
    "Foci": "focus",
    "Focus": "focus",
    "フォーカス": "focus",
    "Crossbows": "crossbow", "クロスボウ": "crossbow",
    "Spears": "spear", "槍": "spear",
    "Flails": "flail", "フレイル": "flail",
    "Staves": "staff", "スタッフ": "staff",
    "Quarterstaves": "quarterstaff", "クォータースタッフ": "quarterstaff",
    "Wands": "wand", "ワンド": "wand",
    "Sceptres": "sceptre", "セプター": "sceptre",
    "One Hand Maces": "one_mace", "片手メイス": "one_mace",
    "Two Hand Maces": "two_mace", "両手メイス": "two_mace",
    "One Hand Swords": "one_sword", "片手剣": "one_sword",
    "Two Hand Swords": "two_sword", "両手剣": "two_sword",
    "One Hand Axes": "one_axe", "片手斧": "one_axe",
    "Two Hand Axes": "two_axe", "両手斧": "two_axe",
    "Daggers": "dagger", "短剣": "dagger",
    "Traps": "trap", "Trap": "trap", "トラップ": "trap",
    "Talismans": "talisman", "Talisman": "talisman", "タリスマン": "talisman",
    "Bucklers": "buckler", "バックラー": "buckler",
    "Shields": "shield", "盾": "shield",
    "Targes": "shield", "Targe": "shield", "タージ": "shield",
    "Crest Shields": "shield", "Crest Shield": "shield",
    "クレストシールド": "shield",
    "Body Armours": "body_armour", "鎧": "body_armour",
    "Helmets": "helmet", "兜": "helmet", "ヘルメット": "helmet",
    "Gloves": "gloves", "手袋": "gloves", "グローブ": "gloves",
    "Boots": "boots", "靴": "boots", "ブーツ": "boots",
    "Quivers": "quiver", "矢筒": "quiver",
    "Rings": "ring", "指輪": "ring",
    "Amulets": "amulet", "アミュレット": "amulet",
    "Belts": "belt", "ベルト": "belt",
    "Coins": "coin", "Coin": "coin", "コイン": "coin",
    "Charms": "charm", "Charm": "charm", "チャーム": "charm",
    "Tablets": "tablet", "Tablet": "tablet", "石板": "tablet", "タブレット": "tablet",
    "Relics": "relic", "Relic": "relic", "レリック": "relic",
    "Jewels": "jewel", "Jewel": "jewel", "ジュエル": "jewel",
    "Baryas": "barya", "Barya": "barya", "バリャ": "barya",
    "Ultimatums": "ultimatum", "Ultimatum": "ultimatum", "アルティメイタム": "ultimatum",
    "Waystones": "waystone", "Waystone": "waystone", "ウェイストーン": "waystone",
    "Runes": "rune", "Rune": "rune", "ルーン": "rune",
    "Soul Cores": "soul_core", "Soul Core": "soul_core", "ソウルコア": "soul_core",
    "Incubators": "currency", "Incubator": "currency", "インキュベーター": "currency",
    "Skill Gems": "gem", "スキルジェム": "gem",
    "Support Gems": "gem", "サポートジェム": "gem",
    "Meta Gems": "gem", "メタジェム": "gem",
    "Bow": "bow", "Crossbow": "crossbow", "Spear": "spear", "Flail": "flail",
    "Staff": "staff", "Warstaff": "quarterstaff", "Wand": "wand", "Sceptre": "sceptre",
    "One Hand Mace": "one_mace", "Two Hand Mace": "two_mace",
    "One Hand Sword": "one_sword", "Two Hand Sword": "two_sword",
    "One Hand Axe": "one_axe", "Two Hand Axe": "two_axe", "Dagger": "dagger",
    "Buckler": "buckler", "Shield": "shield", "Targe": "shield",
    "CrestShield": "shield", "Body Armour": "body_armour",
    "Helmet": "helmet", "Gloves": "gloves", "Boots": "boots", "Quiver": "quiver",
    "Ring": "ring", "Amulet": "amulet", "Belt": "belt", "Focus": "focus",
}
TRADE_CATEGORY_BY_CATEGORY = {
    "currency": "currency",
    "bow": "weapon.bow",
    "focus": "armour.focus",
    "crossbow": "weapon.crossbow", "spear": "weapon.spear", "flail": "weapon.flail",
    "staff": "weapon.staff", "quarterstaff": "weapon.warstaff", "wand": "weapon.wand",
    "sceptre": "weapon.sceptre", "one_mace": "weapon.onemace", "two_mace": "weapon.twomace",
    "one_sword": "weapon.onesword", "two_sword": "weapon.twosword",
    "one_axe": "weapon.oneaxe", "two_axe": "weapon.twoaxe", "dagger": "weapon.dagger",
    "trap": "weapon.trap",
    "buckler": "armour.buckler", "shield": "armour.shield", "body_armour": "armour.chest",
    "helmet": "armour.helmet", "gloves": "armour.gloves", "boots": "armour.boots",
    "quiver": "armour.quiver", "ring": "accessory.ring", "amulet": "accessory.amulet",
    "belt": "accessory.belt",
    "coin": "accessory",
    "charm": "flask.charm",
    "life_flask": "flask.life",
    "mana_flask": "flask.mana",
    "map_fragment": "map.fragment",
    "pinnacle_key": "map.bosskey",
    "vault_key": "map.fragment",
    "expedition_logbook": "map.logbook",
    "breachstone": "map.breachstone",
    "tablet": "map.tablet",
    "relic": "sanctum.relic",
    "jewel": "jewel",
    "barya": "map.barya",
    "ultimatum": "map.ultimatum",
    "waystone": "map.waystone",
    "rune": "currency.rune",
    "soul_core": "currency.soulcore",
    "active_gem": "gem.activegem",
    "support_gem": "gem.supportgem",
    "meta_gem": "gem.metagem",
    "uncut_gem": "currency",
    "talisman": "weapon.talisman",
}
_LOCAL_AFFIX_CATEGORIES = {
    "bow", "focus", "crossbow", "spear", "flail", "staff", "quarterstaff",
    "wand", "sceptre", "one_mace", "two_mace", "one_sword", "two_sword",
    "one_axe", "two_axe", "dagger", "trap", "talisman", "buckler", "shield", "body_armour",
    "helmet", "gloves", "boots", "quiver",
}
_LOCAL_STAT_LINE_KINDS = {
    "explicit", "fractured", "crafted", "desecrated", "enchant", "implicit",
    "augment",
}
_WEAPON_LOCAL_AFFIX_CATEGORIES = {
    "bow", "crossbow", "spear", "flail", "staff", "quarterstaff", "wand",
    "sceptre", "one_mace", "two_mace", "one_sword", "two_sword", "one_axe",
    "two_axe", "dagger", "trap", "talisman",
}
_ARMOUR_LOCAL_AFFIX_CATEGORIES = {
    "focus", "buckler", "shield", "body_armour", "helmet", "gloves", "boots",
    "quiver",
}
_LOCAL_DEFENCE_TERMS = (
    "Armour", "Evasion Rating", "Energy Shield", "Runic Ward",
)
_RARITIES = {
    "Currency": "currency",
    "カレンシー": "currency",
    "Rare": "rare",
    "レア": "rare",
    "Unique": "unique",
    "ユニーク": "unique",
    "Normal": "normal",
    "ノーマル": "normal",
    "Magic": "magic",
    "マジック": "magic",
    "Gem": "gem",
    "ジェム": "gem",
}
_PROPERTY_LABELS = {
    "Quality", "品質", "Armour", "アーマー", "Evasion Rating", "回避力",
    "Energy Shield", "エナジーシールド", "Spirit", "スピリット", "Block Chance", "ブロック率",
    "Physical Damage", "物理ダメージ", "Elemental Damage", "元素ダメージ",
    "Attacks per Second", "秒間アタック回数", "Critical Hit Chance", "クリティカルヒット率",
    "Reload Time", "リロード時間", "Requires", "要求値", "Sockets", "ソケット",
    "Requirements", "装備条件",
    "Runic Ward", "ルーンワード", "Deflection Rating", "受け流し力",
    "Waystone Tier", "ウェイストーンティア", "Revives Available", "復活が利用可能",
    "Item Rarity", "アイテムレアリティ",
    "Monster Pack Size", "モンスターパックサイズ", "Pack Size", "パックサイズ",
    "Waystone Drop Chance", "ウェイストーンドロップ確率", "ウェイストーンドロップ率",
    "Magic Monsters", "モンスターエフェクティブ",
    "Rare Monsters", "モンスターレアリティ", "Area Level", "エリアレベル",
    "Unidentified Tier", "未鑑定ティア",
    "Number of Trials", "試練数", "Radius", "半径",
    "Uses Remaining", "残り使用回数", "使用回数残り",
}

_ULTIMATUM_HINT_LINES = {
    "Victorious": "Victorious", "勝利": "Victorious", "勝利の": "Victorious",
    "Cowardly": "Cowardly", "卑怯者": "Cowardly", "臆病者": "Cowardly", "臆病者の": "Cowardly",
    "Deadly": "Deadly", "致死": "Deadly", "致命的": "Deadly", "致命的な": "Deadly",
}

_STATE_LINES = {
    "Corrupted": "corrupted", "Double Corrupted": "corrupted",
    "コラプト状態": "corrupted", "コラプト": "corrupted",
    "ダブルコラプト状態": "corrupted",
    "Mirrored": "mirrored", "ミラー状態": "mirrored", "ミラー化": "mirrored", "ミラー化アイテム": "mirrored",
    "Sanctified": "sanctified", "聖別化": "sanctified", "聖別化アイテム": "sanctified",
    "Desecrated": "desecrated", "冒涜": "desecrated", "冒涜アイテム": "desecrated",
    "Fractured Item": "fractured", "フラクチャーアイテム": "fractured",
}
_DESCRIPTION_PREFIXES = (
    "Can be used in a Map Device", "マップデバイスで使用すると",
)
_GRANTED_SKILL_PROPERTY = re.compile(
    r"^(?:Grants Skill|スキルを付与):\s*"
    r"(?:(?:Level|レベル)\s*\d+\s+)?\S",
    re.IGNORECASE,
)
_GRANTED_SKILL_WITHOUT_LEVEL = (
    re.compile(r"^Grants Skill:\s*(?!Level\b)(.+)$", re.IGNORECASE),
    re.compile(r"^スキルを付与:\s*(?!レベル)(.+)$"),
)

_TABLET_USES = (
    re.compile(r"^(\d+)\s+uses?\s+remaining$", re.IGNORECASE),
    re.compile(r"^残り使用回数\s*(\d+)回$"),
    re.compile(r"^残り使用可能回数\s*(\d+)回$"),
)
_CHARM_DURATION = (
    re.compile(
        r"^Lasts\s+(\d+(?:\.\d+)?)\s*(?:\(augmented\)\s*)?Seconds?$",
        re.IGNORECASE,
    ),
    re.compile(r"^(\d+(?:\.\d+)?)\s*(?:\(augmented\)\s*)?秒間持続$"),
)
_CHARM_CONSUMPTION = (
    re.compile(
        r"^Consumes\s+(\d+)\s*(?:\(augmented\)\s*)?of\s+(\d+)\s+Charges on use$",
        re.IGNORECASE,
    ),
    re.compile(r"^使用時に(\d+)中(\d+)\s*(?:\(augmented\))?チャージを消費$"),
)
_CHARM_CURRENT = (
    re.compile(r"^Currently has\s+(\d+)\s+Charges$", re.IGNORECASE),
    re.compile(r"^現在(\d+)チャージ$"),
)
_CHARM_EFFECT = (
    re.compile(r"^Grants\s+(.+)$", re.IGNORECASE),
    re.compile(r"^(.+)を付与する$"),
)

_FLASK_RECOVERY = (
    re.compile(
        r"^Recovers\s+(?P<amount>\d+(?:\.\d+)?)\s*(?:\(augmented\)\s*)?"
        r"(?:Life|Mana)\s+over\s+(?P<duration>\d+(?:\.\d+)?)\s*"
        r"(?:\(augmented\)\s*)?Seconds?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?P<duration>\d+(?:\.\d+)?)\s*(?:\(augmented\)\s*)?秒間かけて"
        r"(?P<amount>\d+(?:\.\d+)?)\s*(?:\(augmented\)\s*)?"
        r"の(?:ライフ|マナ)を回復$"
    ),
)
_FLASK_CONSUMPTION = (
    re.compile(
        r"^Consumes\s+(\d+)\s*(?:\(augmented\)\s*)?of\s+"
        r"(\d+)\s*(?:\(augmented\)\s*)?Charges on use$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^使用時に(\d+)\s*(?:\(augmented\)\s*)?中"
        r"(\d+)\s*(?:\(augmented\)\s*)?チャージを消費$"
    ),
)
_FLASK_CURRENT = _CHARM_CURRENT
_WOMBGIFT_HIVEBLOOD = (
    re.compile(r"^(\d+)のハイヴブラッドが必要$"),
    re.compile(r"^Requires\s+(\d+)\s+Hiveblood$", re.IGNORECASE),
    re.compile(r"^(\d+)\s+Hiveblood Required$", re.IGNORECASE),
)
_TIMELESS_JEWEL_DESECRATION_USES = (
    re.compile(r"^(\d+)回冒涜できる$"),
)


def _consume_special_property(category: str, line: str, properties: dict[str, str]) -> bool:
    """Consume non-Trade item properties using stable bilingual keys.

    EE2 consumes the whole Charm flask-property section so its duration,
    charge counters and granted effect never reach modifier matching.  Keep
    those useful display values in PoENavi while preserving the same Trade
    behaviour.
    """
    if category == "jewel":
        for pattern in _TIMELESS_JEWEL_DESECRATION_USES:
            match = pattern.fullmatch(line)
            if match:
                properties["冒涜可能回数"] = match.group(1)
                return True
    if category == "tablet":
        for pattern in _TABLET_USES:
            match = pattern.fullmatch(line)
            if match:
                properties["残り使用回数"] = match.group(1)
                return True
    if category in {"life_flask", "mana_flask"}:
        for pattern in _FLASK_RECOVERY:
            match = pattern.fullmatch(line)
            if match:
                properties["回復量"] = match.group("amount")
                properties["回復時間"] = match.group("duration")
                return True
        for pattern in _FLASK_CONSUMPTION:
            match = pattern.fullmatch(line)
            if match:
                if line.startswith("使用時に"):
                    properties["最大チャージ"] = match.group(1)
                    properties["使用チャージ"] = match.group(2)
                else:
                    properties["使用チャージ"] = match.group(1)
                    properties["最大チャージ"] = match.group(2)
                return True
        for pattern in _FLASK_CURRENT:
            match = pattern.fullmatch(line)
            if match:
                properties["現在チャージ"] = match.group(1)
                return True
    if category == "wombgift":
        for pattern in _WOMBGIFT_HIVEBLOOD:
            match = pattern.fullmatch(line)
            if match:
                properties["必要ハイヴブラッド"] = match.group(1)
                return True
    if category != "charm":
        return False
    for pattern in _CHARM_DURATION:
        match = pattern.fullmatch(line)
        if match:
            properties["持続時間"] = match.group(1)
            return True
    for pattern in _CHARM_CONSUMPTION:
        match = pattern.fullmatch(line)
        if match:
            if line.startswith("使用時に"):
                properties["最大チャージ"] = match.group(1)
                properties["使用チャージ"] = match.group(2)
            else:
                properties["使用チャージ"] = match.group(1)
                properties["最大チャージ"] = match.group(2)
            return True
    for pattern in _CHARM_CURRENT:
        match = pattern.fullmatch(line)
        if match:
            properties["現在チャージ"] = match.group(1)
            return True
    for pattern in _CHARM_EFFECT:
        match = pattern.fullmatch(line)
        if match:
            properties["効果"] = match.group(1).strip()
            return True
    return False


def _roll_bounds(text: str) -> tuple[float | None, float | None, int | None]:
    ranges = re.findall(
        r"-?\d+(?:\.\d+)?\s*\(\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*\)",
        text,
    )
    if not ranges:
        return None, None, None
    minimum = sum(float(low) for low, _high in ranges) / len(ranges)
    maximum = sum(float(high) for _low, high in ranges) / len(ranges)
    # Only expose the convenience slider when larger values are unambiguously
    # beneficial. Ambiguous/inverted lines remain editable as normal min/max.
    lowered = text.casefold()
    negative_markers = (
        "reduced", "less", "slower", "減少", "低下", "遅く", "失う", "受ける",
    )
    better = None if any(marker in lowered for marker in negative_markers) else 1
    return minimum, maximum, better


def _mod_kind_from_heading(heading: str, previous: str | None) -> str | None:
    lowered = heading.casefold()
    if "冒涜" in heading or "desecrated" in lowered:
        return "desecrated"
    if "破砕" in heading or "フラクチャー" in heading or "fractured" in lowered:
        return "fractured"
    if "クラフト" in heading or "crafted" in lowered:
        return "crafted"
    # PoE2日本語クライアントは、アノイント等のEnhancement生成元を
    # 詳細コピー上で「エンハンス」と表記する。公式TradeではEnchant種別。
    if "エンチャント" in heading or "エンハンス" in heading or "enchant" in lowered:
        return "enchant"
    if "ルーン" in heading or "rune" in lowered:
        return "augment"
    if "暗黙" in heading or "implicit" in lowered:
        return "implicit"
    if "レリック" in heading or "sanctum" in lowered or "relic" in lowered:
        return "sanctum"
    if any(label in heading for label in ("プレフィックス", "サフィックス", "ユニーク")):
        return "explicit"
    if any(label in lowered for label in ("prefix", "suffix", "unique")):
        return "explicit"
    return previous


def _affix_from_heading(heading: str) -> str | None:
    """Return the Prefix/Suffix provenance exposed by PoE2 detailed copy."""
    lowered = heading.casefold()
    if "プレフィックス" in heading or "prefix" in lowered:
        return "prefix"
    if "サフィックス" in heading or "suffix" in lowered:
        return "suffix"
    return None


_ITEM_USABILITY_WARNING = re.compile(
    r"(?:このアイテムを使用できません。アイテムの効果は無視されます"
    r"|(?:You cannot use|This item cannot be used).*?(?:stats?|effects?).*?ignored)\.?",
    re.IGNORECASE,
)


def _header(text: str) -> tuple[dict[str, str], list[str]]:
    sections = re.split(r"^--------[^\S\n]*$", text.strip(), maxsplit=2, flags=re.MULTILINE)
    labels: dict[str, str] = {}
    identity_lines = []
    warning_seen = False
    for raw in sections[0].splitlines():
        line = raw.strip()
        if not line:
            continue
        key, separator, value = line.partition(":")
        normalized = _LABELS.get(key.strip()) if separator else None
        if normalized:
            labels[normalized] = value.strip()
        elif _ITEM_USABILITY_WARNING.fullmatch(line):
            warning_seen = True
        else:
            identity_lines.append(line)
    if warning_seen and not identity_lines and len(sections) > 1:
        # The game can insert a separator between the warning and the nameplate.
        identity_lines = [
            line for raw in sections[1].splitlines() if (line := raw.strip())
        ]
    return labels, identity_lines


def _identity_matches_category(identity: dict, category: str | None) -> bool:
    if category is None:
        return True
    identity_category = str(identity.get("category", ""))
    mapped = _CLASS_CATEGORY.get(identity_category)
    if mapped == category:
        return True
    ref_name = str(identity.get("ref_name", "")).casefold()
    if category == "waystone":
        return identity_category == "Map" and "waystone" in ref_name
    if category in {"rune", "soul_core"}:
        return identity_category == "SoulCore"
    if category == "tablet":
        return identity_category == "TowerAugment"
    if category == "relic":
        return identity_category == "Relic"
    if category == "charm":
        return identity_category == "Charm"
    if category == "jewel":
        return identity_category == "Jewel"
    if category == "uncut_gem":
        return identity_category == "UncutSkillGem"
    if category == "flask":
        return identity_category == "Flask"
    if category == "wombgift":
        return identity_category == "BrequelFruit"
    if category == "map_fragment":
        return identity_category == "MapFragment"
    if category == "expedition_logbook":
        return identity_category in {"ExpeditionLogbook", "MapFragment"} and "logbook" in ref_name
    if category == "breachstone":
        return identity_category == "Breachstone"
    if category == "barya":
        return identity_category in {"MiscMapItem", "MapFragment"} and "barya" in ref_name
    if category == "ultimatum":
        return identity_category == "MiscMapItem" and "ultimatum" in ref_name
    return False


def _strip_base_display_prefixes(raw_base: str) -> str:
    normalized = raw_base.strip()
    while True:
        stripped = re.sub(
            r"^(?:Superior|Exceptional)\s+", "", normalized,
            count=1, flags=re.IGNORECASE,
        )
        stripped = re.sub(r"^(?:上質な|規格外の)[\s　]*", "", stripped, count=1)
        stripped = stripped.strip()
        if stripped == normalized:
            return normalized
        normalized = stripped


def _base_identity_candidates(
    raw_base: str, category: str | None, rarity: str,
) -> tuple[dict, ...]:
    exact = tuple(
        identity for identity in resolve_identity_candidates(raw_base, "ITEM")
        if _identity_matches_category(identity, category)
    )
    if exact:
        return exact
    # PoE2 includes quality/exceptional labels in the copied display name even
    # though Trade2 identifies the underlying base without those prefixes.
    normalized_base = _strip_base_display_prefixes(raw_base)
    if normalized_base != raw_base.strip():
        normalized = tuple(
            identity
            for identity in resolve_identity_candidates(normalized_base, "ITEM")
            if _identity_matches_category(identity, category)
        )
        if normalized:
            return normalized
    if rarity != "magic":
        return ()
    fragments = tuple(
        identity for identity in resolve_identity_fragments(raw_base, "ITEM")
        if _identity_matches_category(identity, category)
    )
    if not fragments:
        return ()
    comparable = raw_base.strip().casefold()
    lengths = {
        id(identity): max(
            len(str(name)) for name in (identity.get("names") or {}).values()
            if str(name).strip().casefold() in comparable
        )
        for identity in fragments
    }
    longest = max(lengths.values())
    return tuple(identity for identity in fragments if lengths[id(identity)] == longest)


def _resolve_base_identity(
    raw_base: str, category: str | None, rarity: str,
    preferred_ref: str | None = None,
) -> dict | None:
    candidates = _base_identity_candidates(raw_base, category, rarity)
    if preferred_ref:
        preferred = next(
            (row for row in candidates if row.get("ref_name") == preferred_ref), None,
        )
        if preferred is not None:
            return preferred
    return candidates[0] if candidates else None


def _resolve_unique_identity(
    raw_name: str, raw_base: str, category: str | None,
) -> dict | None:
    candidates = resolve_identity_candidates(raw_name, "UNIQUE")
    if not candidates:
        return None
    base_refs = {
        str(row.get("ref_name", ""))
        for row in _base_identity_candidates(raw_base, category, "unique")
    }
    compatible = tuple(
        row for row in candidates if str(row.get("base_ref", "")) in base_refs
    )
    compatible_names = {str(row.get("ref_name", "")) for row in compatible}
    if len(compatible_names) == 1:
        return compatible[0]
    candidate_names = {str(row.get("ref_name", "")) for row in candidates}
    return candidates[0] if len(candidate_names) == 1 else None


_BASE_DEFENCE_PROPERTIES = {
    "ar": ("アーマー", "Armour"),
    "ev": ("回避力", "Evasion Rating"),
    "es": ("エナジーシールド", "Energy Shield"),
    "ward": ("ルーンワード", "Runic Ward", "Ward"),
}
_BASE_DEFENCE_FLAT_REFS = {
    "ar": {"# to Armour"},
    "ev": {"# to Evasion Rating"},
    "es": {"# to maximum Energy Shield"},
    "ward": {"# to maximum Runic Ward", "# to Ward"},
}
_BASE_DEFENCE_INCREASED_REFS = {
    "ar": {
        "#% increased Armour", "#% increased Armour and Energy Shield",
        "#% increased Armour and Evasion", "#% increased Armour, Evasion and Energy Shield",
    },
    "ev": {
        "#% increased Evasion Rating", "#% increased Armour and Evasion",
        "#% increased Evasion and Energy Shield", "#% increased Armour, Evasion and Energy Shield",
    },
    "es": {
        "#% increased Energy Shield", "#% increased Armour and Energy Shield",
        "#% increased Evasion and Energy Shield", "#% increased Armour, Evasion and Energy Shield",
    },
    "ward": {"#% increased Runic Ward", "#% increased Ward"},
}


def _numeric_property(properties: dict[str, str], *labels: str) -> float | None:
    for label in labels:
        value = properties.get(label)
        if value is None:
            continue
        match = re.search(r"[-+]?\d+(?:\.\d+)?", value.replace(",", ""))
        if match:
            return float(match.group())
    return None


def _copied_base_defences(item: ParsedItem) -> dict[str, float]:
    """Undo copied quality/local modifiers for comparison with EE2 base data."""
    quality = _numeric_property(item.properties, "品質", "Quality") or 0.0
    result = {}
    for defence, labels in _BASE_DEFENCE_PROPERTIES.items():
        total = _numeric_property(item.properties, *labels)
        if total is None:
            continue
        flat = increased = 0.0
        for modifier in item.modifiers:
            ref = re.sub(r"\s*\((?:Local|ローカル)\)\s*$", "", modifier.ref or "")
            value = modifier.values[0] if modifier.values else 0.0
            if ref in _BASE_DEFENCE_FLAT_REFS[defence]:
                flat += value
            elif ref in _BASE_DEFENCE_INCREASED_REFS[defence]:
                increased += value
        denominator = (1.0 + quality / 100.0) * (1.0 + increased / 100.0)
        if denominator > 0:
            result[defence] = total / denominator - flat
    return result


def _refine_base_identity(
    raw_base: str, category: str, rarity: str, item: ParsedItem,
    preferred_ref: str | None = None,
) -> dict | None:
    candidates = _base_identity_candidates(raw_base, category, rarity)
    if preferred_ref:
        preferred = [row for row in candidates if row.get("ref_name") == preferred_ref]
        if len(preferred) == 1:
            return preferred[0]
        if preferred:
            candidates = tuple(preferred)
    distinct_refs = {str(row.get("ref_name", "")) for row in candidates}
    if len(distinct_refs) <= 1:
        return candidates[0] if candidates else None

    # Some localized base names collapse multiple English Trade2 identities.
    # When the copied item contains a reviewed base-only Stat (for example
    # Ornate Longsword's Bejewelled implicit), use that exact stable Stat ID
    # instead of guessing from the shared display name.
    copied_stat_ids = {modifier.stat_id for modifier in item.modifiers if modifier.stat_id}
    stat_matches = [
        candidate for candidate in candidates
        if copied_stat_ids.intersection(candidate.get("identity_stat_ids") or ())
    ]
    if len(stat_matches) == 1:
        return stat_matches[0]

    copied = _copied_base_defences(item)
    scored = []
    for candidate in candidates:
        armour = candidate.get("armour") or {}
        differences = []
        for defence, actual in copied.items():
            bounds = armour.get(defence)
            if not bounds:
                continue
            low, high = (float(bounds[0]), float(bounds[-1]))
            differences.append(0.0 if low <= actual <= high else min(abs(actual - low), abs(actual - high)))
        if differences:
            scored.append((max(differences), sum(differences), candidate))
    scored.sort(key=lambda row: (row[0], row[1]))
    if scored and scored[0][0] <= 1.5:
        if len(scored) == 1 or scored[1][:2] != scored[0][:2]:
            return scored[0][2]
    return None


def _is_local_stat_entry(entry: dict) -> bool:
    return bool(re.search(
        r"\s*\((?:Local|ローカル)\)\s*$",
        str((entry.get("text") or {}).get("en", "")),
        flags=re.IGNORECASE,
    ))


def _select_scoped_stat_candidate(candidates, category: str, line_kind: str):
    """Choose Local/Global scope from item domain, then preserve matcher priority."""
    if not candidates:
        return None
    local_candidates = tuple(row for row in candidates if _is_local_stat_entry(row[0]))
    non_local_candidates = tuple(row for row in candidates if not _is_local_stat_entry(row[0]))
    if not local_candidates or not non_local_candidates:
        return candidates[0]

    local_ref = str((local_candidates[0][0].get("text") or {}).get("en", ""))
    if category in _ARMOUR_LOCAL_AFFIX_CATEGORIES:
        prefer_local = any(term in local_ref for term in _LOCAL_DEFENCE_TERMS)
    elif category in _WEAPON_LOCAL_AFFIX_CATEGORIES:
        # The audited crafted accuracy hybrid on weapons uses the non-Local ID,
        # while ordinary weapon accuracy and attack properties remain Local.
        prefer_local = not (line_kind == "crafted" and "Accuracy Rating" in local_ref)
    else:
        prefer_local = False
    return (local_candidates if prefer_local else non_local_candidates)[0]


def _resolve_multiline_stat(
    lines: list[str], start: int, preferred_type: str,
    category: str, *, include_local_variants: bool = False,
):
    block_lines = [lines[start]]
    for end in range(start + 1, len(lines)):
        candidate_line = lines[end]
        if (
            not candidate_line
            or candidate_line == "--------"
            or candidate_line.startswith("{")
            or _consume_special_property(category, candidate_line, {})
        ):
            break
        block_lines.append(candidate_line)
        block_text = "\n".join(block_lines)
        candidates = resolve_stat_line_candidates(
            block_text, preferred_type,
            include_local_variants=include_local_variants,
            item_category=category,
        )
        if candidates:
            return block_text, candidates, end
    return None


def _resolve_level_less_granted_skill(line: str, category: str):
    """Resolve a base-granted skill only when Trade2 publishes one unique ID."""
    synthetic = None
    for index, pattern in enumerate(_GRANTED_SKILL_WITHOUT_LEVEL):
        match = pattern.fullmatch(line)
        if match:
            synthetic = (
                f"Grants Skill: Level 1 {match.group(1)}"
                if index == 0
                else f"スキルを付与: レベル1 {match.group(1)}"
            )
            break
    if synthetic is None:
        return ()
    candidates = resolve_stat_line_candidates(
        synthetic, "skill", item_category=category,
    )
    skill_candidates = tuple(
        (entry, ()) for entry, _values in candidates
        if entry.get("type") == "skill"
    )
    distinct_ids = {str(entry.get("id", "")) for entry, _values in skill_candidates}
    return skill_candidates[:1] if len(distinct_ids) == 1 else ()


def parse_item_text(text: str) -> ParsedItem:
    # Some Windows clipboard paths preserve an invisible marker before the
    # first label.  Meta Gems omit Item Class, so losing that first Rarity
    # label makes only this category impossible to identify.
    # Windows clipboard providers can prepend BOM, zero-width marks, bidi
    # controls, or NUL before the first visible label. Meta Gems omit Item
    # Class, so retaining even one such character on the Rarity line makes
    # this category impossible to identify. Remove only leading whitespace
    # and Unicode control/format characters; item content is left untouched.
    while text and (
        text[0].isspace() or unicodedata.category(text[0]) in {"Cc", "Cf"}
    ):
        text = text[1:]
    labels, identity_lines = _header(text)
    item_class = labels.get("item_class", "")
    raw_rarity = labels.get("rarity", "")
    if not raw_rarity:
        raise Poe2ItemParseError(
            "PoE2 rarity未取得: 先頭区画にRarity/レアリティ行がありません"
        )
    rarity = _RARITIES.get(raw_rarity)
    if rarity is None:
        raise Poe2ItemParseError(f"PoE2 rarity未対応: {raw_rarity}")
    if not identity_lines:
        raise Poe2ItemParseError(
            "PoE2 identity未取得: 先頭区画にアイテム名またはベース名がありません"
        )
    category = _CLASS_CATEGORY.get(item_class)
    unidentified = False
    unidentified_tier = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line in {"Unidentified", "未鑑定"}:
            unidentified = True
            continue
        unidentified_tier_match = _UNIDENTIFIED_TIER_LINE.fullmatch(line)
        if unidentified_tier_match:
            unidentified = True
            unidentified_tier = int(unidentified_tier_match.group(1))
    if not item_class and rarity == "gem" and len(identity_lines) == 1:
        # PoE2 omits Item Class for Meta Gems. EE2 accepts this nameplate shape
        # without inspecting the later tag section. Keep the identity lookup
        # stricter than that shape check: only a GEM identity whose fixed
        # metadata category is MetaSkillGem may enter the special case.
        candidate = resolve_identity(identity_lines[0], "GEM")
        if candidate is None:
            raise Poe2ItemParseError(
                f"PoE2 Meta Gem identity未解決: {identity_lines[0]}"
            )
        candidate_category = str(candidate.get("category", ""))
        if candidate_category != "MetaSkillGem":
            raise Poe2ItemParseError(
                "PoE2 Item Class欠落Gemのidentity種別不一致: "
                f"{identity_lines[0]} / {candidate_category or '不明'}"
            )
        item_class = "Meta Gems"
        category = "gem"
    if not item_class:
        raise Poe2ItemParseError(
            "PoE2 item class未取得: 先頭区画にItem Class/アイテムクラス行がありません"
        )

    raw_base = identity_lines[-1]
    identity_namespace = "GEM" if category == "gem" or rarity == "gem" else "ITEM"
    unique_identity = None
    if rarity == "unique" and not unidentified:
        if len(identity_lines) < 2:
            raise Poe2ItemParseError("PoE2 Unique名がありません")
        unique_identity = _resolve_unique_identity(
            identity_lines[-2], raw_base, category,
        )
        if unique_identity is None:
            raise Poe2ItemParseError(f"PoE2 Unique identity未解決: {identity_lines[-2]}")
    preferred_base_ref = str((unique_identity or {}).get("base_ref", "")) or None
    base_resolution_rarity = "magic" if unidentified else rarity
    base_identity = (
        resolve_identity(raw_base, identity_namespace)
        if identity_namespace != "ITEM"
        else _resolve_base_identity(
            raw_base, category, base_resolution_rarity, preferred_base_ref,
        )
    )
    if base_identity is None:
        raise Poe2ItemParseError(f"PoE2 base identity未解決: {raw_base}")
    base_type = str(base_identity["ref_name"])
    category = category or _CLASS_CATEGORY.get(str(base_identity.get("category", "")))
    identity_category = str(base_identity.get("category", ""))
    if identity_namespace == "GEM":
        category = {
            "Active Skill Gem": "active_gem",
            "Support Skill Gem": "support_gem",
            "MetaSkillGem": "meta_gem",
        }.get(identity_category, category)
    elif identity_category == "UncutSkillGem":
        category = "uncut_gem"
    if category is None and identity_category == "Map" and "waystone" in base_type.casefold():
        category = "waystone"
    if identity_category == "SoulCore":
        identity_text = f"{raw_base} {base_type}".casefold()
        category = "soul_core" if ("soul core" in identity_text or "ソウルコア" in identity_text) else "rune"
    elif identity_category == "TowerAugment":
        category = "tablet"
    elif identity_category == "Relic":
        category = "relic"
    elif identity_category == "Charm":
        category = "charm"
    elif identity_category == "Jewel":
        category = "jewel"
    elif identity_category == "Flask":
        category = "mana_flask" if "mana flask" in base_type.casefold() else "life_flask"
    elif identity_category == "PinnacleKey":
        category = "pinnacle_key"
    elif identity_category == "VaultKey":
        category = "vault_key"
    elif identity_category == "Breachstone":
        category = "breachstone"
    elif identity_category == "ExpeditionLogbook":
        category = "expedition_logbook"
    elif identity_category == "BrequelFruit":
        category = "wombgift"
    elif identity_category in {"MiscMapItem", "MapFragment"}:
        folded_base = base_type.casefold()
        if "logbook" in folded_base:
            category = "expedition_logbook"
        elif "barya" in folded_base:
            category = "barya"
        elif "ultimatum" in folded_base:
            category = "ultimatum"
        else:
            category = "map_fragment"
    if not category:
        raise Poe2ItemParseError(f"PoE2カテゴリ未解決: {item_class} / {base_type}")

    if rarity == "unique" and not unidentified:
        name = str(unique_identity["ref_name"])
    elif rarity == "currency":
        name = base_type
    else:
        name = identity_lines[-2] if len(identity_lines) >= 2 else ""

    item_level = None
    properties = {}
    modifiers = []
    flags = {"unidentified"} if unidentified else set()
    if raw_base.startswith(("Exceptional ", "規格外の ")):
        flags.add("exceptional")
    augment_count = 0
    unrevealed_mod_count = 0
    if base_type.casefold().startswith("runemastered "):
        flags.add("runemastered")
    elif base_type.casefold().startswith("runeforged "):
        flags.add("runeforged")
    current_kind = None
    current_affix = None
    current_tier = None
    current_group = None
    next_group = 0
    section_index = 0
    standalone_augment_sections: set[int] = set()
    normalized_lines = [line.strip().replace("：", ":") for line in text.splitlines()]
    consumed_line_indexes: set[int] = set()
    for line_index, line in enumerate(normalized_lines):
        if line_index in consumed_line_indexes:
            continue
        if line == "--------":
            section_index += 1
            continue
        if line.startswith("{") and line.endswith("}"):
            heading = line.strip("{} ")
            current_kind = _mod_kind_from_heading(heading, current_kind)
            current_affix = _affix_from_heading(heading)
            tier_match = re.search(r"(?:Tier|ティア)\s*:\s*(\d+)", heading, re.IGNORECASE)
            current_tier = int(tier_match.group(1)) if tier_match else None
            current_group = next_group
            next_group += 1
            if current_kind == "augment":
                augment_count += 1
            continue
        state = _STATE_LINES.get(line)
        if state:
            flags.add(state)
            continue
        ultimatum_hint = _ULTIMATUM_HINT_LINES.get(line)
        if ultimatum_hint:
            properties["Ultimatum Hint"] = ultimatum_hint
            continue
        match = _ITEM_LEVEL.match(line.strip())
        if match:
            item_level = int(match.group(1))
            continue
        starts_multiline_stat = False
        if current_kind:
            starts_multiline_stat = _resolve_multiline_stat(
                normalized_lines, line_index, current_kind, category,
            ) is not None
        key, separator, value = line.partition(":")
        if separator and key.strip() in _PROPERTY_LABELS:
            properties[key.strip()] = value.strip()
            continue
        is_granted_skill = _GRANTED_SKILL_PROPERTY.match(line) is not None
        if (
            separator
            and key.strip() not in _LABELS
            and not _ITEM_LEVEL.match(line)
            and not is_granted_skill
            and not starts_multiline_stat
        ):
            properties[key.strip()] = value.strip()
            continue
        if not line or line == "--------" or line in identity_lines:
            continue
        if line.casefold() in {
            "desecrated prefix", "desecrated suffix",
            "冒涜プレフィックス", "冒涜サフィックス",
        }:
            unrevealed_mod_count += 1
            flags.update({"desecrated", "veiled"})
            continue
        if _consume_special_property(category, line, properties):
            continue
        if line.startswith(_DESCRIPTION_PREFIXES):
            continue
        if any(line.startswith(f"{label}:") for label in _LABELS):
            continue
        # EE2 consumes Gem description/effect sections before its modifier
        # parser. Gem trade searches use identity, level, quality and sockets;
        # prose and skill effects are not item modifiers.
        if category in {"active_gem", "support_gem", "meta_gem", "uncut_gem"}:
            continue
        # Currency and normal Map Fragments such as Simulacrum are identity-only
        # exchange items. Their effect/help sections may contain numeric prose
        # (for example "1 new random modifier" or "at least 100% Delirious")
        # but do not contain searchable item modifiers. Any structured
        # properties have already been consumed above.
        if category == "currency" or (
            category == "map_fragment" and rarity == "normal"
        ):
            continue
        standalone_augment = bool(re.search(r"\(rune\)\s*$", line, re.IGNORECASE))
        line_kind = "augment" if standalone_augment else current_kind
        # RelicのPrefix/Suffix見出しは通常装備と同じ形だが、Trade2では
        # 全Modがsanctum名前空間に属する。
        if category == "relic" and line_kind == "explicit":
            line_kind = "sanctum"
        if standalone_augment and current_kind != "augment":
            standalone_augment_sections.add(section_index)
        scoped_affix = (
            category in _LOCAL_AFFIX_CATEGORIES
            and line_kind in _LOCAL_STAT_LINE_KINDS
        )
        # Compact Stat metadata uses `type=augment` for IDs in the `rune.*`
        # namespace. Prefer by metadata type, not by ID namespace; using
        # `rune` here silently fell back to the same-text explicit Stat.
        preferred_stat_type = line_kind
        candidates = resolve_stat_line_candidates(
            line, preferred_stat_type, include_local_variants=scoped_affix,
            item_category=category,
        )
        if not candidates and _GRANTED_SKILL_PROPERTY.match(line):
            candidates = _resolve_level_less_granted_skill(line, category)
        if not candidates and current_kind:
            multiline = _resolve_multiline_stat(
                normalized_lines, line_index, preferred_stat_type, category,
                include_local_variants=scoped_affix,
            )
            if multiline:
                line, candidates, candidate_index = multiline
                consumed_line_indexes.update(
                    range(line_index + 1, candidate_index + 1)
                )
        if base_type == "Overseer Tablet" and preferred_stat_type == "explicit":
            count = next((
                values for entry, values in candidates
                if entry["id"] == "explicit.stat_3240183538" and values
            ), ())
            if count:
                # Trade2 labels this Overseer stat as singular, but indexes
                # the actual rolled count. Preserve it for the base resolver.
                overseer_id = "explicit.stat_3040603554"
                candidates = tuple(row for row in candidates if row[0]["id"] != overseer_id)
                candidates += tuple(
                    (entry, count)
                    for entry, _ in resolve_stat_line_candidates(
                        "Map contains an additional Strongbox", "explicit",
                    )
                    if entry["id"] == overseer_id
                )
        group_resolution = resolve_stat_group_candidates(
            candidates,
            item_category=category,
            identity_category=identity_category,
            rarity=rarity,
            ref_name=name or None,
            modifier_type=preferred_stat_type,
            base_type=base_type or None,
        )
        if group_resolution is None:
            resolved = _select_scoped_stat_candidate(candidates, category, line_kind)
            alternative_stat_ids = ()
        else:
            resolved, alternative_stat_ids = group_resolution
        if resolved:
            entry, values = resolved
            raw_stat_id = str(entry.get("id", ""))
            roll_min, roll_max, better = _roll_bounds(line)
            is_negated_match = bool(values) and all(value <= 0 for value in values) and (
                re.search(r"\breduced\b", line, re.IGNORECASE) is not None
                or re.search(r"\bfewer\b", line, re.IGNORECASE) is not None
                or "減少する" in line or "低下する" in line or "少なくなる" in line
                or "遅く復活する" in line
            )
            if is_negated_match:
                if roll_min is not None and roll_max is not None:
                    roll_min, roll_max = sorted((-roll_min, -roll_max))
                better = -1
            modifiers.append(ItemModifier(
                text=line, values=values, kind=str(entry.get("type", current_kind or "explicit")),
                tier=current_tier, affix=current_affix, group=current_group,
                ref=str((entry.get("text") or {}).get("en", line)),
                stat_id=raw_stat_id, confidence=1.0,
                roll_min=roll_min, roll_max=roll_max, better=better,
                stat_ids=(
                    tuple(dict.fromkeys((raw_stat_id, *alternative_stat_ids)))
                    if alternative_stat_ids else ()
                ),
            ))
            if line_kind in {"augment", "desecrated", "fractured", "crafted", "sanctified"}:
                flags.add(line_kind)
        elif re.search(r"\d", line) and not separator:
            # Keep suspicious numeric lines visible to the user instead of silently dropping them.
            modifiers.append(ItemModifier(text=line, confidence=0.0))
    socket_text = str(properties.get("Sockets") or properties.get("ソケット") or "")
    socket_count = len(re.findall(r"(?<![A-Za-z])S(?![A-Za-z])", socket_text, re.IGNORECASE))
    augment_count += len(standalone_augment_sections)
    augment_count = min(
        socket_count,
        max(augment_count, _aggregate_augment_count(modifiers, category, socket_count)),
    ) if socket_count else augment_count
    item = ParsedItem(
        item_class=item_class,
        rarity=rarity,
        name=name,
        base_type=base_type,
        category=category,
        item_level=item_level,
        properties=properties,
        modifiers=tuple(modifiers),
        flags=tuple(sorted(flags)),
        raw_text=text,
        augment_count=augment_count,
        unrevealed_mod_count=unrevealed_mod_count,
        unidentified_tier=unidentified_tier,
    )
    if identity_namespace == "ITEM":
        refined = _refine_base_identity(
            raw_base, category, base_resolution_rarity, item, preferred_base_ref,
        )
        candidate_refs = {
            str(row.get("ref_name", ""))
            for row in _base_identity_candidates(raw_base, category, base_resolution_rarity)
        }
        if refined is None and len(candidate_refs) > 1:
            raise Poe2ItemParseError(f"PoE2 base identity曖昧: {raw_base}")
        if refined is not None and refined.get("ref_name") != item.base_type:
            item = ParsedItem(**{**item.__dict__, "base_type": str(refined["ref_name"])})
    return item
