"""Pure matching logic for PoE2 Desecration Reveal modifier tiers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import combinations, permutations
from pathlib import Path

DATA_PATH = (
    Path(__file__).resolve().parents[3]
    / "data" / "poetore" / "poe2" / "desecration_tiers.json"
)
NUMBER_RE = r"[+-]?\d+(?:\.\d+)?"
TEMPLATE_NUMBER_RE = re.compile(rf"#|{NUMBER_RE}")
RESCUE_REASONS = {"fixed_number_rescue", "short_text_rescue"}
TierValue = int | tuple[int, ...] | None


@dataclass(frozen=True)
class AffixTierOption:
    affix: str
    tier: TierValue
    range_labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class TierResolution:
    tier: int | None
    tier_candidates: tuple[int, ...] = ()
    mod_ids: tuple[str, ...] = ()
    profile_ids: tuple[str, ...] = ()
    range_labels: tuple[str, ...] = ()
    affix_options: tuple[AffixTierOption, ...] = ()
    reason: str = "unknown"


@dataclass(frozen=True)
class FuzzyTierResolution(TierResolution):
    score: float | None = None


@dataclass(frozen=True)
class RevealResolution:
    categories: tuple[str, ...]
    tiers_by_category: dict[str, tuple[TierValue, ...]]
    observed_texts: tuple[str, ...]

    @property
    def needs_category_choice(self) -> bool:
        return len(set(self.tiers_by_category.values())) > 1

    @property
    def tiers(self) -> tuple[TierValue, ...] | None:
        unique = set(self.tiers_by_category.values())
        return next(iter(unique)) if len(unique) == 1 else None


@lru_cache(maxsize=1)
def tier_data() -> dict:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=4096)
def _visible_template(template: str) -> str:
    return re.sub(r"\s*\((?:Local|ローカル)\)\s*$", "", template, flags=re.IGNORECASE)


def _display_number(value: float) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _part_templates(part: dict, language: str = "ja") -> tuple[str, ...]:
    """Return the current official template followed by reviewed legacy text."""
    templates = [str(part["text"][language])]
    templates.extend(str(value) for value in (
        (part.get("text_aliases") or {}).get(language) or ()
    ))
    return tuple(dict.fromkeys(templates))


def _entry_range_labels(
    entry: dict, observed_lines: tuple[str, ...] = (),
) -> tuple[str, ...]:
    labels: list[str] = []
    parts = tuple(entry.get("parts", ()))
    if observed_lines and len(parts) == len(observed_lines):
        ranked = []
        for ordered in permutations(parts):
            scores = [_part_score(part, line) for part, line in zip(ordered, observed_lines)]
            if all(score is not None for score in scores):
                ranked.append((sum(scores), ordered))
        if ranked:
            parts = max(ranked, key=lambda item: item[0])[1]
    for part in parts:
        ranges = part.get("ranges")
        if ranges is None:
            return ()
        template = _visible_template(str(part["text"]["ja"]))
        suffixes = [
            "%" if tail.lstrip().startswith("%") else ""
            for tail in template.split("#")[1:]
        ]
        if len(suffixes) != len(ranges):
            return ()
        for (low, high), suffix in zip(ranges, suffixes):
            low_text = _display_number(low)
            high_text = _display_number(high)
            value = low_text if low_text == high_text else f"{low_text}–{high_text}"
            labels.append(f"{value}{suffix}")
    return tuple(labels)


def _shared_range_labels(
    entries, observed_lines: tuple[str, ...] = (),
) -> tuple[str, ...]:
    unique = {entry["mod_id"]: entry for entry in entries}
    labels = {
        _entry_range_labels(entry, observed_lines) for entry in unique.values()
    }
    return next(iter(labels)) if len(labels) == 1 else ()


def _stat_identity(entry: dict) -> tuple[str, ...]:
    """Treat prefix/suffix records for the same displayed stat as one effect."""
    return tuple(sorted(str(part.get("stat_id", "")) for part in entry.get("parts", ())))


def _affix_options(
    matches: list[tuple[dict, int]], observed_lines: tuple[str, ...],
) -> tuple[AffixTierOption, ...]:
    """Keep indistinguishable Prefix/Suffix rows linked to their own tiers."""
    signatures = {
        tuple(sorted(
            _visible_template(str(part["text"]["ja"]))
            for part in entry.get("parts", ())
        ))
        for entry, _tier in matches
    }
    if len(signatures) != 1:
        return ()
    by_affix: dict[str, list[tuple[dict, int]]] = {}
    for entry, tier in matches:
        affix = str(entry.get("type", "")).casefold()
        if affix in {"prefix", "suffix"}:
            by_affix.setdefault(affix, []).append((entry, int(tier)))
    if not {"prefix", "suffix"} <= set(by_affix):
        return ()
    options = []
    for affix in ("prefix", "suffix"):
        rows = by_affix[affix]
        tiers = tuple(sorted({tier for _entry, tier in rows}))
        tier_value: TierValue = tiers[0] if len(tiers) == 1 else tiers
        options.append(AffixTierOption(
            affix=affix,
            tier=tier_value,
            range_labels=_shared_range_labels(
                (entry for entry, _tier in rows), observed_lines,
            ),
        ))
    return tuple(options)


@lru_cache(maxsize=4096)
def _line_pattern(template: str) -> re.Pattern:
    template = _visible_template(template).strip()
    pieces = re.split(r"(\#)", template)
    pattern = ""
    for piece in pieces:
        if piece == "#":
            pattern += f"({NUMBER_RE})"
        else:
            escaped = re.escape(piece)
            escaped = escaped.replace(r"\ ", r"\s*")
            pattern += escaped
    return re.compile(rf"^{pattern}$", re.IGNORECASE)


def _match_part(part: dict, line: str) -> bool:
    ranges = part.get("ranges")
    if ranges is None:
        return False
    for template in _part_templates(part):
        match = _line_pattern(template).fullmatch(line.strip())
        if not match or len(match.groups()) != len(ranges):
            continue
        values = [float(value) for value in match.groups()]
        if all(
            float(low) <= value <= float(high)
            for value, (low, high) in zip(values, ranges)
        ):
            return True
    return False


def _entry_matches(entry: dict, lines: tuple[str, ...]) -> bool:
    parts = entry.get("parts", ())
    if len(parts) != len(lines):
        return False
    used: set[int] = set()

    def assign(part_index: int) -> bool:
        if part_index == len(parts):
            return True
        for line_index, line in enumerate(lines):
            if line_index in used or not _match_part(parts[part_index], line):
                continue
            used.add(line_index)
            if assign(part_index + 1):
                return True
            used.remove(line_index)
        return False

    return assign(0)


@lru_cache(maxsize=16384)
def _score_key(text: str) -> str:
    text = _visible_template(text)
    return re.sub(r"[^#%+\-.0-9a-zぁ-んァ-ヶ一-龯ー]", "", text.casefold())


@lru_cache(maxsize=4096)
def _template_number_tokens(template: str) -> tuple[tuple[int, int, str], ...]:
    visible = _visible_template(template)
    return tuple(
        (token.start(), token.end(), token.group())
        for token in TEMPLATE_NUMBER_RE.finditer(visible)
    )


@lru_cache(maxsize=16384)
def _observed_number_tokens(observed: str) -> tuple[tuple[int, int, str], ...]:
    return tuple(
        (token.start(), token.end(), token.group())
        for token in re.finditer(NUMBER_RE, observed)
    )


def _numeric_skeleton(
    template: str, observed: str, ranges: list,
    *, allow_fixed_mismatch: bool = False,
) -> tuple[str, str, int] | None:
    """Pair observed numbers with literal numbers or # slots in the template."""
    template = _visible_template(template)
    # Windows OCR may insert spaces between every Japanese character and even
    # between a numeric sign and its digits (for example ``回 避 カ + 13``).
    # Whitespace is not meaningful in the Trade templates, so remove it before
    # tokenizing numbers. This keeps ``+ 13`` attached as the signed value.
    observed = re.sub(r"\s+", "", observed)
    template_tokens = _template_number_tokens(template)
    observed_tokens = _observed_number_tokens(observed)
    if len(template_tokens) != len(observed_tokens):
        return None
    if sum(raw == "#" for _start, _end, raw in template_tokens) != len(ranges):
        return None

    expected_parts: list[str] = []
    actual_parts: list[str] = []
    expected_cursor = actual_cursor = range_index = fixed_mismatches = 0
    for expected_token, actual_token in zip(template_tokens, observed_tokens):
        expected_start, expected_end, expected_raw = expected_token
        actual_start, actual_end, actual_raw = actual_token
        expected_parts.append(template[expected_cursor:expected_start])
        actual_parts.append(observed[actual_cursor:actual_start])
        if expected_raw == "#":
            value = float(actual_raw)
            low, high = ranges[range_index]
            if not float(low) <= value <= float(high):
                return None
            range_index += 1
            expected_parts.append("#")
            # A leading + is part of the captured numeric value in OCR text,
            # while Trade templates commonly express the same slot as bare #.
            # Numeric range validation above already preserves sign semantics.
            actual_parts.append("#")
        else:
            expected_value = float(expected_raw)
            actual_value = float(actual_raw)
            if expected_value != actual_value:
                fixed_mismatches += 1
                if not allow_fixed_mismatch:
                    return None
            expected_parts.append(expected_raw)
            actual_parts.append(actual_raw)
        expected_cursor = expected_end
        actual_cursor = actual_end
    expected_parts.append(template[expected_cursor:])
    actual_parts.append(observed[actual_cursor:])
    return (
        _score_key("".join(expected_parts)),
        _score_key("".join(actual_parts)),
        fixed_mismatches,
    )


