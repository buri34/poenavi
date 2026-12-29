from __future__ import annotations

import json
import re
import threading
from functools import lru_cache
from pathlib import Path

IDENTITY_PATH = (
    Path(__file__).resolve().parents[3] / "data" / "poetore" / "poe2" / "identity_index.json"
)
STAT_PATH = IDENTITY_PATH.with_name("stat_index.json")
STAT_RESOLVERS_PATH = STAT_PATH.with_name("stat_resolvers.json")
AUGMENT_PATH = IDENTITY_PATH.with_name("augment_index.json")
RELATED_ITEMS_PATH = IDENTITY_PATH.with_name("related_item_groups.json")
UNIQUE_CANDIDATES_PATH = IDENTITY_PATH.with_name("unique_candidates.json")
_POE_CDN_ICON_PREFIX = "https://web.poecdn.com/"

_WEAPON_RESOLVER_CATEGORIES = {
    "bow", "crossbow", "spear", "flail", "staff", "quarterstaff", "wand",
    "sceptre", "one_mace", "two_mace", "one_sword", "two_sword", "one_axe",
    "two_axe", "dagger", "trap", "talisman",
}
_ARMOUR_RESOLVER_CATEGORIES = {
    "body_armour", "boots", "gloves", "helmet", "focus", "buckler", "shield",
}
_EE2_WEAPON_IDENTITY_CATEGORIES = {
    "Bow", "Crossbow", "Spear", "Flail", "Staff", "Warstaff", "Wand",
    "Sceptre", "One Hand Mace", "Two Hand Mace", "One Hand Sword",
    "Two Hand Sword", "One Hand Axe", "Two Hand Axe", "Dagger", "Trap",
    "Talisman",
}
_EE2_ARMOUR_IDENTITY_CATEGORIES = {
    "Body Armour", "Boots", "Gloves", "Helmet", "Focus", "Buckler",
    "Shield", "Targe", "CrestShield",
}
_EE2_CATEGORY_BY_CATEGORY = {
    "bow": "Bow", "crossbow": "Crossbow", "spear": "Spear", "flail": "Flail",
    "staff": "Staff", "quarterstaff": "Warstaff", "wand": "Wand",
    "sceptre": "Sceptre", "one_mace": "One Hand Mace", "two_mace": "Two Hand Mace",
    "one_sword": "One Hand Sword", "two_sword": "Two Hand Sword",
    "one_axe": "One Hand Axe", "two_axe": "Two Hand Axe", "dagger": "Dagger",
    "trap": "Trap", "focus": "Focus", "buckler": "Buckler", "shield": "Shield",
    "body_armour": "Body Armour", "helmet": "Helmet", "gloves": "Gloves",
    "boots": "Boots", "amulet": "Amulet", "belt": "Belt", "ring": "Ring",
    "life_flask": "Flask", "mana_flask": "Flask", "charm": "Charm",
    "jewel": "Jewel", "relic": "Sanctum Relic",
    "tablet": "TowerAugment",
}

_STAT_SCOPE_SUFFIXES = {
    "jewel": ("Jewel", "ジュエル"),
    "life_flask": ("Flask", "フラスコ"),
    "mana_flask": ("Flask", "フラスコ"),
    "charm": ("Charm", "チャーム"),
}

