from unittest.mock import patch

from src.poetore.poe2 import metadata


def _signature(rows):
    return tuple(
        (str(entry.get("id", "")), tuple(values))
        for entry, values in rows
    )


def test_shape_index_matches_legacy_full_scan_for_representative_templates():
    matchers = metadata.stat_matchers()
    templates = []
    seen = set()
    for entry, _pattern in matchers[::97]:
        for template in (entry.get("text") or {}).values():
            candidate = str(template).replace("#", "17")
            if candidate not in seen:
                seen.add(candidate)
                templates.append(candidate)

    assert len(templates) >= 100
    metadata.resolve_stat_line_candidates.cache_clear()
    indexed = {
        text: _signature(metadata.resolve_stat_line_candidates(text))
        for text in templates
    }

    metadata.resolve_stat_line_candidates.cache_clear()
    with patch.object(metadata, "stat_matcher_index", return_value={}):
        legacy = {
            text: _signature(metadata.resolve_stat_line_candidates(text))
            for text in templates
        }
    metadata.resolve_stat_line_candidates.cache_clear()

    assert indexed == legacy


def test_index_miss_falls_back_to_legacy_scan():
    text = "+37 to maximum Life"
    metadata.resolve_stat_line_candidates.cache_clear()
    expected = _signature(metadata.resolve_stat_line_candidates(text))
    metadata.resolve_stat_line_candidates.cache_clear()

    with patch.object(
        metadata,
        "stat_matcher_index",
        return_value={
            metadata._stat_shape(text): (metadata.stat_matchers()[0],),
        },
    ):
        actual = _signature(metadata.resolve_stat_line_candidates(text))
    metadata.resolve_stat_line_candidates.cache_clear()

    assert actual == expected


def test_index_preserves_preferred_type_ordering():
    text = "Minions deal 17% increased Damage"
    metadata.resolve_stat_line_candidates.cache_clear()
    indexed = _signature(
        metadata.resolve_stat_line_candidates(text, preferred_type="explicit"),
    )
    metadata.resolve_stat_line_candidates.cache_clear()

    with patch.object(metadata, "stat_matcher_index", return_value={}):
        legacy = _signature(
            metadata.resolve_stat_line_candidates(text, preferred_type="explicit"),
        )
    metadata.resolve_stat_line_candidates.cache_clear()

    assert indexed
    assert indexed == legacy


def test_index_hit_skips_full_matcher_scan():
    # Ensure indexes are warmed first.
    metadata.prewarm_metadata()
    metadata.resolve_stat_line_candidates.cache_clear()

    cases = (
        ("+37 to maximum Life", "explicit", False, None),
        ("敵を倒した時にマナの1%を回復する", "explicit", False, "jewel"),
        ("アーマーが50%増加する", "explicit", True, "helmet"),
    )
    expected = {
        case: _signature(
            metadata.resolve_stat_line_candidates(
                case[0],
                case[1],
                include_local_variants=case[2],
                item_category=case[3],
            )
        )
        for case in cases
    }
    metadata.resolve_stat_line_candidates.cache_clear()

    def _fail(*_args, **_kwargs):
        raise AssertionError("full matcher scan must not run when shape index hits")

    with (
        patch.object(metadata, "stat_matchers", side_effect=_fail),
        patch.object(metadata, "local_stat_matchers", side_effect=_fail),
        patch.object(metadata, "scoped_stat_matchers", side_effect=_fail),
    ):
        actual = {
            case: _signature(
                metadata.resolve_stat_line_candidates(
                    case[0],
                    case[1],
                    include_local_variants=case[2],
                    item_category=case[3],
                )
            )
            for case in cases
        }
    metadata.resolve_stat_line_candidates.cache_clear()

    for case in cases:
        assert expected[case]
        assert actual[case] == expected[case]