def _part_analysis(
    part: dict, observed: str, *, allow_fixed_mismatch: bool = False,
) -> tuple[float, int] | None:
    ranges = part.get("ranges")
    if ranges is None:
        return None
    candidates = []
    for template in _part_templates(part):
        skeleton = _numeric_skeleton(
            template, observed, ranges,
            allow_fixed_mismatch=allow_fixed_mismatch,
        )
        if skeleton is None:
            continue
        expected, actual, fixed_mismatches = skeleton
        if expected and actual:
            candidates.append((
                SequenceMatcher(None, expected, actual).ratio(), fixed_mismatches,
            ))
    return max(candidates, default=None, key=lambda value: value[0])


def _part_score(part: dict, observed: str) -> float | None:
    analysis = _part_analysis(part, observed)
    return analysis[0] if analysis else None


def _entry_analysis(
    entry: dict, lines: tuple[str, ...], *, allow_fixed_mismatch: bool = False,
) -> tuple[float, int] | None:
    parts = entry.get("parts", ())
    if len(parts) != len(lines):
        return None
    best = None
    for ordered in permutations(lines):
        analyses = [
            _part_analysis(part, line, allow_fixed_mismatch=allow_fixed_mismatch)
            for part, line in zip(parts, ordered)
        ]
        if any(analysis is None for analysis in analyses):
            continue
        score = sum(analysis[0] for analysis in analyses) / len(analyses)
        mismatch_count = sum(analysis[1] for analysis in analyses)
        candidate = (score, mismatch_count)
        best = candidate if best is None or candidate[0] > best[0] else best
    return best


