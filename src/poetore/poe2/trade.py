from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import replace
import json
import math
import re
import threading
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

from ..categories import is_equipment_category
from ..models import ParsedItem
from ..performance import record_trade_api_event
from ..trade import (
    LISTED_WITHIN_OPTIONS, PRESET_BASE, PRESET_FINISHED,
    PriceListing, PriceResult, TradeApiError, TradeLeague, TradeSearchCancelled,
    TradeStatFilter, UniqueCandidate, _cached_request_json, _request_json,
    _defence_at_20_quality, _group_price_listings, _property_value,
    listing_item_detail_from_trade_item, physical_dps_at_20_quality,
)
from .metadata import (
    audited_icon_url, augment_entries, explicit_variant_id, resolve_identity,
    resolve_unique_identities_for_base,
)
from .parser import TRADE_CATEGORY_BY_CATEGORY


API_ROOT = "https://www.pathofexile.com/api/trade2"
JP_API_ROOT = "https://jp.pathofexile.com/api/trade2"
USER_AGENT = "PoENavi/poetore-poe2-development (github.com/buri34/poenavi)"
LEAGUES_URL = f"{API_ROOT}/data/leagues?realm=poe2"
ALTERNATE_LEAGUES_URL = f"{API_ROOT}/data/leagues"
FALLBACK_LEAGUES = (
    TradeLeague("Conquerors of Wraeclast"),
    TradeLeague("HC Conquerors of Wraeclast", True),
    TradeLeague("Standard"),
    TradeLeague("Hardcore", True),
)
_BASE_LEAGUE_IDS = {"Standard", "Hardcore"}
_last_known_good_leagues = FALLBACK_LEAGUES
_league_cache_lock = threading.Lock()

# Official Trade2 static-data currency IDs. The names are also the stable keys
# used by the bundled Currency Exchange catalog and poe.ninja fallback.
_TRADE_CURRENCY_NAMES = {
    "wisdom": "Scroll of Wisdom",
    "transmute": "Orb of Transmutation",
    "greater-orb-of-transmutation": "Greater Orb of Transmutation",
    "perfect-orb-of-transmutation": "Perfect Orb of Transmutation",
    "aug": "Orb of Augmentation",
    "greater-orb-of-augmentation": "Greater Orb of Augmentation",
    "perfect-orb-of-augmentation": "Perfect Orb of Augmentation",
    "chance": "Orb of Chance",
    "alch": "Orb of Alchemy",
    "chaos": "Chaos Orb",
    "greater-chaos-orb": "Greater Chaos Orb",
    "perfect-chaos-orb": "Perfect Chaos Orb",
    "vaal": "Vaal Orb",
    "regal": "Regal Orb",
    "greater-regal-orb": "Greater Regal Orb",
    "perfect-regal-orb": "Perfect Regal Orb",
    "exalted": "Exalted Orb",
    "greater-exalted-orb": "Greater Exalted Orb",
    "perfect-exalted-orb": "Perfect Exalted Orb",
    "divine": "Divine Orb",
    "annul": "Orb of Annulment",
    "artificers": "Artificer's Orb",
    "fracturing-orb": "Fracturing Orb",
    "mirror": "Mirror of Kalandra",
    "hinekoras-lock": "Hinekora's Lock",
    "cryptic-key": "Cryptic Key",
    "lesser-jewellers-orb": "Lesser Jeweller's Orb",
    "greater-jewellers-orb": "Greater Jeweller's Orb",
    "perfect-jewellers-orb": "Perfect Jeweller's Orb",
    "scrap": "Armourer's Scrap",
    "whetstone": "Blacksmith's Whetstone",
    "etcher": "Arcanist's Etcher",
    "bauble": "Glassblower's Bauble",
    "gcp": "Gemcutter's Prism",
    "transmutation-shard": "Transmutation Shard",
    "chance-shard": "Chance Shard",
    "regal-shard": "Regal Shard",
    "artificers-shard": "Artificer's Shard",
}


def _trade_search_url(league: str) -> str:
    return f"{API_ROOT}/search/poe2/{quote(str(league), safe='')}"


def _trade_fetch_url(
    listing_ids: str, query_id: str, *, localized: bool = False,
) -> str:
    api_root = JP_API_ROOT if localized else API_ROOT
    return (
        f"{api_root}/fetch/{listing_ids}?query={quote(str(query_id), safe='')}"
        "&realm=poe2"
    )


def _parse_pc_leagues(data: dict) -> tuple[TradeLeague, ...]:
    rows = data.get("result", ())
    leagues = []
    for row in rows:
        league_id = str(row.get("id", "")).strip()
        if not league_id or str(row.get("realm", "poe2")) != "poe2":
            continue
        lowered = league_id.casefold()
        leagues.append(TradeLeague(league_id, "hardcore" in lowered or lowered.startswith("hc ")))
    return tuple(leagues)


def _has_current_league(leagues: tuple[TradeLeague, ...]) -> bool:
    """Reject maintenance responses that expose only permanent leagues."""
    return any(league.id not in _BASE_LEAGUE_IDS for league in leagues)


def available_pc_leagues(*, force_refresh: bool = False) -> tuple[TradeLeague, ...]:
    """Return a complete official PoE2 league list, preserving the last good one."""
    global _last_known_good_leagues

    for url in (LEAGUES_URL, ALTERNATE_LEAGUES_URL):
        try:
            if force_refresh:
                data, _ = _request_json(url)
            else:
                data, _, _ = _cached_request_json(url)
            leagues = _parse_pc_leagues(data)
        except Exception:
            continue
        if not _has_current_league(leagues):
            continue
        with _league_cache_lock:
            _last_known_good_leagues = leagues
        return leagues

    with _league_cache_lock:
        return _last_known_good_leagues or FALLBACK_LEAGUES


def default_pc_league(leagues: tuple[TradeLeague, ...]) -> str:
    for league in leagues:
        if league.id not in {"Standard", "Hardcore"} and not league.hardcore:
            return league.id
    return "Standard"


_STATUS_OPTIONS = {
    "instant": "securable", "available": "available", "online": "online", "offline": "any",
}

_WEAPON_CATEGORIES = {
    "bow", "crossbow", "spear", "flail", "staff", "quarterstaff", "wand",
    "sceptre", "one_mace", "two_mace", "one_sword", "two_sword", "one_axe",
    "two_axe", "dagger", "trap",
}
_PHYSICAL_DPS_DEFAULT_CATEGORIES = {
    "bow", "crossbow", "spear", "flail", "quarterstaff",
    "one_mace", "two_mace", "one_sword", "two_sword", "one_axe", "two_axe",
    "trap",
}
_ARMOUR_CATEGORIES = {
    "focus", "buckler", "shield", "body_armour", "helmet", "gloves", "boots",
}
_TIMELESS_JEWEL_SEED_STAT_PREFIX = "explicit.stat_3418580811|"
_CANNON_BASE_TYPE = "Trarthan Cannon"
_CANNON_IMPLICIT_STAT_ID = "implicit.stat_3663551379"
_SHIELD_TRADE_CATEGORIES = {
    "Targe": "armour.targe",
    "CrestShield": "armour.crestshield",
}


def _uses_awakened_rare_defaults(item: ParsedItem) -> bool:
    trade_category = TRADE_CATEGORY_BY_CATEGORY.get(item.category, "")
    is_equipment = trade_category.startswith(("weapon.", "armour.")) or item.category in {
        "ring", "amulet", "belt",
    }
    return is_equipment and item.rarity.casefold() not in {"unique", "ユニーク"}