_MATCHER_BUILD_LOCK = threading.RLock()
_STAT_MATCHERS: tuple[tuple[dict, re.Pattern], ...] | None = None
_STAT_MATCHER_INDEX: dict[str, tuple[tuple[dict, re.Pattern], ...]] | None = None
_LOCAL_STAT_MATCHERS: tuple[tuple[dict, re.Pattern], ...] | None = None
_LOCAL_STAT_MATCHER_INDEX: dict[str, tuple[tuple[dict, re.Pattern], ...]] | None = None
_SCOPED_STAT_MATCHERS: dict[str, tuple[tuple[dict, re.Pattern], ...]] = {}
_SCOPED_STAT_MATCHER_INDEXES: dict[
    str, dict[str, tuple[tuple[dict, re.Pattern], ...]]
] = {}
_NUMBER_TOKEN = re.compile(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?")
_SIGN_BEFORE_HASH = re.compile(r"[+-](?=#)")
_WHITESPACE_RUN = re.compile(r"\s+")
_LOCAL_SUFFIX_PATTERN = re.compile(r"\s*\((?:Local|ローカル)\)\s*$", re.IGNORECASE)
_SCOPE_SUFFIX_PATTERNS = {
    category: tuple(
        re.compile(rf"\s*\({re.escape(suffix)}\)\s*$", re.IGNORECASE)
        for suffix in suffixes
    )
    for category, suffixes in _STAT_SCOPE_SUFFIXES.items()
}
_MOD_SOURCE_SUFFIX_PATTERN = re.compile(
    r"\s*\((?:implicit|explicit|enchant|rune|sanctified|desecrated|fractured|crafted)[^)]*\)\s*$",
    re.IGNORECASE,
)
_ROLL_RANGE_PATTERN = re.compile(r"\((?:[^()]*)-[^()]*\)")
_SINGLE_ROLL_ANNOTATION_PATTERN = re.compile(r"(?<=\d)\([+-]?\d+(?:\.\d+)?\)")
_CHARM_SLOTS_PATTERN = re.compile(r"\bCharm Slots\b")
_BREACH_FIXED_DISPLAY_PATTERNS = tuple(re.compile(pattern) for pattern in (
    r"^(マップの不安定なブリーチは安定化した後レアモンスターが追加で)\d+(体スポーンする)$",
    r"^(マップのブリーチハイヴのハイヴボーン追加で)\d+(ウェーブ)$",
    r"^(マップの不安定なブリーチはタイマーが終了した後追加で)\d+(秒経ってから崩壊する)$",
))
_EXPEDITION_RARE_CHEST_PATTERN = re.compile(
    r"^マップにレアのチェストが追加で\d+個出現する$"
)
_UNSCALABLE_JA_PATTERN = re.compile(r"\s*[—-]\s*スケールできない値\s*$")
_UNSCALABLE_EN_PATTERN = re.compile(r"\s*[—-]\s*Unscalable Value\s*$", re.IGNORECASE)
_CONTROLLED_METAMORPHOSIS_RING_JA = re.compile(
    r"^(極小|小|中小|中|中大|大|特大|巨大)(型)?リング内のパッシブに(?:だけ|のみ)影響する$"
)
_GLOSSARY_LINK_PATTERN = re.compile(r"\(\.\.\.\)")
_REDUCED_WORD_PATTERN = re.compile(r"\breduced\b", re.IGNORECASE)
_FEWER_SURROUNDED_JA_PATTERN = re.compile(
    r"^包囲状態になるのに必要な敵の数が(\d+(?:\.\d+)?)体少なくなる$"
)
_FEWER_SURROUNDED_EN_PATTERN = re.compile(
    r"^Require (\d+(?:\.\d+)?) fewer enemies to be Surrounded$",
    re.IGNORECASE,
)
_MINION_REVIVE_SLOWER_JA_PATTERN = re.compile(
    r"^ミニオンは(\d+(?:\.\d+)?)%遅く復活する$"
)
_MINION_REVIVE_SLOWER_EN_PATTERN = re.compile(
    r"^Minions Revive (\d+(?:\.\d+)?)% slower$", re.IGNORECASE,
)
_CHARM_CHARGES_USED_INCREASED_JA_PATTERN = re.compile(
    r"^チャームの使用チャージが([-+]?\d+(?:\.\d+)?)%増加する$"
)
_CHARM_CHARGES_USED_INCREASED_EN_PATTERN = re.compile(
    r"^([-+]?\d+(?:\.\d+)?)% increased Charm Charges used$", re.IGNORECASE,
)
_DAGGER_BLEEDING_JA_PATTERN = re.compile(
    r"^この武器による奇襲ヒットは出血を付与する$"
)
_DAGGER_BLEEDING_EN_PATTERN = re.compile(
    r"^Ambushing Hits with this weapon inflict Bleeding$", re.IGNORECASE,
)
_DAGGER_CORRUPTING_JA_PATTERN = re.compile(
    r"^この武器による奇襲ヒットはヒット時に\s*与えたダメージの"
    r"\d+(?:\.\d+)?%と同量の穢れた血を付与する$"
)
_DAGGER_CORRUPTING_EN_PATTERN = re.compile(
    r"^Ambushing Hits with this Weapon inflict Corrupted Blood on\s*Hit equal to "
    r"\d+(?:\.\d+)?% of Damage dealt$",
    re.IGNORECASE,
)
_DAGGER_CORRUPTING_SHORT_JA_PATTERN = re.compile(
    r"^与えたダメージの\d+(?:\.\d+)?%と同量の穢れた血を付与する$"
)
_DAGGER_CORRUPTING_EXPLICIT_JA_PATTERN = re.compile(
    r"^奇襲ヒットはダメージの\d+(?:\.\d+)?%と同量の穢れた血を付与する$"
)
_DAGGER_CORRUPTING_EXPLICIT_EN_PATTERN = re.compile(
    r"^Ambushing Hits inflict Corrupted Blood equal to "
    r"\d+(?:\.\d+)?% of Damage$",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def identity_index() -> dict[str, tuple[dict, ...]]:
    payload = identity_entries()
    index = {}
    for entry in payload:
        names = list(entry.get("names", {}).values())
        names.extend(
            alias
            for aliases in (entry.get("aliases") or {}).values()
            for alias in aliases
        )
        for name in names:
            index.setdefault(str(name).casefold(), []).append(entry)
    return {key: tuple(value) for key, value in index.items()}


@lru_cache(maxsize=1)
def identity_entries() -> tuple[dict, ...]:
    payload = json.loads(IDENTITY_PATH.read_text(encoding="utf-8"))
    return tuple(payload.get("entries", ()))


def resolve_identity_candidates(
    name: str, namespace: str | None = None,
) -> tuple[dict, ...]:
    candidates = identity_index().get(name.strip().casefold(), ())
    if namespace is None:
        return candidates
    return tuple(row for row in candidates if row.get("namespace") == namespace)


def resolve_identity(name: str, namespace: str | None = None) -> dict | None:
    candidates = resolve_identity_candidates(name, namespace)
    return candidates[0] if candidates else None


def audited_icon_url(value: object) -> str | None:
    """Return an audited PoE CDN icon URL, or None for missing/%NOT_FOUND% values."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or url == "%NOT_FOUND%" or not url.startswith(_POE_CDN_ICON_PREFIX):
        return None
    return url


@lru_cache(maxsize=1)
def unique_candidate_entries() -> tuple[dict, ...]:
    """Return the audited current official Trade2 Unique candidate entries."""
    payload = json.loads(UNIQUE_CANDIDATES_PATH.read_text(encoding="utf-8"))
    return tuple(payload.get("entries", ()))


@lru_cache(maxsize=1)
def unique_identities_by_base() -> dict[str, tuple[dict, ...]]:
    """Group current official Trade2 UNIQUE candidates by exact base_ref.

    Same-name variants on the same base are deduplicated and incomplete
    placeholder rows are excluded.
    """
    grouped: dict[str, dict[str, dict]] = {}
    for group in unique_candidate_entries():
        base_ref = str(group.get("base_ref") or "").strip()
        if not base_ref:
            continue
        base_key = base_ref.casefold()
        bucket = grouped.setdefault(base_key, {})
        for candidate in group.get("candidates", ()):
            ref_name = str(candidate.get("name") or "").strip()
            if not ref_name or "incomplete" in ref_name.casefold():
                continue
            icon = audited_icon_url(candidate.get("icon"))
            ja_name = str(candidate.get("ja") or "").strip()
            existing = bucket.get(ref_name)
            if existing is None:
                merged = {
                    "namespace": "UNIQUE",
                    "ref_name": ref_name,
                    "base_ref": base_ref,
                    "names": {"en": ref_name, **({"ja": ja_name} if ja_name else {})},
                }
                if icon:
                    merged["icon"] = icon
                bucket[ref_name] = merged
                continue
            if ja_name and not existing["names"].get("ja"):
                existing["names"]["ja"] = ja_name
            if icon and not existing.get("icon"):
                existing["icon"] = icon
    return {
        base_key: tuple(bucket[name] for name in sorted(bucket))
        for base_key, bucket in grouped.items()
        if bucket
    }


def resolve_unique_identities_for_base(base_ref: str) -> tuple[dict, ...]:
    """Return deduplicated PoE2 UNIQUE identities matching an exact base_ref."""
    key = str(base_ref or "").strip().casefold()
    if not key:
        return ()
    return unique_identities_by_base().get(key, ())


@lru_cache(maxsize=1)
def related_item_groups() -> tuple[dict, ...]:
    payload = json.loads(RELATED_ITEMS_PATH.read_text(encoding="utf-8"))
    return tuple(payload.get("groups", ()))


def related_item_group(
    namespace: str, name: str, variant: str | None = None,
) -> dict | None:
    comparable_name = name.strip().casefold()
    comparable_variant = str(variant or "").strip().casefold()
    for group in related_item_groups():
        for row in group.get("query", ()):
            if str(row.get("namespace", "")).upper() != namespace.upper():
                continue
            if str(row.get("name", "")).casefold() != comparable_name:
                continue
            expected_variant = str(row.get("variant") or "").casefold()
            if expected_variant and comparable_variant and expected_variant != comparable_variant:
                continue
            return group
    return None


@lru_cache(maxsize=1)
def augment_entries() -> tuple[dict, ...]:
    payload = json.loads(AUGMENT_PATH.read_text(encoding="utf-8"))
    return tuple(payload.get("entries", ()))


@lru_cache(maxsize=256)
def resolve_identity_fragments(name: str, namespace: str = "ITEM") -> tuple[dict, ...]:
    """Return identities contained in an affixed display name, longest first.

    PoE2 Magic items combine prefix/base/suffix into one header line.  EE2
    resolves that line by testing every contiguous name fragment against its
    item database.  Our compact identity index already contains every
    localized base name, so scanning those names is equivalent and also works
    for Japanese text where word boundaries are not reliable.
    """
    comparable = name.strip().casefold()
    matches: list[tuple[int, dict]] = []
    seen: set[tuple[str, str, str]] = set()
    for entry in identity_entries():
        if entry.get("namespace") != namespace:
            continue
        localized_names = list((entry.get("names") or {}).values())
        localized_names.extend(
            alias
            for aliases in (entry.get("aliases") or {}).values()
            for alias in aliases
        )
        matched_length = max(
            (
                len(str(localized))
                for localized in localized_names
                if str(localized).strip().casefold() in comparable
            ),
            default=0,
        )
        if not matched_length:
            continue
        key = (
            str(entry.get("namespace", "")),
            str(entry.get("ref_name", "")),
            str(entry.get("category", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        matches.append((matched_length, entry))
    matches.sort(key=lambda row: row[0], reverse=True)
    return tuple(entry for _length, entry in matches)


@lru_cache(maxsize=None)
def _template_pattern(template: str) -> re.Pattern:
    escaped = re.escape(template)
    escaped = escaped.replace(r"\#", r"\+?(-?\d+(?:\.\d+)?)")
    # A template that explicitly contains +# still requires the plus sign;
    # templates containing only # accept the positive-sign form used by JP copy text.
    escaped = escaped.replace(r"\+\+?(", r"\+(")
    return re.compile(rf"^{escaped}$", re.IGNORECASE)


def _stat_shape(text: str) -> str:
    """Return a cheap exact-shape key while leaving regex as final authority."""
    shape = _NUMBER_TOKEN.sub("#", str(text))
    # A bare ``#`` Trade template accepts signed values.  Removing a sign from
    # the lookup key may add candidates, but the original regex still rejects
    # candidates whose sign is not valid for a stricter ``+#`` template.
    shape = _SIGN_BEFORE_HASH.sub("", shape)
    return _WHITESPACE_RUN.sub(" ", shape).strip().casefold()


def _freeze_matcher_index(
    index: dict[str, list[tuple[dict, re.Pattern]]],
) -> dict[str, tuple[tuple[dict, re.Pattern], ...]]:
    return {key: tuple(value) for key, value in index.items()}


def _stat_text_templates(entry: dict):
    """Yield canonical bilingual Stat text followed by reviewed legacy aliases."""
    yield from (entry.get("text") or {}).values()
    for aliases in (entry.get("text_aliases") or {}).values():
        yield from aliases


def stat_matchers() -> tuple[tuple[dict, re.Pattern], ...]:
    global _STAT_MATCHERS, _STAT_MATCHER_INDEX
    if _STAT_MATCHERS is not None:
        return _STAT_MATCHERS
    with _MATCHER_BUILD_LOCK:
        if _STAT_MATCHERS is None:
            rows = []
            index: dict[str, list[tuple[dict, re.Pattern]]] = {}
            shape_cache: dict[str, str] = {}
            for entry in stat_entries():
                if entry.get("type") == "pseudo":
                    continue
                for text in _stat_text_templates(entry):
                    if text:
                        template = str(text)
                        row = (entry, _template_pattern(template))
                        rows.append(row)
                        shape = shape_cache.get(template)
                        if shape is None:
                            shape = _stat_shape(template)
                            shape_cache[template] = shape
                        index.setdefault(shape, []).append(row)
            _STAT_MATCHER_INDEX = _freeze_matcher_index(index)
            # Publish the matcher tuple last.  Readers use it as the ready
            # flag, so they can never observe matchers without their index.
            _STAT_MATCHERS = tuple(rows)
    return _STAT_MATCHERS


def stat_matcher_index() -> dict[str, tuple[tuple[dict, re.Pattern], ...]]:
    if _STAT_MATCHER_INDEX is None:
        stat_matchers()
    return _STAT_MATCHER_INDEX or {}


@lru_cache(maxsize=1)
def stat_ids() -> frozenset[str]:
    return frozenset(str(entry.get("id", "")) for entry in stat_entries())


@lru_cache(maxsize=1)
def stat_entries() -> tuple[dict, ...]:
    """Return the bundled PoE2 Trade stat catalog in official source order."""
    payload = json.loads(STAT_PATH.read_text(encoding="utf-8"))
    entries = list(payload.get("entries", ()))
    known = {str(row.get("id") or "") for row in entries}
    for row in stat_resolver_payload().get("stat_entries", ()):
        stat_id = str(row.get("id") or "")
        if stat_id and stat_id not in known:
            entries.append(row)
            known.add(stat_id)
    return tuple(entries)


@lru_cache(maxsize=1)
def stat_resolver_payload() -> dict:
    payload = json.loads(STAT_RESOLVERS_PATH.read_text(encoding="utf-8"))
    groups = payload.get("groups") or ()
    if payload.get("schema_version") != 1 or len(groups) != 47:
        raise ValueError("PoE2 Stat resolver data must contain all 47 EE2 groups")
    return payload


def _resolver_category_matches(
    expected: object,
    item_category: str | None,
    identity_category: str | None,
    base_type: str | None,
) -> bool:
    if not isinstance(expected, str) or not item_category:
        return False
    if expected == "WEAPON":
        if identity_category:
            return identity_category in _EE2_WEAPON_IDENTITY_CATEGORIES
        return item_category in _WEAPON_RESOLVER_CATEGORIES
    if expected == "ARMOUR":
        if identity_category:
            return identity_category in _EE2_ARMOUR_IDENTITY_CATEGORIES
        return item_category in _ARMOUR_RESOLVER_CATEGORIES
    if expected == "Overseer Tablet":
        return item_category == "tablet" and base_type == "Overseer Tablet"
    if identity_category:
        actual = (
            "Sanctum Relic" if item_category == "relic" else identity_category
        )
        return actual == expected
    return _EE2_CATEGORY_BY_CATEGORY.get(item_category) == expected


def _resolver_rarity_matches(expected: object, rarity: str | None) -> bool:
    if not isinstance(expected, str) or not rarity:
        return False
    normalized = {
        "ユニーク": "Unique", "レア": "Rare", "マジック": "Magic",
        "ノーマル": "Normal",
    }.get(rarity, rarity.title())
    return normalized == expected


@lru_cache(maxsize=1)
def _stat_resolver_group_by_id() -> dict[str, dict]:
    result = {}
    for group in stat_resolver_payload()["groups"]:
        for member in group.get("members") or ():
            for stat_ids in (member.get("trade_ids") or {}).values():
                for stat_id in stat_ids or ():
                    result[str(stat_id)] = group
    return result


def resolve_stat_group_candidates(
    candidates: tuple[tuple[dict, tuple[float, ...]], ...],
    *,
    item_category: str | None,
    identity_category: str | None = None,
    rarity: str | None,
    ref_name: str | None,
    modifier_type: str | None,
    base_type: str | None,
) -> tuple[tuple[dict, tuple[float, ...]] | None, tuple[str, ...]] | None:
    """Apply all 47 EE2 duplicate-Stat resolvers to matched Trade candidates.

    ``None`` means the candidates do not belong to a reviewed resolver group.
    A handled group can return no selected row when EE2 itself has no matching
    category/fallback. ``alternative ids`` are same-namespace IDs that Trade2
    must receive as an OR count group for ``trivial-merge``.
    """
    if not candidates:
        return None
    candidate_ids = [str(row[0].get("id") or "") for row in candidates]
    groups = {
        id(group): group
        for stat_id in candidate_ids
        if (group := _stat_resolver_group_by_id().get(stat_id)) is not None
    }
    if len(groups) != 1:
        return None
    group = next(iter(groups.values()))
    by_id = {str(row[0].get("id") or ""): row for row in candidates}
    supported = []
    for index, member in enumerate(group.get("members") or ()):
        member_ids = tuple(
            str(stat_id)
            for stat_ids in (member.get("trade_ids") or {}).values()
            for stat_id in stat_ids or ()
        )
        rows = tuple(by_id[stat_id] for stat_id in member_ids if stat_id in by_id)
        if rows:
            supported.append((index, member, rows))
    if not supported:
        return (None, ())

    strategy = group.get("strategy")
    if strategy == "trivial-merge":
        rows = tuple(row for _index, _member, member_rows in supported for row in member_rows)
        primary = rows[0]
        alternatives = tuple(
            stat_id for stat_id in (str(row[0].get("id") or "") for row in rows[1:])
            if stat_id != str(primary[0].get("id") or "")
        )
        return primary, alternatives

    tests = group.get("test") or ()
    filtered_tests = [(index, tests[index]) for index, _member, _rows in supported]
    selected_index = None
    if strategy in {"select", "filter"}:
        selected_index = next((
            index for index, expected in filtered_tests
            if expected is not None and _resolver_category_matches(
                expected, item_category, identity_category, base_type,
            )
        ), None)
        if selected_index is None and strategy == "select":
            selected_index = next((
                index for index, expected in filtered_tests
                if expected is not None and _resolver_rarity_matches(expected, rarity)
            ), None)
        if selected_index is None:
            selected_index = next((
                index for index, expected in filtered_tests if expected is None
            ), None)
        if strategy == "filter":
            eligible = {
                index for index, expected in filtered_tests
                if (
                    _resolver_category_matches(
                        expected, item_category, identity_category, base_type,
                    )
                    if any(
                        _resolver_category_matches(
                            value, item_category, identity_category, base_type,
                        )
                        for _idx, value in filtered_tests if value is not None
                    )
                    else expected is None
                )
            }
            selected_index = next((
                index for index, _member, rows in supported
                if index in eligible and rows
            ), None)
    elif strategy == "only-type":
        namespace = "rune" if modifier_type == "augment" else modifier_type
        selected_index = next((
            index for index, expected in filtered_tests
            if isinstance(expected, dict)
            and namespace in expected
            and _resolver_category_matches(
                expected[namespace], item_category, identity_category, base_type,
            )
        ), None)
        if selected_index is None:
            selected_index = next((
                index for index, expected in filtered_tests if expected is None
            ), None)
    elif strategy == "with-ref":
        selected_index = next((
            index for index, expected in filtered_tests
            if expected is not None and expected == ref_name
        ), None)
        if selected_index is None:
            selected_index = next((
                index for index, expected in filtered_tests if expected is None
            ), None)
    else:
        raise ValueError(f"unsupported PoE2 Stat resolver strategy: {strategy}")

    selected = next((
        rows[0] for index, _member, rows in supported if index == selected_index
    ), None)
    return selected, ()


def explicit_variant_id(stat_id: str | None) -> str | None:
    """Return the Trade2 explicit counterpart used by EE2's finished preset."""
    if not stat_id or "." not in stat_id:
        return None
    prefix, suffix = stat_id.split(".", 1)
    if prefix not in {"crafted", "fractured", "desecrated"}:
        return None
    candidate = f"explicit.{suffix}"
    return candidate if candidate in stat_ids() else None


def local_stat_matchers() -> tuple[tuple[dict, re.Pattern], ...]:
    global _LOCAL_STAT_MATCHERS, _LOCAL_STAT_MATCHER_INDEX
    if _LOCAL_STAT_MATCHERS is not None:
        return _LOCAL_STAT_MATCHERS
    with _MATCHER_BUILD_LOCK:
        if _LOCAL_STAT_MATCHERS is None:
            rows = []
            index: dict[str, list[tuple[dict, re.Pattern]]] = {}
            shape_cache: dict[str, str] = {}
            for entry in stat_entries():
                if entry.get("type") == "pseudo":
                    continue
                for template in _stat_text_templates(entry):
                    if not template:
                        continue
                    template = str(template)
                    if ")" not in template:
                        continue
                    local_template = _LOCAL_SUFFIX_PATTERN.sub("", template)
                    if local_template != template:
                        row = (entry, _template_pattern(local_template))
                        rows.append(row)
                        shape = shape_cache.get(local_template)
                        if shape is None:
                            shape = _stat_shape(local_template)
                            shape_cache[local_template] = shape
                        index.setdefault(shape, []).append(row)
            _LOCAL_STAT_MATCHER_INDEX = _freeze_matcher_index(index)
            _LOCAL_STAT_MATCHERS = tuple(rows)
    return _LOCAL_STAT_MATCHERS


def local_stat_matcher_index() -> dict[str, tuple[tuple[dict, re.Pattern], ...]]:
    if _LOCAL_STAT_MATCHER_INDEX is None:
        local_stat_matchers()
    return _LOCAL_STAT_MATCHER_INDEX or {}


def scoped_stat_matchers(category: str) -> tuple[tuple[dict, re.Pattern], ...]:
    if category in _SCOPED_STAT_MATCHERS:
        return _SCOPED_STAT_MATCHERS[category]
    with _MATCHER_BUILD_LOCK:
        if category not in _SCOPED_STAT_MATCHERS:
            suffix_patterns = _SCOPE_SUFFIX_PATTERNS.get(category)
            if suffix_patterns is None:
                suffixes = _STAT_SCOPE_SUFFIXES.get(category, ())
                suffix_patterns = tuple(
                    re.compile(rf"\s*\({re.escape(suffix)}\)\s*$", re.IGNORECASE)
                    for suffix in suffixes
                )
            rows = []
            index: dict[str, list[tuple[dict, re.Pattern]]] = {}
            if suffix_patterns:
                shape_cache: dict[str, str] = {}
                for entry in stat_entries():
                    if entry.get("type") == "pseudo":
                        continue
                    for template in _stat_text_templates(entry):
                        if not template:
                            continue
                        template = str(template)
                        if ")" not in template:
                            continue
                        scoped_template = template
                        for suffix_pattern in suffix_patterns:
                            scoped_template = suffix_pattern.sub("", scoped_template)
                        if scoped_template != template:
                            row = (entry, _template_pattern(scoped_template))
                            rows.append(row)
                            shape = shape_cache.get(scoped_template)
                            if shape is None:
                                shape = _stat_shape(scoped_template)
                                shape_cache[scoped_template] = shape
                            index.setdefault(shape, []).append(row)
            _SCOPED_STAT_MATCHER_INDEXES[category] = _freeze_matcher_index(index)
            _SCOPED_STAT_MATCHERS[category] = tuple(rows)
    return _SCOPED_STAT_MATCHERS[category]


def scoped_stat_matcher_index(
    category: str,
) -> dict[str, tuple[tuple[dict, re.Pattern], ...]]:
    if category not in _SCOPED_STAT_MATCHER_INDEXES:
        scoped_stat_matchers(category)
    return _SCOPED_STAT_MATCHER_INDEXES.get(category, {})


def prewarm_metadata() -> None:
    """Build every local immutable lookup used by the PoE2 parser."""
    identity_index()
    unique_identities_by_base()
    stat_matchers()
    local_stat_matchers()
    for category in _STAT_SCOPE_SUFFIXES:
        scoped_stat_matchers(category)
    stat_ids()
    augment_entries()


def resolve_stat_line(
    text: str, preferred_type: str | None = None, *, prefer_local: bool = False,
) -> tuple[dict, tuple[float, ...]] | None:
    candidates = resolve_stat_line_candidates(
        text, preferred_type, include_local_variants=prefer_local,
    )
    return candidates[0] if candidates else None


@lru_cache(maxsize=4096)
def resolve_stat_line_candidates(
    text: str,
    preferred_type: str | None = None,
    *,
    include_local_variants: bool = False,
    item_category: str | None = None,
) -> tuple[tuple[dict, tuple[float, ...]], ...]:
    comparable = _MOD_SOURCE_SUFFIX_PATTERN.sub("", text.strip())
    comparable = _ROLL_RANGE_PATTERN.sub("", comparable)
    # Detailed copy can show a single-value roll annotation such as +4(5).
    # It is not part of the official Trade2 template and must be removed just
    # like a normal (min-max) annotation.
    comparable = _SINGLE_ROLL_ANNOTATION_PATTERN.sub("", comparable)
    # The English client pluralises this property while Trade2 currently keeps
    # the official template in singular form (`Has # Charm Slot`).
    comparable = _CHARM_SLOTS_PATTERN.sub("Charm Slot", comparable)
    # The Japanese Trade2 templates expose these Breach effects as
    # presence-only stats with a literal 1, unlike the in-game copy.
    for pattern in _BREACH_FIXED_DISPLAY_PATTERNS:
        comparable = pattern.sub(r"\g<1>1\g<2>", comparable)
    # Expedition Tablets expose a rolled Rare Chest count in the detailed
    # copy, while Trade2 currently publishes this as a boolean singular Stat.
    # Normalize the in-game wording to that official searchable condition.
    comparable = _EXPEDITION_RARE_CHEST_PATTERN.sub(
        "Map contains an additional Rare Chest",
        comparable,
    )
    comparable = _UNSCALABLE_JA_PATTERN.sub("", comparable)
    comparable = _UNSCALABLE_EN_PATTERN.sub("", comparable)
    # Detailed copy uses 「だけ」 and may omit 「型」; Trade2 publishes
    # a distinct fixed-value Stat ID for each ring size.
    ring = _CONTROLLED_METAMORPHOSIS_RING_JA.fullmatch(comparable.strip())
    if ring:
        size = ring[1]
        suffix = "" if size in {"特大", "巨大"} else "型"
        comparable = f"{size}{suffix}リング内のパッシブにのみ影響する"
    # The detailed client copy injects ``(...)`` where the visible Stat links
    # to an in-game glossary entry.  Trade2 metadata omits that presentation
    # marker, so remove only the exact marker before matching.
    comparable = _GLOSSARY_LINK_PATTERN.sub("", comparable)
    # From Nothing's Japanese copy can emit an empty keystone link marker.
    if comparable.endswith("範囲内のパッシブはツリーと繋げることなく割り当てることができる"):
        comparable = comparable.replace("()を中心とする範囲内", "を中心とする範囲内", 1)
    # Dagger base implicits use compact in-game wording that differs from the
    # current Trade2 templates. Bleeding is a guaranteed 100% chance, while
    # Corrupting exposes a damage roll in detailed copy even though Trade2
    # publishes only a boolean filter. Normalize only these exact base lines.
    comparable = _DAGGER_BLEEDING_JA_PATTERN.sub(
        "この武器による奇襲ヒットの出血付与確率 +100%", comparable,
    )
    comparable = _DAGGER_BLEEDING_EN_PATTERN.sub(
        "Ambushing Hits with this weapon have +100% chance to inflict Bleeding",
        comparable,
    )
    comparable = _DAGGER_CORRUPTING_JA_PATTERN.sub(
        "この武器による奇襲ヒットは穢れを付与する", comparable,
    )
    comparable = _DAGGER_CORRUPTING_EN_PATTERN.sub(
        "Ambushing Hits with this Weapon are Corrupting", comparable,
    )
    # Current Japanese detailed copy can omit the dagger-specific prefix from
    # the base implicit, and explicit affixes expose their Corrupted Blood
    # percentage even though Trade2 publishes both Stats as boolean filters.
    # The shortened implicit wording is otherwise ambiguous, so only map these
    # exact lines when the parser has already established the dagger category
    # and modifier section.
    if item_category == "dagger" and preferred_type == "implicit":
        comparable = _DAGGER_CORRUPTING_SHORT_JA_PATTERN.sub(
            "この武器による奇襲ヒットは穢れを付与する", comparable,
        )
    if item_category == "dagger" and preferred_type in {"explicit", "fractured"}:
        comparable = _DAGGER_CORRUPTING_EXPLICIT_JA_PATTERN.sub(
            "奇襲ヒットは穢れを付与する", comparable,
        )
        comparable = _DAGGER_CORRUPTING_EXPLICIT_EN_PATTERN.sub(
            "Ambushing Hits are Corrupting", comparable,
        )
    # Undying Hate's detailed Japanese copy uses a different wording from the
    # official Trade2 stat for the same third line.  Normalize only this exact
    # sentence so the preceding person name still selects the correct variant.
    comparable = comparable.replace(
        "冒涜するとこのアイテムは不安定になる",
        "冒涜化によりこのアイテムは不安定になる",
    )

    def ordered(rows):
        if not preferred_type or len(rows) <= 1:
            return tuple(rows)
        preferred = []
        other = []
        for row in rows:
            if row[0].get("type") == preferred_type:
                preferred.append(row)
            else:
                other.append(row)
        return tuple(preferred) + tuple(other)

    matcher_groups = []
    if item_category:
        matcher_groups.append((
            lambda: scoped_stat_matchers(item_category),
            scoped_stat_matcher_index(item_category),
        ))
    if include_local_variants:
        matcher_groups.append((local_stat_matchers, local_stat_matcher_index()))
    matcher_groups.append((stat_matchers, stat_matcher_index()))

    def collect(candidate: str, value_multiplier: float = 1.0):
        matches = []
        seen_ids = set()
        shape = _stat_shape(candidate)
        for _group_loader, index in matcher_groups:
            bucket = index.get(shape, ())
            if not bucket:
                continue
            for entry, pattern in ordered(bucket):
                entry_id = str(entry.get("id", ""))
                if entry_id in seen_ids:
                    continue
                match = pattern.fullmatch(candidate)
                if match:
                    seen_ids.add(entry_id)
                    matches.append((
                        entry,
                        tuple(float(value) * value_multiplier for value in match.groups()),
                    ))
        if matches:
            return matches

        # The shape index is an optimization only.  Any unforeseen wording or
        # normalization mismatch must retain the legacy full-scan behavior.
        failed_patterns = set()
        for group_loader, _index in matcher_groups:
            group_matches = []
            for entry, pattern in group_loader():
                entry_id = str(entry.get("id", ""))
                if entry_id in seen_ids or pattern in failed_patterns:
                    continue
                match = pattern.fullmatch(candidate)
                if match:
                    seen_ids.add(entry_id)
                    group_matches.append((
                        entry,
                        tuple(
                            float(value) * value_multiplier
                            for value in match.groups()
                        ),
                    ))
                else:
                    failed_patterns.add(pattern)
            if group_matches:
                matches.extend(ordered(group_matches))
        return matches

    resolved = collect(comparable)
    if not resolved:
        # EE2 stores these Trade stats in their `increased` direction and
        # registers reduced copy text as a negated matcher.  Our compact index
        # keeps only the canonical template, so reproduce that rule here.
        inverted = _REDUCED_WORD_PATTERN.sub("increased", comparable)
        inverted = inverted.replace("減少する", "増加する")
        inverted = inverted.replace("低下する", "上昇する")
        if inverted != comparable:
            resolved = collect(inverted, -1.0)
    if not resolved:
        # Ingenuity rolls Charm Charges used across zero. Trade2 publishes the
        # canonical Stat only as `reduced`, while negative rolls are rendered
        # in detailed copy as a positive `increased` value. Map that exact
        # bilingual wording back to the canonical Stat and preserve its sign.
        inverted = _CHARM_CHARGES_USED_INCREASED_JA_PATTERN.sub(
            r"チャームの使用チャージが\1%減少する", comparable,
        )
        inverted = _CHARM_CHARGES_USED_INCREASED_EN_PATTERN.sub(
            r"\1% reduced Charm Charges used", inverted,
        )
        if inverted != comparable:
            resolved = collect(inverted, -1.0)
    if not resolved:
        # Constricting Command displays the beneficial roll as fewer enemies,
        # while Trade2 exposes only the opposite-direction canonical stat:
        # `Require # additional enemies to be Surrounded`.  Preserve the
        # in-game value as a negative filter value for that Trade stat.
        inverted = _FEWER_SURROUNDED_JA_PATTERN.sub(
            r"包囲状態になるのに必要な敵の数が追加で\1体多くなる",
            comparable,
        )
        inverted = _FEWER_SURROUNDED_EN_PATTERN.sub(
            r"Require \1 additional enemies to be Surrounded",
            inverted,
        )
        if inverted != comparable:
            resolved = collect(inverted, -1.0)
    if not resolved:
        # Bonemeld's negative roll is rendered by the client as a positive
        # `slower` value, while Trade2 publishes only the canonical `faster`
        # Stat. Convert only this exact bilingual wording and keep the Trade
        # filter value negative.
        inverted = _MINION_REVIVE_SLOWER_JA_PATTERN.sub(
            r"ミニオンは\1%速く復活する", comparable,
        )
        inverted = _MINION_REVIVE_SLOWER_EN_PATTERN.sub(
            r"Minions Revive \1% faster", inverted,
        )
        if inverted != comparable:
            resolved = collect(inverted, -1.0)
    if not resolved:
        return ()
    if preferred_type and any(row[0].get("type") == preferred_type for row in resolved):
        resolved = [row for row in resolved if row[0].get("type") == preferred_type]
    else:
        first_type = resolved[0][0].get("type")
        resolved = [row for row in resolved if row[0].get("type") == first_type]
    return tuple(resolved)