def _entry_score(entry: dict, lines: tuple[str, ...]) -> float | None:
    analysis = _entry_analysis(entry, lines)
    return analysis[0] if analysis else None


def _fixed_number_rescue_score(entry: dict, lines: tuple[str, ...]) -> float | None:
    parts = entry.get("parts", ())
    if len(parts) != len(lines):
        return None
    best = None
    for ordered in permutations(lines):
        scores = []
        mismatch_count = 0
        for part, line in zip(parts, ordered):
            ranges = part.get("ranges")
            if ranges is None:
                break
            analyses = [
                _numeric_skeleton(
                    template, line, ranges, allow_fixed_mismatch=True,
                )
                for template in _part_templates(part)
            ]
            analyses = [analysis for analysis in analyses if analysis is not None]
            if not analyses:
                break
            skeleton = max(
                analyses,
                key=lambda value: SequenceMatcher(None, value[0], value[1]).ratio(),
            )
            expected, actual, mismatches = skeleton
            # Rescue only a numeric OCR error. Any nonnumeric difference must
            # use the separate short-text path or remain unresolved.
            if re.sub(NUMBER_RE, "#", expected) != re.sub(NUMBER_RE, "#", actual):
                break
            scores.append(SequenceMatcher(None, expected, actual).ratio())
            mismatch_count += mismatches
        else:
            if mismatch_count:
                combined = sum(scores) / len(scores)
                best = combined if best is None else max(best, combined)
    return best