def test_parity_across_scoped_local_sign_negative_and_unicode_candidates():
    metadata.prewarm_metadata()
    cases = (
        # Scoped jewel vs general item
        ("敵を倒した時にマナの1%を回復する", "explicit", False, "jewel"),
        ("敵を倒した時にマナの1%を回復する", "explicit", False, "ring"),
        # Local variants (EN + JP)
        ("50% increased Armour", "explicit", True, "body_armour"),
        ("50% increased Armour", "explicit", False, "body_armour"),
        ("アーマーが50%増加する", "explicit", True, "body_armour"),
        ("アーマーが50%増加する", "explicit", False, "body_armour"),
        # Preferred type ordering & dedup
        ("Minions deal 17% increased Damage", "implicit", False, None),
        ("Minions deal 17% increased Damage", "explicit", False, None),
        ("Minions deal 17% increased Damage", None, False, None),
        # Sign handling (+# vs bare #, negative value)
        ("+37 to maximum Life", "explicit", False, None),
        ("37 to maximum Life", "explicit", False, None),
        ("-15 to maximum Life", "explicit", False, None),
        # Negative fallback inversions (reduced -> increased, JP/EN)
        ("20% reduced Attribute Requirements", "explicit", False, None),
        ("ヒットから受けるダメージが40%低下する", "explicit", False, "helmet"),
        ("包囲状態になるのに必要な敵の数が3体少なくなる", "explicit", False, "helmet"),
        ("Require 3 fewer enemies to be Surrounded", "explicit", False, "helmet"),
        # Multiline match & non-matching multiline join
        (
            "5秒ごとに変化する:\nヒットから受けるダメージが40%低下する\n受ける継続ダメージが40%低下する",
            "explicit",
            False,
            "helmet",
        ),
        ("回避力 +125\n最大エナジーシールド +38", "explicit", False, "body_armour"),
        # Non-ASCII Unicode case-insensitivity parity (Turkish I/i under re.IGNORECASE)
        ("+37 to max\u0131mum L\u0130fe", "explicit", False, None),
    )

    metadata.resolve_stat_line_candidates.cache_clear()
    indexed = {
        case: _signature(
            metadata.resolve_stat_line_candidates(
                case[0],
                case[1],
                include_local_variants=case[2],
                item_category=case[3],
            )
        )
        for case in cases
    }

    metadata.resolve_stat_line_candidates.cache_clear()
    with (
        patch.object(metadata, "stat_matcher_index", return_value={}),
        patch.object(metadata, "local_stat_matcher_index", return_value={}),
        patch.object(metadata, "scoped_stat_matcher_index", return_value={}),
    ):
        legacy = {
            case: _signature(
                metadata.resolve_stat_line_candidates(
                    case[0],
                    case[1],
                    include_local_variants=case[2],
                    item_category=case[3],
                )
            )
            for case in cases
        }
    metadata.resolve_stat_line_candidates.cache_clear()

    assert indexed == legacy
    # Spot-check that key semantic cases actually resolved (not trivially empty)
    assert indexed[("敵を倒した時にマナの1%を回復する", "explicit", False, "jewel")][0][0] == "explicit.stat_1604736568"
    assert indexed[("敵を倒した時にマナの1%を回復する", "explicit", False, "ring")][0][0] == "explicit.stat_1030153674"
    assert indexed[("包囲状態になるのに必要な敵の数が3体少なくなる", "explicit", False, "helmet")][0] == ("explicit.stat_2267564181", (-3.0,))
    assert indexed[("Require 3 fewer enemies to be Surrounded", "explicit", False, "helmet")][0] == ("explicit.stat_2267564181", (-3.0,))
    assert indexed[("+37 to max\u0131mum L\u0130fe", "explicit", False, None)]


def test_bonemeld_slow_revive_resolves_to_negative_faster_trade_value():
    metadata.resolve_stat_line_candidates.cache_clear()
    rows = metadata.resolve_stat_line_candidates(
        "ミニオンは46(50-30)%遅く復活する", preferred_type="explicit",
    )

    assert _signature(rows) == (("explicit.stat_2639966148", (-46.0,)),)


def test_darkness_enthroned_current_augment_translation_resolves():
    metadata.resolve_stat_line_candidates.cache_clear()
    rows = metadata.resolve_stat_line_candidates(
        "ソケットされているオーグメントの効果が73(50-100)%増加する",
        preferred_type="explicit",
    )

    assert _signature(rows) == (("explicit.stat_2081918629", (73.0,)),)


def test_reviewed_legacy_stat_text_alias_resolves_to_current_id():
    metadata.resolve_stat_line_candidates.cache_clear()
    current = metadata.resolve_stat_line_candidates(
        "エナジーシールドのリチャージ開始が17%速くなる",
        preferred_type="explicit",
    )
    legacy = metadata.resolve_stat_line_candidates(
        "エナジーシールドのリチャージが17%速く始まる",
        preferred_type="explicit",
    )

    expected = ("explicit.stat_1782086450", (17.0,))
    assert expected in _signature(current)
    assert expected in _signature(legacy)


def test_blink_duplicate_text_resolver_selects_reservation_stat_for_amulet():
    metadata.resolve_stat_line_candidates.cache_clear()
    rows = metadata.resolve_stat_line_candidates(
        "スキルを付与: レベル19 ブリンク",
        preferred_type="skill",
        item_category="amulet",
    )

    selected, alternatives = metadata.resolve_stat_group_candidates(
        rows, item_category="amulet", rarity="rare", ref_name=None,
        modifier_type="skill", base_type="Portent Amulet",
    )
    assert _signature((selected,)) == (("skill.blink_reservation", (19.0,)),)
    assert alternatives == ()