_EE2_CATEGORY_BY_CATEGORY = {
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


def trade_stat_value(values: tuple[float, ...]) -> float | None:
    """Return Trade2's scalar value for a parsed stat roll."""
    if not values:
        return None
    if len(values) in {2, 4}:
        return sum(values) / len(values)
    return values[0]


def _modifier_has_variable_roll(modifier) -> bool:
    return (
        modifier.roll_min is not None
        and modifier.roll_max is not None
        and modifier.roll_min != modifier.roll_max
    )


def _trade_filter_row(stat_id: str, min_value=None, max_value=None) -> dict:
    row = {"id": stat_id}
    if min_value is not None or max_value is not None:
        row["value"] = {
            **({"min": min_value} if min_value is not None else {}),
            **({"max": max_value} if max_value is not None else {}),
        }
    return row


def _stat_groups_from_modifiers(modifiers) -> list[dict]:
    direct = []
    groups = [{"type": "and", "filters": direct}]
    for modifier in modifiers:
        if not modifier.stat_id:
            continue
        value = trade_stat_value(modifier.values)
        alternatives = tuple(dict.fromkeys(modifier.stat_ids or (modifier.stat_id,)))
        if len(alternatives) > 1:
            groups.append({
                "type": "count", "value": {"min": 1},
                "filters": [
                    _trade_filter_row(stat_id, value) for stat_id in alternatives
                ],
            })
        else:
            direct.append(_trade_filter_row(modifier.stat_id, value))
    return groups


def _stat_groups_from_filters(filters) -> list[dict]:
    direct = []
    groups = [{"type": "and", "filters": direct}]
    for row in filters:
        if not row.enabled or not row.stat_id or row.stat_id.startswith("property."):
            continue
        if (
            row.stat_id == "pseudo.pseudo_number_of_unrevealed_mods"
            and (row.min_value is None or row.min_value <= 0)
        ):
            continue
        minimum, maximum = row.min_value, row.max_value
        if row.inverted:
            minimum, maximum = (
                -maximum if maximum is not None else None,
                -minimum if minimum is not None else None,
            )
        alternatives = tuple(dict.fromkeys((
            row.stat_id,
            *(
                row.alternative_stat_ids
                if row.kind == "virtual-rune" else row.or_stat_ids
            ),
        )))
        if len(alternatives) > 1 and row.group_type != "not":
            groups.append({
                "type": "count", "value": {"min": 1},
                "filters": [
                    _trade_filter_row(stat_id, minimum, maximum)
                    for stat_id in alternatives
                ],
            })
            continue
        if row.group_type == "not":
            groups.append({
                "type": "not",
                "filters": [
                    _trade_filter_row(stat_id, minimum, maximum)
                    for stat_id in alternatives
                ],
            })
            continue
        direct.append(_trade_filter_row(row.stat_id, minimum, maximum))
    return groups


_MAGEBLOOD_NAMES = {"Mageblood", "メイジブラッド"}
_MAGEBLOOD_LEGACY_STAT_PREFIX = "explicit.stat_264262054|"
_MAGEBLOOD_LEGACY_STAT_IDS = tuple(
    f"{_MAGEBLOOD_LEGACY_STAT_PREFIX}{option}" for option in range(1, 15)
)
_MAGEBLOOD_EASY_DUPLICATE_FILTERS = {
    3: (1, ({"min": 4},)),
    2: (4, ({"min": 1}, {"min": 2}, {"min": 3})),
    1: (7, ({"min": 1}, {"min": 2}, {"max": 2})),
}


def _is_mageblood_legacy_stat(stat_id: str | None) -> bool:
    return bool(stat_id and stat_id.startswith(_MAGEBLOOD_LEGACY_STAT_PREFIX))


def _without_mageblood_legacy_filters(groups: list[dict]) -> list[dict]:
    """Remove Legacy option rows before rebuilding their multiplicity semantics."""
    cleaned = []
    for group in groups:
        filters = [
            row for row in group.get("filters", ())
            if not _is_mageblood_legacy_stat(row.get("id"))
        ]
        if filters or group.get("type") == "and":
            cleaned.append({**group, "filters": filters})
    return cleaned


def _mageblood_stat_groups(
    item: ParsedItem, stat_filters: tuple | None,
) -> list[dict]:
    """Build EE2-compatible count filters for duplicate Mageblood Legacies.

    Trade2 treats repeated identical filters in an ``and`` group as one
    condition. Mageblood therefore needs its four Legacy slots represented as
    distinct known options plus a count group describing duplicate slots.
    """
    if stat_filters is None:
        groups = _stat_groups_from_modifiers(item.modifiers)
        selected_ids = {
            modifier.stat_id for modifier in item.modifiers
            if _is_mageblood_legacy_stat(modifier.stat_id)
        }
    else:
        groups = _stat_groups_from_filters(stat_filters)
        selected_ids = {
            row.stat_id for row in stat_filters
            if row.enabled and _is_mageblood_legacy_stat(row.stat_id)
        }

    legacy_rows = [
        modifier.stat_id for modifier in item.modifiers
        if _is_mageblood_legacy_stat(modifier.stat_id)
    ]
    distinct_ids = tuple(dict.fromkeys(legacy_rows))
    if not legacy_rows:
        return groups

    duplicate_count = len(legacy_rows) - len(distinct_ids)
    known_ids = tuple(stat_id for stat_id in distinct_ids if stat_id in selected_ids)
    known_count = len(known_ids)
    if duplicate_count + known_count > len(legacy_rows):
        raise ValueError("MagebloodのLegacy条件が4枠を超えています。")

    groups = _without_mageblood_legacy_filters(groups)
    direct = groups[0]["filters"]
    if stat_filters is not None and not known_ids:
        # PoENavi has no separate "Duplicates" checkbox. Unchecking every
        # Legacy row must therefore remove both known and multiplicity filters.
        return groups
    if duplicate_count == 0:
        direct.extend(_trade_filter_row(stat_id) for stat_id in known_ids)
        return groups

    if known_count + duplicate_count == len(legacy_rows):
        if duplicate_count == len(legacy_rows) - 1:
            direct.extend(
                _trade_filter_row(stat_id, len(legacy_rows)) for stat_id in known_ids
            )
            return groups
        count_min, ranges = _MAGEBLOOD_EASY_DUPLICATE_FILTERS[duplicate_count]
        direct.extend(_trade_filter_row(stat_id) for stat_id in known_ids)
        groups.append({
            "type": "count",
            "value": {"min": count_min},
            "filters": [
                {"id": stat_id, "value": dict(value_range)}
                for stat_id in known_ids
                for value_range in ranges
            ],
        })
        return groups

    direct.extend(_trade_filter_row(stat_id) for stat_id in known_ids)
    if duplicate_count == 1:
        groups.append({
            "type": "count",
            "value": {"min": 1},
            "filters": [
                _trade_filter_row(stat_id, 2) for stat_id in _MAGEBLOOD_LEGACY_STAT_IDS
            ],
        })
        return groups
    if duplicate_count == 2:
        groups.append({
            "type": "count",
            "value": {"min": 2, "max": 2},
            "filters": [
                _trade_filter_row(stat_id, 1, 3)
                for stat_id in _MAGEBLOOD_LEGACY_STAT_IDS
            ],
        })
        return groups
    raise ValueError(f"未対応のMageblood重複数です: {duplicate_count}")


def _property_float(item: ParsedItem, *names: str) -> float | None:
    wanted = {name.casefold() for name in names}
    for name, raw_value in item.properties.items():
        if name.casefold() not in wanted:
            continue
        match = re.search(r"[+-]?\d+(?:\.\d+)?", str(raw_value).replace(",", ""))
        if match:
            return float(match.group())
    return None


def poe2_elemental_dps(item: ParsedItem) -> float | None:
    """Calculate weapon eDPS from PoE2's per-element copied properties."""
    speed = _property_float(item, "秒間アタック回数", "Attacks per Second")
    if speed is None:
        return None

    properties = {name.casefold(): raw for name, raw in item.properties.items()}
    aggregate = properties.get("元素ダメージ".casefold()) or properties.get(
        "Elemental Damage".casefold()
    )
    if aggregate is not None:
        damage_rows = (aggregate,)
    else:
        damage_rows = tuple(
            raw
            for names in (
                ("火ダメージ", "Fire Damage"),
                ("冷気ダメージ", "Cold Damage"),
                ("雷ダメージ", "Lightning Damage"),
            )
            for raw in (
                next(
                    (properties[name.casefold()] for name in names if name.casefold() in properties),
                    None,
                ),
            )
            if raw is not None
        )

    average_damage = 0.0
    found_range = False
    for raw in damage_rows:
        values = [
            float(value)
            for value in re.findall(r"\d+(?:\.\d+)?", str(raw).replace(",", ""))
        ]
        for index in range(0, len(values) - 1, 2):
            average_damage += (values[index] + values[index + 1]) / 2
            found_range = True
    return average_damage * speed if found_range else None


def poe2_chaos_dps(item: ParsedItem) -> float | None:
    """Calculate weapon chaos DPS from the copied final chaos damage range."""
    speed = _property_float(item, "秒間アタック回数", "Attacks per Second")
    if speed is None:
        return None

    properties = {name.casefold(): raw for name, raw in item.properties.items()}
    damage = properties.get("混沌ダメージ".casefold()) or properties.get(
        "Chaos Damage".casefold()
    )
    if damage is None:
        return None
    values = [
        float(value)
        for value in re.findall(r"\d+(?:\.\d+)?", str(damage).replace(",", ""))
    ]
    if len(values) < 2:
        return None
    average_damage = sum(
        (values[index] + values[index + 1]) / 2
        for index in range(0, len(values) - 1, 2)
    )
    return average_damage * speed


def gem_socket_count(item: ParsedItem) -> int | None:
    """Count PoE2 Gem sockets using EE2's colour-agnostic rule."""
    raw = item.properties.get("Sockets") or item.properties.get("ソケット") or ""
    count = len(re.sub(r"[\s-]", "", str(raw)))
    return count or None


def _augment_socket_count(item: ParsedItem) -> int | None:
    raw = item.properties.get("Sockets") or item.properties.get("ソケット") or ""
    if item.category in {"active_gem", "support_gem", "meta_gem"}:
        return gem_socket_count(item)
    count = len(re.findall(r"(?<![A-Za-z])S(?![A-Za-z])", str(raw), re.IGNORECASE))
    return count or None


def empty_augment_socket_count(item: ParsedItem) -> int:
    """Return a conservative count of sockets that can accept a virtual augment."""
    total = _augment_socket_count(item) or 0
    # PoE2ではCorrupted品にもRune／Soul Coreを挿入できる。
    # EE2と同様にUniqueでは仮挿入UIを出さず、変更不能なMirrored品も対象外にする。
    if total <= 0 or item.rarity == "unique" or "mirrored" in item.flags:
        return 0
    installed = item.augment_count
    return max(0, total - installed)


def augment_socket_edit_counts(item: ParsedItem) -> tuple[tuple[int, str], ...]:
    """Return unambiguous virtual edit modes for augment sockets."""
    total = _augment_socket_count(item) or 0
    if total <= 0 or item.rarity == "unique" or "mirrored" in item.flags:
        return ()
    empty = empty_augment_socket_count(item)
    rows = []
    if empty:
        rows.append((empty, f"空き{empty}個に追加"))
    if item.augment_count:
        rows.append((total, f"全{total}個を置換"))
    return tuple(rows)


def _virtual_augment_effect_family(effect: dict) -> tuple[int, int, str]:
    """Group virtual augments by player-facing effect before rune series.

    Elemental siblings intentionally share one family so fire/cold/lightning
    candidates stay adjacent instead of being scattered by augment name.
    """
    texts = effect.get("text") or {}
    text = f"{texts.get('ja', '')} {texts.get('en', '')}".casefold()
    families = (
        (10, 0, ("アーマー、回避力およびエナジーシールド", "armour, evasion and energy shield")),
        (11, 0, ("ルーンワード", "runic ward")),
        (20, 0, ("最大ライフ", "maximum life")),
        (21, 0, ("最大マナ", "maximum mana")),
        (30, 0, ("火耐性", "fire resistance")),
        (30, 1, ("冷気耐性", "cold resistance")),
        (30, 2, ("雷耐性", "lightning resistance")),
        (30, 3, ("混沌耐性", "chaos resistance")),
        (31, 0, ("全ての元素耐性", "all elemental resistances")),
        (40, 0, ("物理ダメージ", "physical damage")),
        (41, 0, ("火ダメージ", "fire damage")),
        (41, 1, ("冷気ダメージ", "cold damage")),
        (41, 2, ("雷ダメージ", "lightning damage")),
        (41, 3, ("混沌ダメージ", "chaos damage")),
        (50, 0, ("アタックスピード", "attack speed")),
        (50, 1, ("キャストスピード", "cast speed")),
        (60, 0, ("筋力", "strength")),
        (60, 1, ("器用さ", "dexterity")),
        (60, 2, ("知性", "intelligence")),
    )
    for rank, sibling_rank, needles in families:
        if any(needle in text for needle in needles):
            return rank, sibling_rank, ""
    normalized = re.sub(r"[#\d.+%(),—-]+", " ", text)
    return 999, 0, " ".join(normalized.split())


def _virtual_augment_series(ref_name: str) -> str:
    return re.sub(r"^(?:Perfect|Greater|Lesser)\s+", "", ref_name, flags=re.IGNORECASE).casefold()


def _virtual_augment_tier(ref_name: str) -> int:
    lowered = ref_name.casefold()
    if lowered.startswith("perfect "):
        return 4
    if lowered.startswith("greater "):
        return 3
    if lowered.startswith("lesser "):
        return 1
    return 2


def _virtual_augment_sort_key(choice: dict) -> tuple:
    effects = tuple(choice.get("effects") or ())
    primary = effects[0] if effects else {}
    ref_name = str(choice.get("ref_name") or "")
    values = tuple(float(value) for value in primary.get("values") or ())
    strength = trade_stat_value(values) or 0.0
    names = choice.get("names") or {}
    return (
        _virtual_augment_effect_family(primary),
        _virtual_augment_series(ref_name),
        -_virtual_augment_tier(ref_name),
        -strength,
        str(names.get("ja") or names.get("en") or ref_name).casefold(),
    )


def available_virtual_augments(item: ParsedItem) -> tuple[dict, ...]:
    """Return bilingual augment choices applicable to the copied item category."""
    category = _EE2_CATEGORY_BY_CATEGORY.get(item.category)
    if category is None or not augment_socket_edit_counts(item):
        return ()
    choices = []
    for entry in augment_entries():
        effects = tuple(
            effect for effect in entry.get("effects", ())
            if category in (effect.get("categories") or ())
        )
        if effects:
            choices.append({**entry, "effects": effects})
    return tuple(sorted(choices, key=_virtual_augment_sort_key))


def _virtual_augment_effect_text(effect: dict, socket_count: int) -> str:
    texts = effect.get("text") or {}
    text = str(texts.get("ja") or texts.get("en") or "")
    values = iter(float(value) * socket_count for value in effect.get("values") or ())

    def replace_value(match: re.Match[str]) -> str:
        value = next(values, None)
        if value is None:
            return match.group()
        return str(int(value)) if value.is_integer() else f"{value:g}"

    return re.sub(r"#", replace_value, text)


def _virtual_augment_effective_count(choice: dict, requested_count: int) -> int:
    maximum = int(choice.get("max_count") or requested_count)
    return min(requested_count, maximum)


def virtual_augment_choice_label(
    item: ParsedItem, choice: dict, socket_count: int | None = None,
) -> str:
    """Return an effect-first label matching the virtual stats sent to Trade2."""
    requested_count = int(socket_count or empty_augment_socket_count(item))
    socket_count = _virtual_augment_effective_count(choice, requested_count)
    names = choice.get("names") or {}
    name = str(names.get("ja") or names.get("en") or choice.get("ref_name") or "")
    effects = tuple(
        _virtual_augment_effect_text(effect, socket_count)
        for effect in choice.get("effects") or ()
    )
    effect_text = " / ".join(text for text in effects if text)
    if choice.get("max_count") == 1:
        count_text = " / 装着上限1個"
    else:
        count_text = f" ×{socket_count}" if socket_count > 1 else ""
    return f"{effect_text}（{name}{count_text}）" if effect_text else f"{name}{count_text}"


def virtual_augment_filters(
    item: ParsedItem, ref_name: str | None, socket_count: int | None = None,
) -> tuple[TradeStatFilter, ...]:
    """Build disabled-by-default Rune stat rows for one user-selected virtual augment."""
    if not ref_name:
        return ()
    allowed_counts = {count for count, _label in augment_socket_edit_counts(item)}
    selected_count = int(socket_count or empty_augment_socket_count(item))
    choice = next((row for row in available_virtual_augments(item) if row["ref_name"] == ref_name), None)
    if choice is None or selected_count not in allowed_counts:
        return ()
    selected_count = _virtual_augment_effective_count(choice, selected_count)
    rows = []
    for effect in choice["effects"]:
        values = tuple(float(value) * selected_count for value in effect.get("values") or ())
        value = trade_stat_value(values)
        names = choice.get("names") or {}
        text = str((effect.get("text") or {}).get("ja") or (effect.get("text") or {}).get("en") or "")
        trade_ids = tuple(effect.get("trade_ids") or ())
        if trade_ids:
            rows.append(TradeStatFilter(
                str(trade_ids[0]), f"仮想: {names.get('ja') or names.get('en')} — {text}", value,
                "virtual-rune", True, read_value=value, source_texts=(
                    f"ソケット{selected_count}個を仮編集（実アイテムは変更しません）",
                ),
                alternative_stat_ids=tuple(str(stat_id) for stat_id in trade_ids[1:]),
            ))
    return tuple(rows)


def _waystone_tier(item: ParsedItem) -> float | None:
    value = _property_float(item, "Waystone Tier", "ウェイストーンティア", "Map Tier", "マップティア")
    if value is not None:
        return value
    match = re.search(r"(?:Tier|ティア)\s*(\d+)", item.base_type, re.IGNORECASE)
    return float(match.group(1)) if match else None


def _poe2_item_property_filters(item: ParsedItem) -> tuple[TradeStatFilter, ...]:
    """Build EE2-style calculated weapon/armour rows from copied final properties."""
    rows: list[TradeStatFilter] = []
    if item.category in _WEAPON_CATEGORIES:
        pdps = physical_dps_at_20_quality(item) or 0.0
        edps = poe2_elemental_dps(item) or 0.0
        chaos_dps = poe2_chaos_dps(item) or 0.0
        total = pdps + edps + chaos_dps
        # Official Trade has total/physical/elemental DPS filters, but no
        # chaos-only DPS filter. A chaos-bearing weapon therefore uses total
        # DPS even when chaos is its only copied damage range.
        if chaos_dps or (pdps and edps):
            rows.append(TradeStatFilter(
                "property.total_dps", "合計DPS", total, "property", True,
                read_value=total,
            ))
        if pdps:
            rows.append(TradeStatFilter(
                "property.physical_dps", "物理DPS（品質20%換算）", pdps,
                "property", (
                    item.category in _PHYSICAL_DPS_DEFAULT_CATEGORIES
                    and (not (edps or chaos_dps) or pdps / total >= 0.67)
                ), read_value=pdps,
                hidden_reason=(
                    "物理ダメージがDPSの主要なソースではありません"
                    if total and pdps / total < 0.67 else ""
                ),
            ))
        if edps:
            rows.append(TradeStatFilter(
                "property.elemental_dps", "元素DPS", edps, "property",
                not (pdps or chaos_dps) or edps / total >= 0.15, read_value=edps,
                hidden_reason=(
                    "元素ダメージがDPSの主要なソースではありません"
                    if total and edps / total < 0.15 else ""
                ),
            ))
        aps = _property_value(item, "秒間アタック回数", "Attacks per Second")
        if aps is not None:
            rows.append(TradeStatFilter(
                "property.aps", "秒間アタック回数", aps, "property",
                False, read_value=aps, decimal=True,
            ))
        crit = _property_value(item, "クリティカルヒット率", "Critical Hit Chance")
        if crit is not None:
            rows.append(TradeStatFilter(
                "property.crit", "クリティカルヒット率", crit,
                "property", False, read_value=crit, decimal=True,
            ))
    elif item.category in _ARMOUR_CATEGORIES:
        for stat_id, label, defence, names in (
            ("property.armour", "アーマー（品質20%換算）", "ar", ("アーマー", "Armour")),
            ("property.evasion", "回避力（品質20%換算）", "ev", ("回避力", "Evasion Rating")),
            ("property.energy_shield", "エナジーシールド（品質20%換算）", "es", ("エナジーシールド", "Energy Shield")),
            ("property.ward", "ルーンワード（品質20%換算）", "ward", ("ルーンワード", "Runic Ward", "Ward")),
        ):
            value = _property_value(item, *names)
            if value is None:
                continue
            q20 = _defence_at_20_quality(value, item, defence)
            rows.append(TradeStatFilter(
                stat_id, label, q20, "property", True, read_value=q20,
            ))
        block = _property_value(item, "ブロック率", "Block Chance", "Chance to Block")
        if block is not None:
            rows.append(TradeStatFilter(
                "property.block", "ブロック率", block, "property", False,
                read_value=block,
            ))
    return tuple(rows)


_ELEMENTAL_RESISTANCE_TOTAL_ID = "pseudo.pseudo_total_elemental_resistance"
_RESISTANCE_REFS = {
    "#% to All Resistances": (("fire", "cold", "lightning", "chaos"),),
    "#% to all Elemental Resistances": (("fire", "cold", "lightning"),),
    "#% to Fire Resistance": (("fire",),),
    "#% to Cold Resistance": (("cold",),),
    "#% to Lightning Resistance": (("lightning",),),
    "#% to Chaos Resistance": (("chaos",),),
    "#% to Fire and Lightning Resistances": (("fire", "lightning"),),
    "#% to Fire and Cold Resistances": (("fire", "cold"),),
    "#% to Cold and Lightning Resistances": (("cold", "lightning"),),
    "#% to Fire and Chaos Resistances": (("fire", "chaos"),),
    "#% to Cold and Chaos Resistances": (("cold", "chaos"),),
    "#% to Lightning and Chaos Resistances": (("lightning", "chaos"),),
}
_ATTRIBUTE_REFS = {
    "# to all Attributes": ("str", "dex", "int"),
    "# to Strength": ("str",), "# to Dexterity": ("dex",),
    "# to Intelligence": ("int",),
    "# to Strength and Intelligence": ("str", "int"),
    "# to Strength and Dexterity": ("str", "dex"),
    "# to Dexterity and Intelligence": ("dex", "int"),
}


def _poe2_pseudo_filters(item: ParsedItem) -> tuple[tuple[TradeStatFilter, ...], set[str]]:
    """Return useful aggregate pseudos as optional alternatives to direct mods."""
    awakened_defaults = _uses_awakened_rare_defaults(item)
    resistances = {key: 0.0 for key in ("fire", "cold", "lightning", "chaos")}
    attributes = {key: 0.0 for key in ("str", "dex", "int")}
    sources = {key: [] for key in (*resistances, *attributes, "life", "mana")}
    life = mana = 0.0
    direct_life = direct_mana = False
    for modifier in item.modifiers:
        if not modifier.stat_id or not modifier.ref:
            continue
        value = trade_stat_value(modifier.values)
        if value is None:
            continue
        for elements_group in _RESISTANCE_REFS.get(modifier.ref, ()):
            for element in elements_group:
                resistances[element] += value
                sources[element].append(modifier)
        for attribute in _ATTRIBUTE_REFS.get(modifier.ref, ()):
            attributes[attribute] += value
            sources[attribute].append(modifier)
        if modifier.ref == "# to maximum Life":
            life += value
            direct_life = True
            sources["life"].append(modifier)
        elif modifier.ref == "# to maximum Mana":
            mana += value
            direct_mana = True
            sources["mana"].append(modifier)

    rows: list[TradeStatFilter] = []
    replaced: set[str] = set()

    def add(
        stat_id: str, text: str, value: float, enabled: bool, used,
        *, keep_single: bool = False, hidden_reason: str = "",
    ) -> None:
        if not used:
            return
        unique = list(dict.fromkeys(used))
        if (
            not keep_single
            and len(unique) == 1
            and trade_stat_value(unique[0].values) == value
        ):
            return
        if (
            not hidden_reason
            and item.rarity.casefold() in {"unique", "ユニーク"}
            and all(not _modifier_has_variable_roll(mod) for mod in unique)
            and not any(mod.kind == "enchant" for mod in unique)
        ):
            hidden_reason = "可変ロールではありません"
        rows.append(TradeStatFilter(
            stat_id, text, value, "pseudo", enabled and not hidden_reason,
            read_value=value, hidden_reason=hidden_reason,
            source_texts=tuple(mod.text for mod in unique),
        ))
        # Pseudos are optional broader searches. Keep their direct source rows.

    elemental_sources = sources["fire"] + sources["cold"] + sources["lightning"]
    all_elemental_resistance = min(
        resistances["fire"], resistances["cold"], resistances["lightning"]
    )
    add(
        "pseudo.pseudo_total_all_elemental_resistances", "全元素耐性合計",
        all_elemental_resistance, False,
        elemental_sources if all_elemental_resistance else (),
        keep_single=True,
        hidden_reason="元素耐性合計と比べて付加価値が小さい",
    )
    add(
        _ELEMENTAL_RESISTANCE_TOTAL_ID, "元素耐性合計",
        resistances["fire"] + resistances["cold"] + resistances["lightning"],
        awakened_defaults, elemental_sources, keep_single=True,
    )
    for element, stat_id, label in (
        ("fire", "pseudo.pseudo_total_fire_resistance", "火耐性合計"),
        ("cold", "pseudo.pseudo_total_cold_resistance", "冷気耐性合計"),
        ("lightning", "pseudo.pseudo_total_lightning_resistance", "雷耐性合計"),
    ):
        add(
            stat_id, label, resistances[element], False, sources[element],
            keep_single=True,
        )
    individual_resistance_rows = [
        row for row in rows
        if row.stat_id in {
            "pseudo.pseudo_total_fire_resistance",
            "pseudo.pseudo_total_cold_resistance",
            "pseudo.pseudo_total_lightning_resistance",
        }
    ]
    if individual_resistance_rows:
        highest = max(row.read_value or 0.0 for row in individual_resistance_rows)
        maxima = [row for row in individual_resistance_rows if row.read_value == highest]
        rows = [row for row in rows if row not in individual_resistance_rows]
        if len(maxima) == 1:
            rows.append(replace(
                maxima[0], enabled=False,
                hidden_reason="正確な元素耐性で絞ると価格が不当に上昇します",
            ))
    chaos_sources = sources["chaos"]
    chaos_hidden = bool(
        len(dict.fromkeys(chaos_sources)) == 1
        and chaos_sources[0].kind in {"augment", "added_augment"}
    )
    add(
        "pseudo.pseudo_total_chaos_resistance", "混沌耐性合計",
        resistances["chaos"], awakened_defaults, chaos_sources, keep_single=True,
        hidden_reason=(
            "明示ModなしのAugment由来混沌耐性には価値がありません"
            if chaos_hidden else ""
        ),
    )
    all_attribute_sources = tuple(
        mod for mod in item.modifiers if mod.ref == "# to all Attributes"
    )
    add(
        "pseudo.pseudo_total_all_attributes", "全能力値合計",
        sum(trade_stat_value(mod.values) or 0.0 for mod in all_attribute_sources),
        False, all_attribute_sources, keep_single=True,
    )
    has_all_three_attributes = all(sources[key] for key in ("str", "dex", "int"))
    for attribute, stat_id, label in (
        ("str", "pseudo.pseudo_total_strength", "筋力合計"),
        ("dex", "pseudo.pseudo_total_dexterity", "器用さ合計"),
        ("int", "pseudo.pseudo_total_intelligence", "知性合計"),
    ):
        used = sources[attribute]
        direct_ref = {
            "str": "# to Strength", "dex": "# to Dexterity", "int": "# to Intelligence",
        }[attribute]
        if has_all_three_attributes or len(used) != 1 or used[0].ref != direct_ref:
            add(stat_id, label, attributes[attribute], False, used, keep_single=True)
    attribute_rows = [
        row for row in rows
        if row.stat_id in {
            "pseudo.pseudo_total_strength",
            "pseudo.pseudo_total_dexterity",
            "pseudo.pseudo_total_intelligence",
        }
    ]
    if len(attribute_rows) == 3:
        ordered = sorted(attribute_rows, key=lambda row: row.read_value or 0.0, reverse=True)
        all_attributes = next(
            (row for row in rows if row.stat_id == "pseudo.pseudo_total_all_attributes"),
            None,
        )
        if all(row.read_value == ordered[0].read_value for row in ordered) and all_attributes:
            rows = [row for row in rows if row not in attribute_rows]
            attribute_rows = []
        elif all_attributes:
            rows.remove(all_attributes)
        largest = ordered[0].read_value or 0.0
        smallest = ordered[2].read_value or 0.0
        if attribute_rows and largest and smallest / largest < 0.3:
            hidden = ordered[1:] if ordered[1].read_value == smallest else ordered[2:]
            hidden_ids = {id(row) for row in hidden}
            rows = [
                replace(
                    row, enabled=False,
                    hidden_reason="小さい能力値合計を省略",
                ) if id(row) in hidden_ids else row
                for row in rows
            ]
    if direct_life:
        add(
            "pseudo.pseudo_total_life", "最大ライフ合計",
            life + attributes["str"] * 2, awakened_defaults,
            sources["life"] + sources["str"], keep_single=True,
        )
    if direct_mana:
        add(
            "pseudo.pseudo_total_mana", "最大マナ合計",
            mana + attributes["int"] * 2, False,
            sources["mana"] + sources["int"],
        )
    return tuple(rows), replaced


_POE2_PROPERTY_SPECS = (
    ("property.spirit", "スピリット", ("Spirit", "スピリット"), "property", True),
    ("property.runic_ward", "ルーンワード", ("Runic Ward", "ルーンワード", "Ward"), "property", True),
    ("property.reload_time", "リロード時間", ("Reload Time", "リロード時間", "再装填時間"), "property", False),
    ("property.map_revives", "復活回数", ("Revives Available", "復活が利用可能"), "property", False),
    ("property.map_rarity", "アイテムレアリティ", ("Item Rarity", "アイテムレアリティ"), "property", False),
    ("property.map_pack_size", "ウェイストーンパックサイズ", ("Monster Pack Size", "モンスターパックサイズ", "Pack Size", "パックサイズ"), "property", False),
    ("property.map_bonus", "ウェイストーンドロップ率", ("Waystone Drop Chance", "ウェイストーンドロップ確率", "ウェイストーンドロップ率"), "property", False),
    ("property.map_magic_monsters", "モンスターエフェクティブ", ("Magic Monsters", "モンスターエフェクティブ"), "property", False),
    ("property.map_rare_monsters", "モンスターレアリティ", ("Rare Monsters", "モンスターレアリティ"), "property", False),
    ("property.area_level", "エリアレベル", ("Area Level", "エリアレベル"), "property", False),
    ("property.unidentified_tier", "未鑑定ティア", ("Unidentified Tier", "未鑑定ティア"), "property", False),
)

_POE2_STATE_LABELS = {
    "unidentified": "未鑑定",
    "veiled": "未発現Modあり",
}

_POE2_STATE_FILTER_NAMES = {
    "corrupted": "corrupted",
    "mirrored": "mirrored",
    "sanctified": "sanctified",
    "unidentified": "identified",
    "veiled": "veiled",
}


def poe2_search_filters(item: ParsedItem) -> tuple[TradeStatFilter, ...]:
    """Build editable Trade2 property/state rows beside resolved modifier rows."""
    rows: list[TradeStatFilter] = []
    awakened_defaults = _uses_awakened_rare_defaults(item)
    for stat_id, label, names, kind, enabled in _POE2_PROPERTY_SPECS:
        value = _property_float(item, *names)
        state_unidentified_tier = (
            stat_id == "property.unidentified_tier"
            and item.unidentified_tier is not None
        )
        if state_unidentified_tier:
            value = float(item.unidentified_tier)
        if value is not None:
            enabled = enabled and awakened_defaults
            if state_unidentified_tier:
                enabled = True
            if stat_id == "property.area_level" and item.category in {"barya", "ultimatum"}:
                enabled = True
            rows.append(TradeStatFilter(
                stat_id, label, value, kind, enabled=enabled,
                max_value=value if state_unidentified_tier else None,
                read_value=value,
                # ジンのバリャ／刻まれたアルティメイタムはエリアレベル自体が
                # 報酬段階を決めるため、共通のMod許容幅で80→72のように緩めない。
                exact=(
                    stat_id == "property.unidentified_tier"
                    or (
                        stat_id == "property.area_level"
                        and item.category in {"barya", "ultimatum"}
                    )
                ),
            ))
    sockets = _augment_socket_count(item)
    if sockets is not None:
        is_gem = item.category in {"active_gem", "support_gem", "meta_gem"}
        stat_id = "property.gem_sockets" if is_gem else "property.augment_sockets"
        label = "ジェムソケット" if is_gem else "オーグメントソケット"
        quality = _property_float(item, "Quality", "品質")
        enabled = (
            not is_gem
            and "exceptional" in item.flags
            and (quality is None or quality <= 20)
        )
        rows.append(TradeStatFilter(
            stat_id, label, float(sockets), "property", enabled,
            read_value=float(sockets),
        ))
    if item.category == "waystone":
        tier = _waystone_tier(item)
        if tier is not None:
            rows.append(TradeStatFilter(
                "property.map_tier", "ウェイストーンティア", tier, "property", True,
                max_value=tier, read_value=tier, exact=True,
            ))
        affix_groups = {
            modifier.group for modifier in item.modifiers
            if modifier.affix in {"prefix", "suffix"} and modifier.group is not None
        }
        if len(affix_groups) >= 8:
            rows.append(TradeStatFilter(
                "pseudo.pseudo_number_of_affix_mods", "ウェイストーンのMod数",
                float(len(affix_groups)), "pseudo", True,
                read_value=float(len(affix_groups)), exact=True,
            ))
    if item.unrevealed_mod_count:
        count = float(item.unrevealed_mod_count)
        rows.append(TradeStatFilter(
            "pseudo.pseudo_number_of_unrevealed_mods", "未発現Mod数",
            count, "pseudo", True, read_value=count, exact=True,
        ))
    if item.category == "tablet":
        uses = _property_float(item, "Uses Remaining", "残り使用回数", "使用回数残り")
        if uses is not None:
            rows.append(TradeStatFilter(
                "pseudo.pseudo_number_of_uses_remaining", "石板の残り使用回数",
                uses, "pseudo", True, read_value=uses, exact=True,
            ))
    # Corrupted, Mirrored, and Sanctified are controlled by the shared
    # top-level state chips.  Keep only states that still need an inline row.
    for flag, label in _POE2_STATE_LABELS.items():
        if flag in item.flags:
            rows.append(TradeStatFilter(
                f"property.state.{flag}", label, None, "state",
                flag not in {"crafted", "fractured", "desecrated"},
            ))
    return tuple(rows)


def _poe2_modifier_rows(
    item: ParsedItem, replaced_ids: set[str], preset: str,
) -> tuple[TradeStatFilter, ...]:
    rows: list[TradeStatFilter] = []
    positions: dict[str, int] = {}
    normalized_ids: set[str] = set()
    # Finished-item searches compare obtainable performance rather than Mod
    # provenance.  Normalize every Crafted/Fractured/Desecrated Stat that has
    # an official explicit counterpart, even when the item is immutable
    # (Corrupted, Mirrored, or Sanctified).  Base searches retain provenance.
    normalize_special = preset == PRESET_FINISHED
    for modifier in item.modifiers:
        if not modifier.stat_id:
            continue
        original_id = modifier.stat_id
        converted = explicit_variant_id(original_id) if normalize_special else None
        stat_id = converted or original_id
        alternative_stat_ids = tuple(
            dict.fromkeys(
                converted_id or candidate_id
                for candidate_id in modifier.stat_ids[1:]
                if (
                    converted_id := (
                        explicit_variant_id(candidate_id) if normalize_special else None
                    )
                ) is not None or candidate_id != stat_id
            )
        )
        value = trade_stat_value(modifier.values)
        timeless_seed = (
            item.category == "jewel"
            and item.base_type.casefold() == "timeless jewel"
            and stat_id.startswith(_TIMELESS_JEWEL_SEED_STAT_PREFIX)
            and value is not None
        )
        provenance_tags = (
            (modifier.kind,)
            if modifier.kind in {"crafted", "fractured", "desecrated"}
            else ()
        )
        row = TradeStatFilter(
            stat_id, modifier.text,
            None if modifier.better == -1 else value,
            "explicit" if converted else modifier.kind,
            # Awakened-style rare searches expose direct mods as optional
            # alternatives while selecting only the high-value aggregates.
            # Trade2 publishes IDs for some level-less base-granted skills
            # (for example Raise Shield and Parry) but does not index listings
            # under them. Keep those rows visible without making every exact
            # base/name search return zero results.
            enabled=(
                (modifier.kind == "skill" and value is not None)
                or (
                    modifier.kind != "skill" and (
                        (
                            item.category != "waystone"
                            and not _uses_awakened_rare_defaults(item)
                        ) or (
                            preset == PRESET_FINISHED
                            and _uses_awakened_rare_defaults(item)
                            and modifier.tier == 1
                            and _is_priority_t1_finished_modifier(modifier.ref)
                        )
                    )
                )
            ),
            max_value=(value if modifier.better == -1 or timeless_seed else None),
            ref=modifier.ref, confidence=modifier.confidence,
            read_value=value, roll_min=modifier.roll_min,
            roll_max=modifier.roll_max, better=modifier.better,
            tier=modifier.tier, affix=modifier.affix,
            exact=timeless_seed,
            provenance_tags=provenance_tags,
            or_stat_ids=alternative_stat_ids,
        )
        position = positions.get(stat_id)
        cross_affix_duplicate = (
            position is not None
            and stat_id.startswith("explicit.")
            and {rows[position].affix, row.affix} == {"prefix", "suffix"}
        )
        if (
            position is not None
            and (converted or stat_id in normalized_ids or cross_affix_duplicate)
            and row.better != -1
            and rows[position].better != -1
        ):
            previous = rows[position]
            combined_value = (previous.read_value or 0.0) + (row.read_value or 0.0)
            merged_provenance = tuple(dict.fromkeys(
                previous.provenance_tags + row.provenance_tags
            ))
            rows[position] = replace(
                previous,
                text=(
                    re.sub(
                        r"[-+]?\d+(?:\.\d+)?(?:\([^)]+\))?",
                        f"{combined_value:g}", previous.text, count=1,
                    )
                    if cross_affix_duplicate else previous.text
                ),
                min_value=(previous.min_value or 0.0) + (row.min_value or 0.0),
                read_value=combined_value,
                roll_min=(
                    (previous.roll_min or 0.0) + (row.roll_min or 0.0)
                    if previous.roll_min is not None and row.roll_min is not None
                    else previous.roll_min
                ),
                roll_max=(
                    (previous.roll_max or 0.0) + (row.roll_max or 0.0)
                    if previous.roll_max is not None and row.roll_max is not None
                    else previous.roll_max
                ),
                enabled=previous.enabled or row.enabled,
                affix=None if cross_affix_duplicate else previous.affix,
                generation="prefix_suffix" if cross_affix_duplicate else previous.generation,
                provenance_tags=merged_provenance,
            )
            if converted:
                normalized_ids.add(stat_id)
            continue
        rows.append(row)
        # Equal Prefix/Suffix IDs describe one obtainable total and are merged.
        # Other natural duplicate explicit rows retain independent controls.
        if converted:
            normalized_ids.add(stat_id)
        if converted or stat_id.startswith("explicit."):
            positions.setdefault(stat_id, len(rows) - 1)
    return tuple(rows)


def _is_priority_t1_finished_modifier(ref: str) -> bool:
    """Return whether a T1 direct Mod should constrain a finished-item search."""
    normalized = str(ref or "").strip().casefold()
    if normalized == "# to spirit":
        return True
    return bool(re.search(r"(?:^|\s)to level of\s+.+\sskills?$", normalized))


def _poe2_base_modifier_rows(
    item: ParsedItem, modifier_rows: tuple[TradeStatFilter, ...],
    pseudos: tuple[TradeStatFilter, ...],
) -> tuple[TradeStatFilter, ...]:
    """Apply the selected Exact/Base defaults for non-unique equipment."""
    keep_normal_explicit = item.rarity.casefold() in {"magic", "マジック"}
    elemental_total = next(
        (row for row in pseudos if row.stat_id == _ELEMENTAL_RESISTANCE_TOTAL_ID),
        None,
    ) if keep_normal_explicit and is_equipment_category(item.category) else None
    has_elemental_explicit = enable_elemental_total = False
    result = []
    for row in modifier_rows:
        if row.kind == "fractured":
            result.append(replace(row, enabled=True))
        elif row.kind in {"crafted", "desecrated"}:
            result.append(replace(row, enabled=False))
        elif row.kind == "explicit" and keep_normal_explicit:
            enabled = row.tier in {1, 2}
            groups = _RESISTANCE_REFS.get(row.ref, ())
            if elemental_total is not None and groups and all(
                "chaos" not in group for group in groups
            ):
                has_elemental_explicit = True
                enable_elemental_total |= enabled
                enabled = False
            result.append(replace(row, enabled=enabled))
    if has_elemental_explicit and elemental_total is not None:
        result.append(replace(elemental_total, enabled=enable_elemental_total))
    return tuple(result)


_LOW_LEVEL_MAGIC_CAPS = {
    "wand": 81,
    "staff": 81,
    "relic": 80,
    "tablet": 1,
    "jewel": 1,
    "map": 1,
}
_HIDDEN_CANDIDATE_EXCLUDED_UNIQUES = {
    "Heart of the Well", "井戸の心臓",
    "Mageblood", "メイジブラッド",
    "Pale Sovereign's Demand", "青白い君主の要求",
    "Split Personality", "分裂した人格",
}
_UNIQUE_TABLET_BIOME_STAT_IDS = {
    "explicit.stat_3517228691",  # Desert
    "explicit.stat_3160511599",  # Grass
    "explicit.stat_864099561",   # Forest
    "explicit.stat_1583884108",  # Mountain
    "explicit.stat_3271982291",  # Water
    "explicit.stat_3755999954",  # Swamp
}


def _poe2_item_is_modifiable(item: ParsedItem) -> bool:
    return not {"corrupted", "mirrored", "sanctified", "unmodifiable"}.intersection(
        item.flags
    )


_POE2_EMPTY_AFFIX_CHOICES = (
    ("pseudo.pseudo_number_of_empty_affix_mods", "任意"),
    ("pseudo.pseudo_number_of_empty_prefix_mods", "プレフィックス"),
    ("pseudo.pseudo_number_of_empty_suffix_mods", "サフィックス"),
)
_POE2_TWO_AFFIX_SLOT_CATEGORIES = {
    "jewel", "tablet", "relic", "sanctum_relic",
}


def _poe2_empty_affix_filters(
    item: ParsedItem, *, enabled: bool = False,
) -> tuple[TradeStatFilter, ...]:
    """Return EE2-style editable empty-affix condition for PoE2."""
    rarity = item.rarity.casefold()
    if (
        rarity not in {"rare", "レア", "magic", "マジック"}
        or item.category == "map"
        or not _poe2_item_is_modifiable(item)
    ):
        return ()

    if rarity in {"magic", "マジック"}:
        prefix_limit = suffix_limit = 1
    elif item.category in _POE2_TWO_AFFIX_SLOT_CATEGORIES:
        prefix_limit = suffix_limit = 2
    else:
        prefix_limit = suffix_limit = 3

    for modifier in item.modifiers:
        allowed = modifier.values[0] if modifier.values else 0
        if modifier.ref == "# Prefix Modifier allowed":
            prefix_limit += int(allowed)
        elif modifier.ref == "# Suffix Modifier allowed":
            suffix_limit += int(allowed)
    prefix_limit = max(0, prefix_limit)
    suffix_limit = max(0, suffix_limit)

    groups: dict[str, set[object]] = {"prefix": set(), "suffix": set()}
    for index, modifier in enumerate(item.modifiers):
        if modifier.affix not in groups:
            continue
        # Unlike PoE1 bench crafts, PoE2 crafted affixes are occupied slots.
        groups[modifier.affix].add(
            modifier.group if modifier.group is not None else ("line", index)
        )
    prefix_count = len(groups["prefix"])
    suffix_count = len(groups["suffix"])
    total_count = prefix_count + suffix_count
    if total_count == 0:
        # 通常コピーなどでPrefix/Suffix情報がない場合は推測しない。
        return ()

    counts = {
        "pseudo.pseudo_number_of_empty_affix_mods": (
            max(0, prefix_limit - prefix_count)
            + max(0, suffix_limit - suffix_count)
        ),
        "pseudo.pseudo_number_of_empty_prefix_mods": max(
            0, prefix_limit - prefix_count
        ),
        "pseudo.pseudo_number_of_empty_suffix_mods": max(
            0, suffix_limit - suffix_count
        ),
    }
    if counts["pseudo.pseudo_number_of_empty_affix_mods"] == 0:
        return ()

    if suffix_count >= suffix_limit:
        selected_stat_id = "pseudo.pseudo_number_of_empty_prefix_mods"
    elif prefix_count >= prefix_limit:
        selected_stat_id = "pseudo.pseudo_number_of_empty_suffix_mods"
    else:
        selected_stat_id = "pseudo.pseudo_number_of_empty_affix_mods"
    choices = tuple(
        (stat_id, label, float(counts[stat_id]))
        for stat_id, label in _POE2_EMPTY_AFFIX_CHOICES
        if counts[stat_id] > 0
    )
    selected_value = float(counts[selected_stat_id])
    return (TradeStatFilter(
        selected_stat_id, "空きMod数", selected_value, "craft", enabled,
        read_value=selected_value,
        stat_choices=choices,
        exact=True,
    ),)


def _apply_poe2_hidden_candidate_rules(
    item: ParsedItem, filters: tuple[TradeStatFilter, ...], preset: str,
) -> tuple[TradeStatFilter, ...]:
    """Apply only the EE2 hidden rules explicitly adopted for PoE2."""
    if preset == PRESET_BASE:
        return tuple(replace(row, hidden_reason="") for row in filters)

    # These Uniques have variable modifier pools that materially change their market
    # value. Keep every filter visible even when a generic hidden rule would apply.
    if item.name in _HIDDEN_CANDIDATE_EXCLUDED_UNIQUES:
        return tuple(replace(row, hidden_reason="") for row in filters)

    unique = item.rarity.casefold() in {"unique", "ユニーク"}
    result: list[TradeStatFilter] = []
    for row in filters:
        hidden_reason = row.hidden_reason
        enabled = row.enabled

        # H01: fixed Unique Implicit/Explicit/Pseudo values do not distinguish
        # listings. Jewel implicits, Enchant pseudos, and remaining uses stay visible.
        if (
            unique
            and not hidden_reason
            and row.kind in {"implicit", "explicit", "pseudo"}
            and not (row.kind == "implicit" and item.category == "jewel")
            and row.ref != "# uses remaining"
            and "uses_remaining" not in row.stat_id
            # Ring sizes and From Nothing keystones vary by item even
            # though each variant has its own valueless Trade2 Stat ID.
            and not row.stat_id.startswith((
                "explicit.stat_3642528642|", "explicit.stat_2422708892|",
            ))
            and not (
                item.category == "tablet"
                and row.stat_id in _UNIQUE_TABLET_BIOME_STAT_IDS
            )
            and not (row.kind == "pseudo" and "enchant" in row.provenance_tags)
            and not (
                row.roll_min is not None
                and row.roll_max is not None
                and row.roll_min != row.roll_max
            )
        ):
            hidden_reason = "可変ロールではありません"

        # H12: normal Map mods are not useful price discriminators.
        if item.category == "map" and row.kind not in {"property", "desecrated"}:
            hidden_reason = "ほとんどのMap Modには価値がありません"

        # H16: hide Unique augments except the two socket-scaling uniques and
        # the destructive Jewel Socket conversion stat.
        if (
            unique
            and item.name not in {"Morior Invictus", "不屈なる者として死す",
                                  "Darkness Enthroned", "即位した闇"}
            and row.kind in {"augment", "added_augment"}
            and row.ref != "Destroys all Augment Sockets on the item to create a Jewel Socket"
        ):
            hidden_reason = "可変ロールではありません"

        if hidden_reason:
            enabled = False
        result.append(replace(row, enabled=enabled, hidden_reason=hidden_reason))

    # H13: this is a hidden-only helper condition; it does not exist otherwise.
    rarity = item.rarity.casefold()
    cap = _LOW_LEVEL_MAGIC_CAPS.get(item.category, 82)
    if (
        rarity in {"magic", "マジック"}
        and _poe2_item_is_modifiable(item)
        and item.item_level is not None
        and item.item_level < cap - 3
    ):
        result.append(TradeStatFilter(
            "property.state.rarity_magic", "レアリティ：マジック", None, "pseudo", False,
            hidden_reason="すべてのModをロールするにはアイテムレベルが低すぎます",
            exact=True,
        ))

    # H20: enable every visible filter only when at most three remain.
    if unique or item.category == "relic":
        visible_count = sum(not row.hidden_reason for row in result)
        if visible_count <= 3:
            result = [
                replace(row, enabled=not bool(row.hidden_reason))
                for row in result
            ]
    return tuple(result)


def poe2_trade_filters(
    item: ParsedItem, virtual_augment_ref: str | None = None,
    preset: str = PRESET_FINISHED,
    virtual_augment_count: int | None = None,
) -> tuple[TradeStatFilter, ...]:
    """Return the complete editable PoE2 filter set, including Phase 7 aggregates."""
    pseudos, replaced_ids = _poe2_pseudo_filters(item)
    modifier_rows = _poe2_modifier_rows(item, set(replaced_ids), preset)
    total_sockets = _augment_socket_count(item) or 0
    if (
        virtual_augment_ref and virtual_augment_count == total_sockets
        and item.augment_count
    ):
        modifier_rows = tuple(
            replace(row, enabled=False) if row.kind == "augment" else row
            for row in modifier_rows
        )
    filters = (
        modifier_rows + pseudos + _poe2_item_property_filters(item)
        + poe2_search_filters(item)
        + _poe2_empty_affix_filters(item)
        + virtual_augment_filters(item, virtual_augment_ref, virtual_augment_count)
    )
    if preset == PRESET_BASE:
        state_rows = tuple(row for row in filters if row.kind == "state")
        socket_rows = tuple(
            replace(row, enabled=False) for row in filters
            if row.stat_id in {"property.augment_sockets", "property.gem_sockets"}
        )
        base_filters = (
            socket_rows
            + _poe2_base_modifier_rows(item, modifier_rows, pseudos)
            + _poe2_empty_affix_filters(item, enabled=True)
            + state_rows
        )
        return _apply_poe2_hidden_candidate_rules(item, base_filters, preset)

    def display_order(row: TradeStatFilter) -> int:
        if row.kind == "property":
            return 0
        if not row.provenance_tags and row.kind == "explicit":
            if row.affix == "prefix":
                return 1
            if row.affix == "suffix":
                return 2
        return 3

    ordered = tuple(sorted(filters, key=display_order))
    return _apply_poe2_hidden_candidate_rules(item, ordered, preset)


_POE2_FILTER_TARGETS = {
    "property.total_dps": ("equipment_filters", "dps"),
    "property.physical_dps": ("equipment_filters", "pdps"),
    "property.elemental_dps": ("equipment_filters", "edps"),
    "property.aps": ("equipment_filters", "aps"),
    "property.crit": ("equipment_filters", "crit"),
    "property.armour": ("equipment_filters", "ar"),
    "property.evasion": ("equipment_filters", "ev"),
    "property.energy_shield": ("equipment_filters", "es"),
    "property.ward": ("equipment_filters", "ward"),
    "property.block": ("equipment_filters", "block"),
    "property.spirit": ("equipment_filters", "spirit"),
    "property.runic_ward": ("equipment_filters", "ward"),
    "property.reload_time": ("equipment_filters", "reload_time"),
    "property.augment_sockets": ("equipment_filters", "rune_sockets"),
    "property.gem_sockets": ("misc_filters", "gem_sockets"),
    "property.map_tier": ("map_filters", "map_tier"),
    "property.map_revives": ("map_filters", "map_revives"),
    "property.map_rarity": ("map_filters", "map_iir"),
    "property.map_pack_size": ("map_filters", "map_packsize"),
    "property.map_bonus": ("map_filters", "map_bonus"),
    "property.map_magic_monsters": ("map_filters", "map_magic_monsters"),
    "property.map_rare_monsters": ("map_filters", "map_rare_monsters"),
    "property.area_level": ("misc_filters", "area_level"),
    "property.unidentified_tier": ("misc_filters", "unidentified_tier"),
    "property.ultimatum_hint": ("map_filters", "ultimatum_hint"),
}


def _apply_poe2_filter_rows(query: dict, filters) -> None:
    for row in filters:
        if not row.enabled:
            continue
        if row.stat_id.startswith("property.state."):
            state = row.stat_id.rsplit(".", 1)[-1]
            if state == "rarity_magic":
                query["filters"]["type_filters"]["filters"]["rarity"] = {
                    "option": "magic"
                }
                continue
            filter_name = _POE2_STATE_FILTER_NAMES.get(state)
            if filter_name is None:
                continue
            query["filters"].setdefault("misc_filters", {"filters": {}})["filters"][filter_name] = {
                "option": "false" if state == "unidentified" else "true"
            }
            continue
        target = _POE2_FILTER_TARGETS.get(row.stat_id)
        if target is None:
            continue
        group, name = target
        if row.option_value is not None:
            query["filters"].setdefault(group, {"filters": {}})["filters"][name] = {
                "option": row.option_value
            }
            continue
        minimum, maximum = row.min_value, row.max_value
        if row.inverted:
            minimum, maximum = (
                -maximum if maximum is not None else None,
                -minimum if minimum is not None else None,
            )
        value = {
            **({"min": minimum} if minimum is not None else {}),
            **({"max": maximum} if maximum is not None else {}),
        }
        if value:
            query["filters"].setdefault(group, {"filters": {}})["filters"][name] = value


def unique_candidates(base_type: str) -> tuple[str, ...]:
    """未鑑定PoE2ユニークの英語ベースから、同梱データの候補名を返す。"""
    return tuple(
        str(entry["ref_name"])
        for entry in resolve_unique_identities_for_base(base_type)
    )


def unique_candidate_details(base_type: str) -> tuple[UniqueCandidate, ...]:
    """未鑑定PoE2ユニーク候補へ、日本語表示名と監査済みCDNアイコンURLを付ける。"""
    candidates = []
    for entry in resolve_unique_identities_for_base(base_type):
        name = str(entry.get("ref_name") or "").strip()
        if not name:
            continue
        names = entry.get("names") or {}
        display_name = str(names.get("ja") or names.get("en") or name).strip() or name
        candidates.append(
            UniqueCandidate(
                name,
                audited_icon_url(entry.get("icon")),
                display_name,
            )
        )
    return tuple(candidates)


def build_search_query(
    item: ParsedItem,
    status: str = "online",
    *,
    quality_min: int | None = None,
    stat_filters: tuple | None = None,
    item_level_min: int | None = None,
    item_level_max: int | None = None,
    gem_level_min: int | None = None,
    gem_level_max: int | None = None,
    gem_sockets_min: int | None = None,
    exact_base_type: bool = True,
    magic_exact: bool | None = None,
    rarity_override: str | None = None,
    trade_currency: str = "any",
    listed_within: str = "any",
) -> dict:
    if gem_level_min is not None and not 1 <= gem_level_min <= 40:
        raise ValueError("ジェムレベルは1～40で指定してください。")
    if gem_level_max is not None and not 1 <= gem_level_max <= 40:
        raise ValueError("ジェムレベルは1～40で指定してください。")
    if gem_level_min is not None and gem_level_max is not None and gem_level_min > gem_level_max:
        raise ValueError("ジェムレベルの最小値は最大値以下にしてください。")
    trade_category = TRADE_CATEGORY_BY_CATEGORY.get(item.category)
    if item.category == "shield":
        identity = resolve_identity(item.base_type, "ITEM")
        identity_category = str((identity or {}).get("category") or "")
        trade_category = _SHIELD_TRADE_CATEGORIES.get(
            identity_category, trade_category,
        )
    if trade_category is None and item.category != "wombgift":
        raise ValueError(f"PoE2 Trade category未対応: {item.category}")
    type_filters = (
        {"category": {"option": trade_category}}
        if trade_category is not None else {}
    )
    query = {
        "status": {"option": _STATUS_OPTIONS.get(status, status)},
        "stats": (
            _mageblood_stat_groups(item, stat_filters)
            if item.name in _MAGEBLOOD_NAMES
            else (
                _stat_groups_from_filters(stat_filters)
                if stat_filters is not None
                else _stat_groups_from_modifiers(item.modifiers)
            )
        ),
        "filters": {"type_filters": {"filters": type_filters}},
    }
    cannon = item.category == "crossbow" and item.base_type == _CANNON_BASE_TYPE
    if exact_base_type or cannon:
        query["type"] = item.base_type
    elif item.category == "crossbow":
        query["stats"].append({
            "type": "not",
            "filters": [{"id": _CANNON_IMPLICIT_STAT_ID}],
        })
    type_filter_values = query["filters"]["type_filters"]["filters"]
    if item_level_min is not None or item_level_max is not None:
        type_filter_values["ilvl"] = {
            **({"min": item_level_min} if item_level_min is not None else {}),
            **({"max": item_level_max} if item_level_max is not None else {}),
        }
    if quality_min is not None:
        type_filter_values["quality"] = {"min": quality_min}
    if item.rarity == "unique":
        if item.name:
            query["name"] = item.name
        else:
            type_filter_values["rarity"] = {"option": "unique"}
    else:
        rarity = item.rarity.casefold()
        if exact_base_type and rarity in {"normal", "ノーマル"}:
            type_filter_values["rarity"] = {"option": "normal"}
        elif (
            rarity in {"magic", "マジック"}
            and (exact_base_type or magic_exact is not None)
        ):
            type_filter_values["rarity"] = {
                "option": "magic" if magic_exact is not False else "nonunique"
            }
        elif rarity in {"normal", "ノーマル", "magic", "マジック", "rare", "レア"}:
            type_filter_values["rarity"] = {"option": "nonunique"}
    if rarity_override in {"normal", "magic", "rare", "nonunique"}:
        type_filter_values["rarity"] = {"option": rarity_override}
    if stat_filters is not None:
        _apply_poe2_filter_rows(query, stat_filters)
    elif "unidentified" in item.flags:
        query["filters"].setdefault("misc_filters", {"filters": {}})["filters"]["identified"] = {
            "option": "false"
        }
    if gem_level_min is not None or gem_level_max is not None or gem_sockets_min is not None:
        misc = query["filters"].setdefault("misc_filters", {"filters": {}})["filters"]
        if gem_level_min is not None or gem_level_max is not None:
            misc["gem_level"] = {
                **({"min": gem_level_min} if gem_level_min is not None else {}),
                **({"max": gem_level_max} if gem_level_max is not None else {}),
            }
        if gem_sockets_min is not None:
            misc["gem_sockets"] = {"min": gem_sockets_min}
    indexed = LISTED_WITHIN_OPTIONS.get(listed_within)
    if trade_currency != "any" or indexed is not None:
        trade = query["filters"].setdefault("trade_filters", {"filters": {}})["filters"]
        if trade_currency != "any":
            trade["price"] = {"option": trade_currency}
        if indexed is not None:
            trade["indexed"] = {"option": indexed}
    return {"query": query, "sort": {"price": "asc"}}


def _localized_identity(ref_name: str, namespace: str) -> str | None:
    entry = resolve_identity(ref_name, namespace)
    if entry is None:
        return None
    localized = str((entry.get("names") or {}).get("ja", "")).strip()
    return localized or None


def build_web_trade_url(
    item: ParsedItem, league: str, payload: dict, query_id: str,
) -> str:
    """Build a Japanese Trade2 URL, falling back when identity is unverified."""
    identity_namespace = (
        "GEM" if item.category in {"active_gem", "support_gem", "meta_gem"} else "ITEM"
    )
    localized_type = _localized_identity(item.base_type, identity_namespace)
    localized_name = (
        _localized_identity(item.name, "UNIQUE") if item.rarity == "unique" else None
    )
    if localized_type is None or (
        item.rarity == "unique" and item.name and localized_name is None
    ):
        return (
            f"https://www.pathofexile.com/trade2/search/poe2/"
            f"{quote(league, safe='')}/{quote(query_id, safe='')}"
        )

    web_payload = deepcopy(payload)
    web_query = web_payload["query"]
    if "type" in web_query:
        web_query["type"] = localized_type
    if item.rarity == "unique" and "name" in web_query:
        web_query["name"] = localized_name
    encoded_query = quote(
        json.dumps(web_payload, ensure_ascii=False, separators=(",", ":")), safe="",
    )
    return (
        f"https://jp.pathofexile.com/trade2/search/poe2/{quote(league, safe='')}"
        f"?q={encoded_query}"
    )


def _request_json(request: Request) -> dict:
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def search_items(
    league: str,
    payload: dict,
    request_json: Callable[[Request], dict] = _request_json,
) -> dict:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    request = Request(
        _trade_search_url(league),
        data=body,
        method="POST",
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
    )
    return request_json(request)


def _property_number(item: dict, *names: str) -> int | None:
    wanted = {name.casefold() for name in names}
    for prop in item.get("properties") or ():
        if str(prop.get("name", "")).casefold() not in wanted:
            continue
        values = prop.get("values") or ()
        if values:
            match = re.search(r"-?\d+", str(values[0][0]))
            if match:
                return int(match.group())
    return None


def _price_search_payload(
    item: ParsedItem,
    *,
    status: str = "online",
    stat_filters: tuple | None = None,
    quality_min: int | None = None,
    item_level_min: int | None = None,
    item_level_max: int | None = None,
    gem_level_min: int | None = None,
    gem_level_max: int | None = None,
    gem_sockets_min: int | None = None,
    exact_base_type: bool = True,
    magic_exact: bool | None = None,
    rarity_override: str | None = None,
    trade_currency: str = "any",
    listed_within: str = "any",
    include_corrupted=None,
    include_mirrored: bool | None = None,
    include_sanctified=None,
) -> dict:
    payload = build_search_query(
        item, status=status, quality_min=quality_min, stat_filters=stat_filters,
        item_level_min=item_level_min, item_level_max=item_level_max,
        gem_level_min=gem_level_min, gem_level_max=gem_level_max,
        gem_sockets_min=gem_sockets_min,
        exact_base_type=exact_base_type, magic_exact=magic_exact,
        rarity_override=rarity_override,
        trade_currency=trade_currency,
        listed_within=listed_within,
    )
    misc = payload["query"]["filters"].setdefault("misc_filters", {"filters": {}})["filters"]
    if include_corrupted == "only":
        misc["corrupted"] = {"option": "true"}
    elif include_corrupted is False:
        misc["corrupted"] = {"option": "false"}
    if include_mirrored is False:
        misc["mirrored"] = {"option": "false"}
    if include_sanctified == "only":
        misc["sanctified"] = {"option": "true"}
    elif include_sanctified is False:
        misc["sanctified"] = {"option": "false"}
    if not misc:
        payload["query"]["filters"].pop("misc_filters", None)
    return payload


def _price_listing_from_row(
    row: dict, *, retain_item_detail: bool = False,
) -> PriceListing:
    listing = row.get("listing") or {}
    fetched_item = row.get("item") or {}
    price = listing.get("price") or {}
    has_price = price.get("amount") is not None and bool(price.get("currency"))
    return PriceListing(
        float(price["amount"]) if has_price else 0.0,
        str(price["currency"]) if has_price else "",
        str((listing.get("account") or {}).get("name", "")),
        str(fetched_item.get("name", "")),
        str(fetched_item.get("baseType", "")),
        str(listing.get("indexed", "")),
        int(fetched_item["ilvl"]) if fetched_item.get("ilvl") is not None else None,
        _property_number(fetched_item, "Level", "レベル", "Gem Level", "ジェムレベル"),
        _property_number(fetched_item, "Quality", "品質"),
        int(fetched_item["stackSize"]) if fetched_item.get("stackSize") is not None else None,
        pricing_method=(
            "instant" if listing.get("instant") or listing.get("fee") is not None
            else "face_to_face" if has_price or fetched_item.get("note") is not None
            else "unpriced"
        ),
        item_detail=(
            listing_item_detail_from_trade_item(fetched_item)
            if retain_item_detail else None
        ),
    )


def _search_prices_single(
    item: ParsedItem,
    league: str,
    *,
    status: str = "online",
    stat_filters: tuple | None = None,
    quality_min: int | None = None,
    item_level_min: int | None = None,
    item_level_max: int | None = None,
    gem_level_min: int | None = None,
    gem_level_max: int | None = None,
    gem_sockets_min: int | None = None,
    exact_base_type: bool = True,
    magic_exact: bool | None = None,
    rarity_override: str | None = None,
    trade_currency: str = "any",
    listed_within: str = "any",
    include_corrupted=None,
    include_mirrored: bool | None = None,
    include_sanctified=None,
    partial_result_callback: Callable[[PriceResult], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> PriceResult:
    """Search Trade2 and adapt its rows to the existing shared price UI model."""
    payload = _price_search_payload(
        item, status=status, stat_filters=stat_filters, quality_min=quality_min,
        item_level_min=item_level_min, item_level_max=item_level_max,
        gem_level_min=gem_level_min, gem_level_max=gem_level_max,
        gem_sockets_min=gem_sockets_min,
        exact_base_type=exact_base_type, magic_exact=magic_exact,
        rarity_override=rarity_override, trade_currency=trade_currency,
        listed_within=listed_within, include_corrupted=include_corrupted,
        include_mirrored=include_mirrored, include_sanctified=include_sanctified,
    )
    if cancelled is not None and cancelled():
        raise TradeSearchCancelled
    search_url = _trade_search_url(league)
    request_options = {"prevent_queue": True}
    if cancelled is not None:
        request_options["cancelled"] = cancelled
    search, headers, search_cached = _cached_request_json(
        search_url, payload, **request_options,
    )
    if cancelled is not None and cancelled():
        raise TradeSearchCancelled
    query_id = str(search.get("id", ""))
    ids = list(search.get("result", ()))
    if not query_id:
        raise TradeApiError("PoE2 Trade APIから検索IDを取得できませんでした。")
    web_url = build_web_trade_url(item, league, payload, query_id)

    raw: list[PriceListing] = []
    fetch_cached = False
    fetched_count = 0
    while fetched_count < min(len(ids), 10):
        if cancelled is not None and cancelled():
            raise TradeSearchCancelled
        fetch_ids = ",".join(ids[fetched_count:fetched_count + 10])
        fetch_options = {"cancelled": cancelled} if cancelled is not None else {}
        fetched, _, block_cached = _cached_request_json(
            _trade_fetch_url(fetch_ids, query_id),
            **fetch_options,
        )
        fetch_cached = fetch_cached or block_cached
        raw.extend(_price_listing_from_row(row) for row in fetched.get("result", ()))
        fetched_count += 10
    return PriceResult(
        league, query_id, len(ids), _group_price_listings(raw),
        headers.get("X-Rate-Limit-Ip-State", "") if headers else "",
        web_url,
        search_cached or fetch_cached,
        tuple(ids[10:20]),
        min(len(ids), 10),
    )


def _default_divine_chaos_rate(league: str) -> float | None:
    """Resolve one Divine Orb in Chaos Orbs from the cached PoE2 exchange feed."""
    try:
        from ..poe_ninja import default_poe_ninja_service

        divine_exalted = default_poe_ninja_service.divine_exalted_rate(league)
        exalted_chaos = default_poe_ninja_service.exalted_chaos_rate(league)
    except Exception:  # noqa: BLE001 - price search remains usable without a rate
        return None
    if not divine_exalted or not exalted_chaos:
        return None
    rate = float(divine_exalted) * float(exalted_chaos)
    return rate if math.isfinite(rate) and rate > 0 else None


def _default_all_currency_rates(
    league: str, currencies: tuple[str, ...],
) -> dict[str, float]:
    """Resolve one unit of each Trade2 currency in Exalted Orbs."""
    wanted = tuple(dict.fromkeys(
        currency.casefold() for currency in currencies
        if currency and currency.casefold() in _TRADE_CURRENCY_NAMES
    ))
    if not wanted:
        return {}

    rates: dict[str, float] = {"exalted": 1.0} if "exalted" in wanted else {}
    unresolved = tuple(currency for currency in wanted if currency != "exalted")
    if not unresolved:
        return rates

    from ..official_exchange import resolve_reference_prices
    from ..poe_ninja import default_poe_ninja_service
    from ...utils.poe_version_data import POE2

    names = tuple(_TRADE_CURRENCY_NAMES[currency] for currency in unresolved)
    try:
        official = resolve_reference_prices(
            POE2,
            league,
            (
                (currency, (name,), None)
                for currency, name in zip(unresolved, names, strict=True)
            ),
            reference_divine_rate=None,
        )
    except Exception:  # noqa: BLE001 - poe.ninja fallback remains available
        official = {}

    pending = []
    for currency, name in zip(unresolved, names, strict=True):
        price = official.get(currency)
        amount = float(price.base_amount) if price is not None else 0.0
        if math.isfinite(amount) and amount > 0:
            rates[currency] = amount
        else:
            pending.append((currency, name))
    if not pending:
        return rates

    pending_currencies = tuple(currency for currency, _name in pending)
    pending_names = tuple(name for _currency, name in pending)
    fallbacks = tuple(None for _currency in pending_currencies)
    try:
        fallbacks = default_poe_ninja_service.lookup_poe2_identities(tuple(
            ("ITEM", name, None, "Currency") for name in pending_names
        ), league)
    except Exception:  # noqa: BLE001 - official rates may still be available
        pass
    try:
        divine_rate = default_poe_ninja_service.divine_exalted_rate(league)
    except Exception:  # noqa: BLE001 - direct Exalted routes may still work
        divine_rate = None
    try:
        exalted_chaos = default_poe_ninja_service.exalted_chaos_rate(league)
    except Exception:  # noqa: BLE001 - official rates may still be available
        exalted_chaos = None
    try:
        resolved = resolve_reference_prices(
            POE2,
            league,
            (
                (currency, (name,), fallback)
                for currency, name, fallback in zip(
                    pending_currencies, pending_names, fallbacks, strict=True,
                )
            ),
            reference_divine_rate=divine_rate,
        )
    except Exception:  # noqa: BLE001 - poe.ninja rates may still be available
        resolved = {}

    for currency, fallback in zip(pending_currencies, fallbacks, strict=True):
        price = resolved.get(currency)
        amount = float(price.base_amount) if price is not None else 0.0
        if amount <= 0 and fallback is not None:
            quote_amount = float(getattr(fallback, "quote_amount", 0) or 0)
            quote_currency = str(
                getattr(fallback, "quote_currency", "") or ""
            ).casefold()
            if quote_amount > 0 and quote_currency == "exalted":
                amount = quote_amount
            elif quote_amount > 0 and quote_currency == "divine" and divine_rate:
                amount = quote_amount * divine_rate
            elif (
                quote_amount > 0
                and quote_currency == "chaos"
                and exalted_chaos
                and exalted_chaos > 0
            ):
                amount = quote_amount / exalted_chaos
        if math.isfinite(amount) and amount > 0:
            rates[currency] = amount
    return rates


def _ordered_all_currency_listings(
    listings: tuple[PriceListing, ...] | list[PriceListing],
    rates: Mapping[str, float],
) -> tuple[PriceListing, ...]:
    """Sort convertible listings by Exalted value; retain all other rows."""
    grouped = _group_price_listings(list(listings))

    def equivalent_price(indexed):
        index, listing = indexed
        rate = rates.get(str(listing.currency).casefold())
        if (
            listing.pricing_method == "unpriced"
            or rate is None
            or not math.isfinite(rate)
            or rate <= 0
        ):
            # Unknown currencies remain visible in their official relative order.
            return 1, 0.0, index
        return 0, listing.amount * rate, index

    return tuple(
        listing for _, listing in sorted(enumerate(grouped), key=equivalent_price)
    )


def _sort_all_currency_result(
    result: PriceResult,
    rates: Mapping[str, float],
) -> PriceResult:
    normalized = tuple(sorted(
        (
            str(currency).casefold(), float(rate),
        )
        for currency, rate in rates.items()
        if math.isfinite(float(rate)) and float(rate) > 0
    ))
    return replace(
        result,
        listings=_ordered_all_currency_listings(result.listings, dict(normalized)),
        conversion_rates=normalized,
        conversion_currency="exalted",
    )


def _merge_chaos_divine_results(
    chaos: PriceResult,
    divine: PriceResult,
    comparison_rate: float | None,
) -> PriceResult:
    """Merge the two official searches into the shared 10+10 result model."""
    ordered = _ordered_chaos_divine_listings((chaos, divine), comparison_rate)
    visible = ordered[:10]
    rate_limits = tuple(dict.fromkeys(filter(None, (chaos.rate_limit, divine.rate_limit))))
    return PriceResult(
        chaos.league,
        f"{chaos.query_id}+{divine.query_id}",
        chaos.total + divine.total,
        visible,
        " / ".join(rate_limits),
        # The official site has no single URL that represents this local OR search.
        "",
        chaos.cached or divine.cached,
        (),
        len(visible),
        chaos.authenticated and divine.authenticated,
        ("chaos", "divine"),
        comparison_rate,
        (chaos, divine),
    )


def _ordered_chaos_divine_listings(
    results: tuple[PriceResult, ...],
    comparison_rate: float | None,
) -> tuple[PriceListing, ...]:
    listings = _group_price_listings([
        listing for result in results for listing in result.listings
    ])

    def equivalent_price(listing: PriceListing) -> tuple[int, float, str]:
        if comparison_rate is not None:
            amount = (
                listing.amount * comparison_rate
                if listing.currency == "divine"
                else listing.amount
            )
            return 0, amount, listing.currency
        # A rate failure must not hide either search. Keep each currency internally
        # sorted while making the absence of cross-currency ordering explicit.
        return (0 if listing.currency == "chaos" else 1), listing.amount, listing.currency

    return tuple(sorted(listings, key=equivalent_price))


def search_prices(
    item: ParsedItem,
    league: str,
    *,
    comparison_rate_resolver: Callable[[str], float | None] | None = None,
    currency_rate_resolver: (
        Callable[[str, tuple[str, ...]], Mapping[str, float]] | None
    ) = None,
    **options,
) -> PriceResult:
    """Search Trade2, emulating Chaos-or-Divine with two official queries."""
    trade_currency = options.get("trade_currency", "any")
    if trade_currency == "any_converted":
        raise TradeApiError("全通貨・換算順は認証済み検索でのみ利用できます。")
    if trade_currency != "chaos_divine":
        return _search_prices_single(item, league, **options)

    shared = dict(options)
    shared["trade_currency"] = "chaos"
    chaos = _search_prices_single(item, league, **shared)
    shared["trade_currency"] = "divine"
    divine = _search_prices_single(item, league, **shared)
    cancelled = options.get("cancelled")
    if callable(cancelled) and cancelled():
        raise TradeSearchCancelled
    resolver = comparison_rate_resolver or _default_divine_chaos_rate
    comparison_rate = resolver(league)
    if callable(cancelled) and cancelled():
        raise TradeSearchCancelled
    return _merge_chaos_divine_results(chaos, divine, comparison_rate)


def _search_prices_authenticated_single(
    item: ParsedItem,
    league: str,
    *,
    browser_request=None,
    cancelled: Callable[[], bool] | None = None,
    rate_limit_observer: Callable[[Mapping], None] | None = None,
    **options,
) -> PriceResult:
    """Run the same read-only search/fetch through the WebView2 session."""
    from .authenticated_search import (
        require_successful_trade_result,
        run_browser_request,
    )

    payload = _price_search_payload(item, **{
        key: value for key, value in options.items()
        if key not in {"partial_result_callback"}
    })
    request = browser_request or run_browser_request
    response = require_successful_trade_result(request(
        "search", league=league, payload=payload, limit=10,
        cancelled=cancelled,
    ))
    if rate_limit_observer is not None:
        details = response.get("rateLimits")
        rate_limit_observer(details if isinstance(details, Mapping) else {})
    query_id = str(response.get("queryId", ""))
    ids = tuple(str(value) for value in response.get("resultIds", ()))
    if not query_id:
        raise TradeApiError("認証済み価格検索から検索IDを取得できませんでした。")
    rows = tuple(response.get("rows", ()))
    return PriceResult(
        league, query_id, int(response.get("total", len(ids)) or 0),
        _group_price_listings([
            _price_listing_from_row(row, retain_item_detail=True) for row in rows
        ]),
        str(response.get("rateLimit", "")),
        build_web_trade_url(item, league, payload, query_id),
        False, tuple(ids[10:20]), len(rows), True,
    )


_AUTHENTICATED_FOLLOWUP_FALLBACK_DELAY_SECONDS = 0.75


def _rate_limit_windows(value) -> tuple[tuple[int, int, int], ...]:
    windows = []
    for raw_window in str(value or "").split(","):
        parts = raw_window.strip().split(":")
        if len(parts) != 3:
            continue
        try:
            parsed = tuple(max(0, int(float(part))) for part in parts)
        except (TypeError, ValueError):
            continue
        windows.append(parsed)
    return tuple(windows)


def _authenticated_followup_delay(rate_limits: Mapping | None) -> float:
    """Return the safe delay before the second Chaos-or-Divine query."""
    if not isinstance(rate_limits, Mapping):
        return _AUTHENTICATED_FOLLOWUP_FALLBACK_DELAY_SECONDS
    usable = False
    delay = 0
    for stage in ("search", "fetch"):
        snapshot = rate_limits.get(stage)
        if not isinstance(snapshot, Mapping):
            continue
        for rule in ("account", "ip"):
            limits = _rate_limit_windows(snapshot.get(rule))
            states = _rate_limit_windows(snapshot.get(f"{rule}State"))
            for limit, state in zip(limits, states, strict=False):
                usable = True
                maximum_hits, period_seconds, _restriction_seconds = limit
                current_hits, _state_period, active_restriction = state
                if active_restriction:
                    delay = max(delay, active_restriction)
                elif current_hits + 1 > maximum_hits:
                    delay = max(delay, period_seconds)
    return float(delay) if usable else _AUTHENTICATED_FOLLOWUP_FALLBACK_DELAY_SECONDS


def _wait_for_authenticated_followup(
    seconds: float,
    cancelled: Callable[[], bool] | None = None,
) -> None:
    deadline = time.monotonic() + max(0.0, float(seconds))
    while True:
        if cancelled is not None and cancelled():
            raise TradeSearchCancelled
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.1, remaining))


def search_prices_authenticated(
    item: ParsedItem,
    league: str,
    *,
    browser_request=None,
    cancelled: Callable[[], bool] | None = None,
    comparison_rate_resolver: Callable[[str], float | None] | None = None,
    currency_rate_resolver: (
        Callable[[str, tuple[str, ...]], Mapping[str, float]] | None
    ) = None,
    rate_limit_waiter: (
        Callable[[float, Callable[[], bool] | None], None] | None
    ) = None,
    **options,
) -> PriceResult:
    """Run one or two read-only searches through the authenticated bridge."""
    trade_currency = options.get("trade_currency", "any")
    if trade_currency == "any_converted":
        shared = dict(options)
        shared["trade_currency"] = "any"
        result = _search_prices_authenticated_single(
            item, league, browser_request=browser_request,
            cancelled=cancelled, **shared,
        )
        if result.has_additional_results:
            result = fetch_additional_prices(
                result, browser_request=browser_request, cancelled=cancelled,
            )
        currencies = tuple(dict.fromkeys(
            listing.currency.casefold() for listing in result.listings
            if listing.currency
        ))
        resolver = currency_rate_resolver or _default_all_currency_rates
        rates = resolver(league, currencies) or {}
        if cancelled is not None and cancelled():
            raise TradeSearchCancelled
        return _sort_all_currency_result(result, rates)
    if trade_currency != "chaos_divine":
        return _search_prices_authenticated_single(
            item, league, browser_request=browser_request,
            cancelled=cancelled, **options,
        )

    shared = dict(options)
    shared["trade_currency"] = "chaos"
    chaos_rate_limits = {}
    chaos = _search_prices_authenticated_single(
        item, league, browser_request=browser_request,
        cancelled=cancelled,
        rate_limit_observer=lambda value: chaos_rate_limits.update(value),
        **shared,
    )
    followup_delay = _authenticated_followup_delay(chaos_rate_limits)
    if followup_delay > 0:
        record_trade_api_event(
            "authenticated_currency_followup_wait",
            delay_seconds=followup_delay,
        )
        (rate_limit_waiter or _wait_for_authenticated_followup)(
            followup_delay, cancelled,
        )
    shared["trade_currency"] = "divine"
    divine = _search_prices_authenticated_single(
        item, league, browser_request=browser_request,
        cancelled=cancelled, **shared,
    )
    if cancelled is not None and cancelled():
        raise TradeSearchCancelled
    resolver = comparison_rate_resolver or _default_divine_chaos_rate
    comparison_rate = resolver(league)
    if cancelled is not None and cancelled():
        raise TradeSearchCancelled
    return _merge_chaos_divine_results(chaos, divine, comparison_rate)


def fetch_additional_prices(
    result: PriceResult, *, browser_request=None,
    cancelled: Callable[[], bool] | None = None,
) -> PriceResult:
    """Fetch candidates 11-20 for an existing PoE2 result and merge them."""
    if result.component_results:
        expanded_components = tuple(
            fetch_additional_prices(
                component,
                browser_request=browser_request,
                cancelled=cancelled,
            )
            if component.has_additional_results
            else component
            for component in result.component_results
        )
        visible = _ordered_chaos_divine_listings(
            expanded_components, result.comparison_rate,
        )[:20]
        return replace(
            result,
            listings=visible,
            component_results=(),
            fetched_count=len(visible),
        )
    ids = tuple(result.next_result_ids[:10])
    if not ids:
        return result
    if cancelled is not None and cancelled():
        raise TradeSearchCancelled
    if result.authenticated:
        from .authenticated_search import (
            require_successful_trade_result,
            run_browser_request,
        )

        request = browser_request or run_browser_request
        request_options = (
            {"cancelled": cancelled} if cancelled is not None else {}
        )
        response = require_successful_trade_result(request(
            "fetch", queryId=result.query_id, resultIds=list(ids),
            **request_options,
        ))
        raw = [*result.listings]
        raw.extend(
            _price_listing_from_row(row, retain_item_detail=True)
            for row in response.get("rows", ())
        )
        listings = _group_price_listings(raw)
        if result.conversion_rates:
            listings = _ordered_all_currency_listings(
                listings, dict(result.conversion_rates),
            )
        return replace(
            result,
            listings=listings,
            rate_limit=str(response.get("rateLimit", result.rate_limit)),
            cached=False,
            next_result_ids=(),
            fetched_count=result.fetched_count + len(response.get("rows", ())),
            authenticated=True,
        )
    request_options = {"cancelled": cancelled} if cancelled is not None else {}
    fetched, _, cached = _cached_request_json(
        _trade_fetch_url(",".join(ids), result.query_id), **request_options,
    )
    raw = list(result.listings)
    for row in fetched.get("result", ()):
        listing = row.get("listing") or {}
        fetched_item = row.get("item") or {}
        price = listing.get("price") or {}
        has_price = price.get("amount") is not None and bool(price.get("currency"))
        raw.append(PriceListing(
            float(price["amount"]) if has_price else 0.0,
            str(price["currency"]) if has_price else "",
            str((listing.get("account") or {}).get("name", "")),
            str(fetched_item.get("name", "")),
            str(fetched_item.get("baseType", "")),
            str(listing.get("indexed", "")),
            int(fetched_item["ilvl"]) if fetched_item.get("ilvl") is not None else None,
            _property_number(fetched_item, "Level", "レベル", "Gem Level", "ジェムレベル"),
            _property_number(fetched_item, "Quality", "品質"),
            int(fetched_item["stackSize"]) if fetched_item.get("stackSize") is not None else None,
            pricing_method=(
                "instant" if listing.get("fee") is not None
                else "face_to_face" if has_price or fetched_item.get("note") is not None
                else "unpriced"
            ),
        ))
    listings = _group_price_listings(raw)
    if result.conversion_rates:
        listings = _ordered_all_currency_listings(
            listings, dict(result.conversion_rates),
        )
    return replace(
        result,
        listings=listings,
        cached=result.cached or cached,
        next_result_ids=(),
        fetched_count=result.fetched_count + len(ids),
    )


def fetch_listings(
    query_id: str,
    result_ids: list[str],
    request_json: Callable[[Request], dict] = _request_json,
) -> dict:
    ids = ",".join(result_ids[:10])
    request = Request(
        _trade_fetch_url(ids, query_id),
        headers={"User-Agent": USER_AGENT},
    )
    return request_json(request)