def _edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for left_index, left_char in enumerate(left, 1):
        current = [left_index]
        for right_index, right_char in enumerate(right, 1):
            current.append(min(
                current[-1] + 1,
                previous[right_index] + 1,
                previous[right_index - 1] + (left_char != right_char),
            ))
        previous = current
    return previous[-1]


def _short_text_score(entry: dict, lines: tuple[str, ...]) -> float | None:
    parts = entry.get("parts", ())
    if len(parts) != len(lines):
        return None
    best = None
    for ordered in permutations(lines):
        scores = []
        changed_short_parts = 0
        for part, line in zip(parts, ordered):
            ranges = part.get("ranges")
            if ranges is None:
                break
            analyses = [
                _numeric_skeleton(template, line, ranges)
                for template in _part_templates(part)
            ]
            analyses = [analysis for analysis in analyses if analysis is not None]
            if not analyses:
                break
            skeleton = min(
                analyses, key=lambda value: _edit_distance(value[0], value[1]),
            )
            expected, actual, _mismatches = skeleton
            distance = _edit_distance(expected, actual)
            if distance == 0:
                scores.append(1.0)
                continue
            if distance != 1 or len(expected) > 12:
                break
            changed_short_parts += 1
            scores.append(1 - (1 / max(len(expected), len(actual), 1)))
        else:
            # Only one short line may be repaired. Every other line in a
            # compound modifier must remain an exact textual/numeric match.
            if changed_short_parts == 1:
                combined = sum(scores) / len(scores)
                best = combined if best is None else max(best, combined)
    return best


def _normalized_lines(lines: str | tuple[str, ...] | list[str]) -> tuple[str, ...]:
    source = lines.splitlines() if isinstance(lines, str) else lines
    return tuple(str(line).strip() for line in source if str(line).strip())