def test_blink_duplicate_text_resolver_selects_body_armour_stat():
    metadata.resolve_stat_line_candidates.cache_clear()
    rows = metadata.resolve_stat_line_candidates(
        "スキルを付与: レベル19 ブリンク",
        preferred_type="skill",
        item_category="body_armour",
    )

    selected, alternatives = metadata.resolve_stat_group_candidates(
        rows, item_category="body_armour", rarity="unique", ref_name=None,
        modifier_type="skill", base_type="Test Body Armour",
    )
    assert _signature((selected,)) == (("skill.blink", (19.0,)),)
    assert alternatives == ()


def test_prewarm_metadata_deduplicates_regex_compilation(monkeypatch):
    import re

    saved_state = (
        metadata._STAT_MATCHERS,
        metadata._STAT_MATCHER_INDEX,
        metadata._LOCAL_STAT_MATCHERS,
        metadata._LOCAL_STAT_MATCHER_INDEX,
        dict(metadata._SCOPED_STAT_MATCHERS),
        dict(metadata._SCOPED_STAT_MATCHER_INDEXES),
    )
    compile_calls = []
    orig_compile = re.compile

    def spy_compile(pattern, flags=0):
        compile_calls.append(pattern)
        return orig_compile(pattern, flags)

    try:
        metadata._STAT_MATCHERS = None
        metadata._STAT_MATCHER_INDEX = None
        metadata._LOCAL_STAT_MATCHERS = None
        metadata._LOCAL_STAT_MATCHER_INDEX = None
        metadata._SCOPED_STAT_MATCHERS.clear()
        metadata._SCOPED_STAT_MATCHER_INDEXES.clear()
        metadata._template_pattern.cache_clear()
        metadata.resolve_stat_line_candidates.cache_clear()
        monkeypatch.setattr(metadata.re, "compile", spy_compile)

        metadata.prewarm_metadata()

        matchers = metadata.stat_matchers()
        assert isinstance(matchers[0][1], re.Pattern)
        assert metadata.stat_matcher_index()
        assert metadata.local_stat_matcher_index()
        assert metadata.scoped_stat_matcher_index("jewel")
        # Unique templates (~7,400) are compiled once instead of 16,340+ times.
        assert len(compile_calls) < len(matchers) // 2
    finally:
        (
            metadata._STAT_MATCHERS,
            metadata._STAT_MATCHER_INDEX,
            metadata._LOCAL_STAT_MATCHERS,
            metadata._LOCAL_STAT_MATCHER_INDEX,
            scoped_matchers,
            scoped_indexes,
        ) = saved_state
        metadata._SCOPED_STAT_MATCHERS.clear()
        metadata._SCOPED_STAT_MATCHERS.update(scoped_matchers)
        metadata._SCOPED_STAT_MATCHER_INDEXES.clear()
        metadata._SCOPED_STAT_MATCHER_INDEXES.update(scoped_indexes)
        metadata._template_pattern.cache_clear()
        metadata.resolve_stat_line_candidates.cache_clear()


def test_fixture_parse_parity_between_indexed_and_full_scan():
    import json
    from pathlib import Path
    from src.poetore.poe2.fixture_loader import load_real_copy_rows
    from src.poetore.poe2.parser import Poe2ItemParseError, parse_item_text

    fixtures_dir = Path(__file__).parent / "fixtures" / "poe2"
    samples = []
    for name in ("minimal_items.json", "phase6_special_items_ja.json"):
        data = json.loads((fixtures_dir / name).read_text(encoding="utf-8"))
        for row in data.get("fixtures", ()):
            if row.get("text"):
                samples.append(row["text"])
    for row in load_real_copy_rows(fixtures_dir / "real_copy_bilingual.csv")[:15]:
        for col in ("日本語設定の詳細コピー全文", "英語設定の詳細コピー全文"):
            text = (row.get(col) or "").strip()
            if text:
                samples.append(text)
    samples.append((fixtures_dir / "constricting_command_ja.txt").read_text(encoding="utf-8"))

    def _parse_snapshot(texts):
        snapshot = []
        for text in texts:
            try:
                item = parse_item_text(text)
            except Poe2ItemParseError:
                continue
            snapshot.append((
                item.category,
                item.rarity,
                item.name,
                item.base_type,
                tuple(
                    (mod.stat_id, mod.text, mod.values, mod.kind)
                    for mod in item.modifiers
                ),
            ))
        return snapshot

    metadata.resolve_stat_line_candidates.cache_clear()
    metadata.resolve_identity_fragments.cache_clear()
    indexed = _parse_snapshot(samples)

    metadata.resolve_stat_line_candidates.cache_clear()
    metadata.resolve_identity_fragments.cache_clear()
    with (
        patch.object(metadata, "stat_matcher_index", return_value={}),
        patch.object(metadata, "local_stat_matcher_index", return_value={}),
        patch.object(metadata, "scoped_stat_matcher_index", return_value={}),
    ):
        full_scan = _parse_snapshot(samples)
    metadata.resolve_stat_line_candidates.cache_clear()

    assert len(indexed) >= 25
    assert indexed == full_scan
