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
AUGMENT_PATH = IDENTITY_PATH.with_name("augment_index.json")
RELATED_ITEMS_PATH = IDENTITY_PATH.with_name("related_item_groups.json")

_STAT_SCOPE_SUFFIXES = {
    "jewel": ("Jewel", "ジュエル"),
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
    shape = re.sub(r"[+-](?=#)", "", shape)
    return re.sub(r"\s+", " ", shape).strip().casefold()


def _freeze_matcher_index(
    index: dict[str, list[tuple[dict, re.Pattern]]],
) -> dict[str, tuple[tuple[dict, re.Pattern], ...]]:
    return {key: tuple(value) for key, value in index.items()}


def stat_matchers() -> tuple[tuple[dict, re.Pattern], ...]:
    global _STAT_MATCHERS, _STAT_MATCHER_INDEX
    if _STAT_MATCHERS is not None:
        return _STAT_MATCHERS
    with _MATCHER_BUILD_LOCK:
        if _STAT_MATCHERS is None:
            rows = []
            index: dict[str, list[tuple[dict, re.Pattern]]] = {}
            for entry in stat_entries():
                if entry.get("type") == "pseudo":
                    continue
                for text in (entry.get("text") or {}).values():
                    if text:
                        row = (entry, _template_pattern(str(text)))
                        rows.append(row)
                        index.setdefault(_stat_shape(str(text)), []).append(row)
            _STAT_MATCHER_INDEX = _freeze_matcher_index(index)
            # Publish the matcher tuple last.  Readers use it as the ready
            # flag, so they can never observe matchers without their index.
            _STAT_MATCHERS = tuple(rows)
    return _STAT_MATCHERS


def stat_matcher_index() -> dict[str, tuple[tuple[dict, re.Pattern], ...]]:
    stat_matchers()
    return _STAT_MATCHER_INDEX or {}


@lru_cache(maxsize=1)
def stat_ids() -> frozenset[str]:
    return frozenset(str(entry.get("id", "")) for entry in stat_entries())


@lru_cache(maxsize=1)
def stat_entries() -> tuple[dict, ...]:
    """Return the bundled PoE2 Trade stat catalog in official source order."""
    payload = json.loads(STAT_PATH.read_text(encoding="utf-8"))
    return tuple(payload.get("entries", ()))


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
            for entry, _pattern in stat_matchers():
                for template in (entry.get("text") or {}).values():
                    template = str(template)
                    local_template = re.sub(
                        r"\s*\((?:Local|ローカル)\)\s*$", "", template,
                        flags=re.IGNORECASE,
                    )
                    if local_template != template:
                        row = (entry, _template_pattern(local_template))
                        rows.append(row)
                        index.setdefault(_stat_shape(local_template), []).append(row)
            _LOCAL_STAT_MATCHER_INDEX = _freeze_matcher_index(index)
            _LOCAL_STAT_MATCHERS = tuple(rows)
    return _LOCAL_STAT_MATCHERS


def local_stat_matcher_index() -> dict[str, tuple[tuple[dict, re.Pattern], ...]]:
    local_stat_matchers()
    return _LOCAL_STAT_MATCHER_INDEX or {}


def scoped_stat_matchers(category: str) -> tuple[tuple[dict, re.Pattern], ...]:
    if category in _SCOPED_STAT_MATCHERS:
        return _SCOPED_STAT_MATCHERS[category]
    with _MATCHER_BUILD_LOCK:
        if category not in _SCOPED_STAT_MATCHERS:
            suffixes = _STAT_SCOPE_SUFFIXES.get(category, ())
            rows = []
            index: dict[str, list[tuple[dict, re.Pattern]]] = {}
            for entry, _pattern in stat_matchers():
                for template in (entry.get("text") or {}).values():
                    template = str(template)
                    scoped_template = template
                    for suffix in suffixes:
                        scoped_template = re.sub(
                            rf"\s*\({re.escape(suffix)}\)\s*$", "", scoped_template,
                            flags=re.IGNORECASE,
                        )
                    if scoped_template != template:
                        row = (entry, _template_pattern(scoped_template))
                        rows.append(row)
                        index.setdefault(_stat_shape(scoped_template), []).append(row)
            _SCOPED_STAT_MATCHER_INDEXES[category] = _freeze_matcher_index(index)
            _SCOPED_STAT_MATCHERS[category] = tuple(rows)
    return _SCOPED_STAT_MATCHERS[category]


def scoped_stat_matcher_index(
    category: str,
) -> dict[str, tuple[tuple[dict, re.Pattern], ...]]:
    scoped_stat_matchers(category)
    return _SCOPED_STAT_MATCHER_INDEXES.get(category, {})


def prewarm_metadata() -> None:
    """Build every local immutable lookup used by the PoE2 parser."""
    identity_index()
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
    comparable = re.sub(
        r"\s*\((?:implicit|explicit|enchant|rune|sanctified|desecrated|fractured|crafted)[^)]*\)\s*$",
        "", text.strip(), flags=re.IGNORECASE,
    )
    comparable = re.sub(r"\((?:[^()]*)-[^()]*\)", "", comparable)
    # Detailed copy can show a single-value roll annotation such as +4(5).
    # It is not part of the official Trade2 template and must be removed just
    # like a normal (min-max) annotation.
    comparable = re.sub(r"(?<=\d)\([+-]?\d+(?:\.\d+)?\)", "", comparable)
    # The English client pluralises this property while Trade2 currently keeps
    # the official template in singular form (`Has # Charm Slot`).
    comparable = re.sub(r"\bCharm Slots\b", "Charm Slot", comparable)
    # Trade2's Japanese Stat metadata currently fixes this Breach Tablet line
    # at `1体`, while detailed in-game copy exposes the actual 1-3 roll.  The
    # Trade stat itself is boolean (no numeric value), so normalize only the
    # displayed roll to the official template instead of reporting it as
    # unresolved metadata.
    comparable = re.sub(
        r"^(マップの不安定なブリーチは安定化した後レアモンスターが追加で)\d+(体スポーンする)$",
        r"\g<1>1\g<2>",
        comparable,
    )
    # Expedition Tablets expose a rolled Rare Chest count in the detailed
    # copy, while Trade2 currently publishes this as a boolean singular Stat.
    # Normalize the in-game wording to that official searchable condition.
    comparable = re.sub(
        r"^マップにレアのチェストが追加で\d+個出現する$",
        "Map contains an additional Rare Chest",
        comparable,
    )
    comparable = re.sub(r"\s*[—-]\s*スケールできない値\s*$", "", comparable)
    comparable = re.sub(r"\s*[—-]\s*Unscalable Value\s*$", "", comparable, flags=re.IGNORECASE)
    # Undying Hate's detailed Japanese copy uses a different wording from the
    # official Trade2 stat for the same third line.  Normalize only this exact
    # sentence so the preceding person name still selects the correct variant.
    comparable = comparable.replace(
        "冒涜するとこのアイテムは不安定になる",
        "冒涜化によりこのアイテムは不安定になる",
    )
    def ordered(rows):
        if not preferred_type:
            return tuple(rows)
        return tuple(
            row for row in rows if row[0].get("type") == preferred_type
        ) + tuple(
            row for row in rows if row[0].get("type") != preferred_type
        )

    matcher_groups = []
    if item_category:
        matcher_groups.append((
            ordered(scoped_stat_matchers(item_category)),
            scoped_stat_matcher_index(item_category),
        ))
    if include_local_variants:
        matcher_groups.append((
            ordered(local_stat_matchers()), local_stat_matcher_index(),
        ))
    matcher_groups.append((ordered(stat_matchers()), stat_matcher_index()))
    full_candidate_matchers = tuple(
        row for rows, _index in matcher_groups for row in rows
    )

    def indexed_matchers(candidate: str):
        shape = _stat_shape(candidate)
        selected = []
        for _rows, index in matcher_groups:
            selected.extend(ordered(index.get(shape, ())))
        return tuple(selected) or full_candidate_matchers

    def collect(candidate: str, value_multiplier: float = 1.0):
        matches = []
        seen_ids = set()
        candidates = indexed_matchers(candidate)
        for entry, pattern in candidates:
            match = pattern.fullmatch(candidate)
            entry_id = str(entry.get("id", ""))
            if match and entry_id not in seen_ids:
                seen_ids.add(entry_id)
                matches.append((
                    entry,
                    tuple(float(value) * value_multiplier for value in match.groups()),
                ))
        # The shape index is an optimization only.  Any unforeseen wording or
        # normalization mismatch must retain the legacy full-scan behavior.
        if not matches and candidates is not full_candidate_matchers:
            for entry, pattern in full_candidate_matchers:
                match = pattern.fullmatch(candidate)
                entry_id = str(entry.get("id", ""))
                if match and entry_id not in seen_ids:
                    seen_ids.add(entry_id)
                    matches.append((
                        entry,
                        tuple(
                            float(value) * value_multiplier
                            for value in match.groups()
                        ),
                    ))
        return matches

    resolved = collect(comparable)
    if not resolved:
        # EE2 stores these Trade stats in their `increased` direction and
        # registers reduced copy text as a negated matcher.  Our compact index
        # keeps only the canonical template, so reproduce that rule here.
        inverted = re.sub(r"\breduced\b", "increased", comparable, flags=re.IGNORECASE)
        inverted = inverted.replace("減少する", "増加する")
        inverted = inverted.replace("低下する", "上昇する")
        if inverted != comparable:
            resolved = collect(inverted, -1.0)
    if not resolved:
        # Constricting Command displays the beneficial roll as fewer enemies,
        # while Trade2 exposes only the opposite-direction canonical stat:
        # `Require # additional enemies to be Surrounded`.  Preserve the
        # in-game value as a negative filter value for that Trade stat.
        inverted = re.sub(
            r"^包囲状態になるのに必要な敵の数が(\d+(?:\.\d+)?)体少なくなる$",
            r"包囲状態になるのに必要な敵の数が追加で\1体多くなる",
            comparable,
        )
        inverted = re.sub(
            r"^Require (\d+(?:\.\d+)?) fewer enemies to be Surrounded$",
            r"Require \1 additional enemies to be Surrounded",
            inverted,
            flags=re.IGNORECASE,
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