@lru_cache(maxsize=4096)
def _soft_wrap_layouts(lines: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    """Return contiguous line joins while preferring the original OCR layout."""
    if len(lines) <= 1:
        return (lines,)
    layouts = [lines]
    boundaries = range(1, len(lines))
    maximum_parts = max(
        len(entry.get("parts", ())) for entry in tier_data()["entries"]
    )
    for group_count in range(min(len(lines) - 1, maximum_parts), 0, -1):
        for cuts in combinations(boundaries, group_count - 1):
            edges = (0, *cuts, len(lines))
            layouts.append(tuple(
                "".join(lines[edges[index]:edges[index + 1]])
                for index in range(group_count)
            ))
    return tuple(dict.fromkeys(layouts))


def _profile_category(profile: dict) -> str:
    """Return the concrete PoE2 equipment category represented by a profile."""
    category = str(profile["category"])
    if category == "staff" and "warstaff" in profile.get("tags", ()):
        return "quarterstaff"
    return category


@dataclass(frozen=True)
class _IndexedEntry:
    entry: dict
    profiles_by_category: tuple[tuple[str, tuple[tuple[str, int], ...]], ...]


@lru_cache(maxsize=1)
def _matching_index() -> dict[tuple[int, int], tuple[_IndexedEntry, ...]]:
    """Index immutable tier rows by structural shape before fuzzy scoring."""
    payload = tier_data()
    category_by_profile = {
        str(profile["id"]): _profile_category(profile)
        for profile in payload["profiles"]
    }
    buckets: dict[tuple[int, int], list[_IndexedEntry]] = {}
    for entry in payload["entries"]:
        parts = tuple(entry.get("parts", ()))
        number_count = sum(
            len(_template_number_tokens(str(part["text"]["ja"])))
            for part in parts
        )
        profiles: dict[str, list[tuple[str, int]]] = {}
        for profile_id, tier in entry.get("profile_tiers", {}).items():
            category = category_by_profile.get(str(profile_id))
            if category is None:
                continue
            profiles.setdefault(category, []).append((str(profile_id), int(tier)))
        indexed = _IndexedEntry(
            entry=entry,
            profiles_by_category=tuple(
                (category, tuple(rows)) for category, rows in profiles.items()
            ),
        )
        buckets.setdefault((len(parts), number_count), []).append(indexed)
    return {shape: tuple(entries) for shape, entries in buckets.items()}


def _candidate_entries(lines: tuple[str, ...]) -> tuple[_IndexedEntry, ...]:
    number_count = sum(len(_observed_number_tokens(line)) for line in lines)
    return _matching_index().get((len(lines), number_count), ())


@lru_cache(maxsize=1)
def available_categories() -> tuple[str, ...]:
    return tuple(sorted({_profile_category(profile) for profile in tier_data()["profiles"]}))


def resolve_desecration_choice(
    lines: str | tuple[str, ...] | list[str], category: str,
) -> TierResolution:
    """Resolve one Reveal choice; ambiguous results are never guessed."""
    normalized_lines = _normalized_lines(lines)
    payload = tier_data()
    profile_ids = {
        profile["id"] for profile in payload["profiles"]
        if _profile_category(profile) == category
    }
    matches: list[tuple[dict, str, int]] = []
    for entry in payload["entries"]:
        if not _entry_matches(entry, normalized_lines):
            continue
        for profile_id, tier in entry["profile_tiers"].items():
            if profile_id in profile_ids:
                matches.append((entry, profile_id, int(tier)))
    if not matches:
        return TierResolution(tier=None, reason="no_match")
    tiers = {tier for _entry, _profile, tier in matches}
    mod_ids = tuple(sorted({entry["mod_id"] for entry, _profile, _tier in matches}))
    stat_identities = {_stat_identity(entry) for entry, _profile, _tier in matches}
    matched_profiles = tuple(sorted({profile for _entry, profile, _tier in matches}))
    affix_options = _affix_options(
        [(entry, tier) for entry, _profile, tier in matches], normalized_lines,
    )
    if len(tiers) != 1:
        if len(stat_identities) == 1:
            return TierResolution(
                tier=None, tier_candidates=tuple(sorted(tiers)), mod_ids=mod_ids,
                profile_ids=matched_profiles, affix_options=affix_options,
                reason="multiple_tiers",
            )
        return TierResolution(
            tier=None, mod_ids=mod_ids, profile_ids=matched_profiles,
            reason="category_dependent",
        )
    return TierResolution(
        tier=next(iter(tiers)), mod_ids=mod_ids,
        profile_ids=matched_profiles,
        range_labels=_shared_range_labels(
            (entry for entry, _profile, _tier in matches), normalized_lines,
        ),
        affix_options=affix_options,
        reason="matched",
    )


def _finalize_fuzzy_candidates(
    candidates: list[tuple[float, dict, str, int]],
    normalized_lines: tuple[str, ...], reason: str, ambiguity_margin: float,
) -> FuzzyTierResolution:
    best_score = max(row[0] for row in candidates)
    finalists = [row for row in candidates if best_score - row[0] <= ambiguity_margin]
    tiers = {row[3] for row in finalists}
    mod_ids = tuple(sorted({row[1]["mod_id"] for row in finalists}))
    stat_identities = {_stat_identity(row[1]) for row in finalists}
    profiles = tuple(sorted({row[2] for row in finalists}))
    affix_options = _affix_options(
        [(row[1], row[3]) for row in finalists], normalized_lines,
    )
    if len(stat_identities) != 1:
        return FuzzyTierResolution(
            tier=None, mod_ids=mod_ids, profile_ids=profiles,
            reason="ambiguous", score=round(best_score, 4),
        )
    if len(tiers) != 1:
        return FuzzyTierResolution(
            tier=None, tier_candidates=tuple(sorted(tiers)), mod_ids=mod_ids,
            profile_ids=profiles, affix_options=affix_options,
            reason="multiple_tiers",
            score=round(best_score, 4),
        )
    return FuzzyTierResolution(
        tier=next(iter(tiers)), mod_ids=mod_ids, profile_ids=profiles,
        range_labels=_shared_range_labels(
            (row[1] for row in finalists), normalized_lines,
        ),
        affix_options=affix_options,
        reason=reason, score=round(best_score, 4),
    )


@lru_cache(maxsize=512)
def _resolve_desecration_choices_fuzzy_layout_cached(
    normalized_lines: tuple[str, ...], categories: tuple[str, ...],
    minimum_score: float, ambiguity_margin: float,
) -> tuple[tuple[str, FuzzyTierResolution], ...]:
    """Score each tier row once, then project the result to every category."""
    ordered_categories = tuple(dict.fromkeys(categories))
    unresolved = set(ordered_categories)
    resolved: dict[str, FuzzyTierResolution] = {}
    entries = _candidate_entries(normalized_lines)

    # Exact rows take precedence. Safe short-text candidates are then checked
    # before the broad fuzzy matcher so ambiguous abbreviations cannot be
    # guessed as a single stat by similarity alone.
    for mode in ("exact", "short_text_rescue", "matched", "fixed_number_rescue"):
        rows_by_category: dict[str, list[tuple[float, dict, str, int]]] = {
            category: [] for category in unresolved
        }
        for indexed in entries:
            relevant = [
                (category, profiles)
                for category, profiles in indexed.profiles_by_category
                if category in unresolved
            ]
            if not relevant:
                continue
            if mode == "exact":
                score = _entry_score(indexed.entry, normalized_lines)
                if score != 1.0:
                    continue
            elif mode == "matched":
                score = _entry_score(indexed.entry, normalized_lines)
                if score is None or score < minimum_score:
                    continue
            elif mode == "fixed_number_rescue":
                score = _fixed_number_rescue_score(indexed.entry, normalized_lines)
                if score is None:
                    continue
            else:
                score = _short_text_score(indexed.entry, normalized_lines)
                if score is None:
                    continue
            for category, profiles in relevant:
                rows_by_category[category].extend(
                    (score, indexed.entry, profile_id, tier)
                    for profile_id, tier in profiles
                )

        newly_resolved = []
        for category in ordered_categories:
            candidates = rows_by_category.get(category, ())
            if not candidates:
                continue
            reason = "matched" if mode == "exact" else mode
            final_margin = 1.0 if mode == "short_text_rescue" else ambiguity_margin
            resolved[category] = _finalize_fuzzy_candidates(
                list(candidates), normalized_lines, reason, final_margin,
            )
            newly_resolved.append(category)
        unresolved.difference_update(newly_resolved)
        if not unresolved:
            break

    no_match = FuzzyTierResolution(tier=None, reason="no_match", score=None)
    return tuple(
        (category, resolved.get(category, no_match))
        for category in ordered_categories
    )


def _resolved_identity(result: FuzzyTierResolution) -> tuple | None:
    tier_value: TierValue = result.tier
    if tier_value is None and result.tier_candidates:
        tier_value = result.tier_candidates
    if tier_value is None:
        return None
    return tier_value, result.mod_ids


@lru_cache(maxsize=512)
def _resolve_desecration_choices_fuzzy_cached(
    normalized_lines: tuple[str, ...], categories: tuple[str, ...],
    minimum_score: float, ambiguity_margin: float,
) -> tuple[tuple[str, FuzzyTierResolution], ...]:
    """Resolve OCR text, safely rejoining visual line wraps when required."""
    layouts = _soft_wrap_layouts(normalized_lines)
    by_layout = tuple(dict(_resolve_desecration_choices_fuzzy_layout_cached(
        layout, categories, minimum_score, ambiguity_margin,
    )) for layout in layouts)
    merged = []
    for category in categories:
        original = by_layout[0][category]
        if _resolved_identity(original) is not None:
            merged.append((category, original))
            continue
        candidates = [
            (layout, results[category])
            for layout, results in zip(layouts[1:], by_layout[1:])
            if _resolved_identity(results[category]) is not None
        ]
        if not candidates:
            merged.append((category, original))
            continue
        best_score = max(result.score or 0 for _layout, result in candidates)
        finalists = [
            (layout, result) for layout, result in candidates
            if best_score - (result.score or 0) <= ambiguity_margin
        ]
        identities = {
            _resolved_identity(result) for _layout, result in finalists
        }
        if len(identities) != 1:
            merged.append((category, FuzzyTierResolution(
                tier=None,
                mod_ids=tuple(sorted({
                    mod_id for _layout, result in finalists
                    for mod_id in result.mod_ids
                })),
                profile_ids=tuple(sorted({
                    profile_id for _layout, result in finalists
                    for profile_id in result.profile_ids
                })),
                reason="ambiguous", score=round(best_score, 4),
            )))
            continue
        # With equal evidence, preserve as many original OCR lines as possible.
        chosen = max(finalists, key=lambda row: (
            row[1].score or 0, len(row[0]),
        ))[1]
        merged.append((category, chosen))
    return tuple(merged)


def resolve_desecration_choices_fuzzy(
    lines: str | tuple[str, ...] | list[str],
    categories: tuple[str, ...] | list[str] | None = None,
    *, minimum_score: float = 0.78, ambiguity_margin: float = 0.035,
) -> dict[str, FuzzyTierResolution]:
    """Resolve one OCR text for all categories without repeated database scans."""
    normalized_lines = _normalized_lines(lines)
    category_pool = tuple(categories) if categories is not None else available_categories()
    return dict(_resolve_desecration_choices_fuzzy_cached(
        normalized_lines, category_pool, minimum_score, ambiguity_margin,
    ))


def resolve_desecration_choice_fuzzy(
    lines: str | tuple[str, ...] | list[str], category: str,
    *, minimum_score: float = 0.78, ambiguity_margin: float = 0.035,
) -> FuzzyTierResolution:
    """Resolve OCR text while keeping numeric values strict and never guessing."""
    return resolve_desecration_choices_fuzzy(
        lines, (category,), minimum_score=minimum_score,
        ambiguity_margin=ambiguity_margin,
    )[category]


def resolve_desecration_reveal(
    observed_texts: tuple[str, ...] | list[str],
    categories: tuple[str, ...] | list[str] | None = None,
) -> RevealResolution:
    """Find categories that can explain all three choices and their tier tuples."""
    texts = tuple(str(text).strip() for text in observed_texts)
    candidates = tuple(categories) if categories is not None else available_categories()
    by_text = tuple(resolve_desecration_choices_fuzzy(text, candidates) for text in texts)
    tiers_by_category: dict[str, tuple[TierValue, ...]] = {}
    for category in candidates:
        resolutions = tuple(results[category] for results in by_text)
        if all(result.tier is not None or result.tier_candidates for result in resolutions):
            tiers_by_category[category] = tuple(
                result.tier if result.tier is not None else result.tier_candidates
                for result in resolutions
            )
    return RevealResolution(
        categories=tuple(tiers_by_category), tiers_by_category=tiers_by_category,
        observed_texts=texts,
    )
