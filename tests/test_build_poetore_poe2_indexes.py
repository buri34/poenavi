from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from scripts.build_poetore_poe2_indexes import (
    AFFINITY_REVIEWED_STATS,
    DAGGER_REVIEWED_OVERRIDES,
    DESECRATION_REVIEWED_STATS,
    EE2_REVIEWED_RUNEFORGED_IDENTITIES,
    EE2_REVIEWED_V0161_AUGMENTS,
    EE2_REVIEWED_V0161_IDENTITIES,
    EE2_REVIEWED_V0161_LEGACY_AUGMENTS,
    EE2_REVIEWED_V0161_STAT_IDS,
    EE2_SOUL_CORE_IDENTITIES,
    EE2_SOUL_CORE_OFFICIAL_STATS,
    EE2_SOUL_CORE_REVISION,
    EE2_SOUL_CORE_STAT_IDS,
    EE2_UNIQUE_ICON_REVISION,
    GEM_REVIEWED_OVERRIDES,
    OFFICIAL_TRADE2_ITEMS_EN_URL,
    OFFICIAL_TRADE2_ITEMS_JA_URL,
    OFFICIAL_TRAP_SOURCE,
    OUTPUT,
    POE_CDN_ICON_PREFIX,
    REVIEWED_OFFICIAL_STAT_OVERRIDES,
    UNIQUE_REVIEWED_OVERRIDES,
    V0165_REVIEWED_OVERRIDES,
    V0165_REVIEWED_STAT_TEXTS,
    V101_REVIEWED_OVERRIDES,
    V103_REVIEWED_OVERRIDES,
    _aligned,
    _affinity_reviewed_stats,
    _affinity_source,
    _dagger_source,
    _desecration_reviewed_stats,
    _desecration_source,
    _gem_source,
    _apply_japanese_identity_overrides,
    _replace_reviewed_identity_entries,
    _replace_reviewed_identity_variants,
    _unique_source,
    _v0165_reviewed_stat_texts,
    _v0165_source,
    _v0165_stat_text_source,
    _v101_reviewed_overrides,
    _v101_source,
    _v103_reviewed_overrides,
    _v103_source,
    apply_reviewed_ee2_unique_icons,
    build_augment_index,
    build_identity_index,
    build_related_item_groups,
    build_stat_index,
    build_unique_candidates_index,
    resolve_ee2_revision,
    resolve_locked_source,
)
from src.poetore.poe2.metadata import (
    related_item_group,
    resolve_identity,
    resolve_identity_candidates,
    resolve_stat_line_candidates,
)


def _commit_ee2_fixture(root: Path) -> str:
    if not any(root.iterdir()):
        (root / ".fixture").write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "PoENavi Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@invalid.local"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "fixture"], check=True)
    return subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True,
    ).strip()


def test_aligned_recovers_after_one_localized_entry_is_missing():
    english = [{"type": "A"}, {"type": "B", "name": "Unique"}, {"type": "C"}]
    japanese = [{"type": "あ"}, {"type": "し", "name": "ユニーク"}]
    pairs = list(_aligned(english, japanese))
    assert [(en["type"], ja["type"]) for en, ja in pairs] == [("A", "あ"), ("B", "し")]


def test_snapshot_source_is_resolved_from_lock_instead_of_a_fixed_directory(tmp_path):
    source = tmp_path / "reviewed" / "stats_en.json"
    source.parent.mkdir()
    source.write_text("{}", encoding="utf-8")
    lock_path = tmp_path / "lock.json"
    lock_path.write_text(json.dumps({
        "sources": {"stats_en": {"path": "reviewed/stats_en.json"}},
    }), encoding="utf-8")

    assert resolve_locked_source("stats_en", lock_path, tmp_path) == source


def test_generated_stat_index_keeps_locked_snapshot_and_selected_soul_core_stats():
    generated = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    generated_by_id = {row["id"]: row for row in generated["entries"]}
    locked = build_stat_index()
    desecration_reviewed_ids = {
        row["id"] for row in _desecration_reviewed_stats()["stat_entries"]
    }
    v0165_reviewed_stat_text_ids = {
        row["id"] for row in _v0165_reviewed_stat_texts()["stat_entries"]
    }
    for row in locked["entries"]:
        if (
            row["id"] != "rune.stat_3170380905"
            and row["id"] not in desecration_reviewed_ids
            and row["id"] not in v0165_reviewed_stat_text_ids
        ):
            assert generated_by_id[row["id"]] == row
    assert EE2_SOUL_CORE_STAT_IDS <= generated_by_id.keys()
    assert EE2_SOUL_CORE_OFFICIAL_STATS.keys() <= generated_by_id.keys()
    assert "rune.stat_3170380905" not in generated_by_id
    assert len(generated["entries"]) > 8000


def test_stat_index_contains_reviewed_current_official_stats():
    generated = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    generated_by_id = {row["id"]: row for row in generated["entries"]}
    v0165_reviewed_stat_text_ids = {
        row["id"] for row in _v0165_reviewed_stat_texts()["stat_entries"]
    }
    for stat_id, override in REVIEWED_OFFICIAL_STAT_OVERRIDES.items():
        if stat_id not in v0165_reviewed_stat_text_ids:
            assert generated_by_id[stat_id] == {"id": stat_id, **override}


def test_stat_index_contains_all_reviewed_affinity_stats():
    reviewed = _affinity_reviewed_stats()
    assert AFFINITY_REVIEWED_STATS.is_file()
    assert reviewed["source"]["selection"] == {
        "family_count": 3,
        "entry_count": 97,
    }
    assert len(reviewed["stat_entries"]) == 97
    generated = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    generated_by_id = {row["id"]: row for row in generated["entries"]}
    for row in reviewed["stat_entries"]:
        assert generated_by_id[row["id"]] == row
    assert _affinity_source(reviewed) in generated["source_revisions"]


def test_all_reviewed_affinity_copy_lines_resolve_with_glossary_marker():
    reviewed = _affinity_reviewed_stats()
    for row in reviewed["stat_entries"]:
        copies = (
            row["text"]["ja"].replace(
                "を付与する", "(...)を付与する — スケールできない値",
            ),
            row["text_aliases"]["ja"][0].replace(
                "Affinityを付与する",
                "Affinity(...)を付与する — スケールできない値",
            ),
        )
        for copied in copies:
            candidates = resolve_stat_line_candidates(
                copied, preferred_type="explicit", item_category="jewel",
            )
            assert {entry["id"] for entry, _values in candidates} == {row["id"]}


@pytest.mark.parametrize(
    ("preferred_type", "stat_id"),
    [
        ("explicit", "explicit.stat_3348123876"),
        ("fractured", "fractured.stat_3348123876"),
    ],
)
def test_elemental_damage_recouped_as_life_resolves_current_official_stat(
    preferred_type, stat_id,
):
    candidates = resolve_stat_line_candidates(
        "受けた元素ダメージの16(15-20)%をライフとして回収する",
        preferred_type=preferred_type,
    )

    assert any(
        row["id"] == stat_id and values == (16.0,)
        for row, values in candidates
    )


def test_stat_index_contains_reviewed_desecration_stats():
    reviewed = _desecration_reviewed_stats()
    assert DESECRATION_REVIEWED_STATS.is_file()
    assert len(reviewed["stat_entries"]) == 47
    assert reviewed["source"]["selection"] == {
        "pob2_revision": "868135ae474ee4014a32e3bd6a4a1d7a6e1ad4e9",
        "used_stat_hash_count": 416,
        "reviewed_changed_or_added_count": 47,
    }
    assert sum("text_aliases" in row for row in reviewed["stat_entries"]) == 19
    generated = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    generated_by_id = {row["id"]: row for row in generated["entries"]}
    for row in reviewed["stat_entries"]:
        assert generated_by_id[row["id"]] == row
    assert _desecration_source(reviewed) in generated["source_revisions"]


def test_stat_index_contains_reviewed_v0165_existing_stat_texts():
    reviewed = _v0165_reviewed_stat_texts()
    assert V0165_REVIEWED_STAT_TEXTS.is_file()
    assert reviewed["source"]["selection"] == {
        "changed_existing_trade_id_count": 242,
        "already_current_count": 62,
        "adopted_stale_count": 174,
        "distinct_stat_hash_count": 105,
        "ja_changed_count": 121,
        "en_changed_count": 112,
        "officially_absent_unbundled_count": 6,
        "legacy_alias_count": 229,
        "legacy_alias_rejected_canonical_collision_count": 4,
    }
    generated = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    generated_by_id = {row["id"]: row for row in generated["entries"]}
    for row in reviewed["stat_entries"]:
        assert generated_by_id[row["id"]] == row
    assert _v0165_stat_text_source(reviewed) in generated["source_revisions"]

    canonical_ids = {}
    for row in generated["entries"]:
        for text in (row.get("text") or {}).values():
            canonical_ids.setdefault((row["type"], text), set()).add(row["id"])
    for row in reviewed["stat_entries"]:
        for aliases in (row.get("text_aliases") or {}).values():
            for alias in aliases:
                assert canonical_ids.get((row["type"], alias), {row["id"]}) == {
                    row["id"],
                }


def test_reviewed_v0165_current_and_legacy_stat_texts_all_resolve():
    reviewed = _v0165_reviewed_stat_texts()
    for row in reviewed["stat_entries"]:
        templates = list(row["text"].values())
        templates.extend(
            alias
            for aliases in (row.get("text_aliases") or {}).values()
            for alias in aliases
        )
        for template in templates:
            candidates = resolve_stat_line_candidates(
                template.replace("#", "17"), preferred_type=row["type"],
            )
            assert row["id"] in {entry["id"] for entry, _values in candidates}


def test_generated_identity_index_keeps_ambiguous_base_fingerprints():
    generated = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    rows = [
        row for row in generated["entries"]
        if (row.get("names") or {}).get("ja") == "要塞のサバトン"
    ]
    assert {row["ref_name"] for row in rows} == {"Bastion Sabatons", "Fortress Sabatons"}
    assert {tuple(row["armour"]["ar"]) for row in rows} == {(123, 123), (147, 147)}
    assert all(row["tags"] == ["str_dex_armour"] for row in rows)


def test_generated_identity_index_keeps_longsword_collision_discriminators():
    generated = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    rows = {
        row["ref_name"]: row for row in generated["entries"]
        if (row.get("names") or {}).get("ja") == "装飾のロングソード"
    }

    assert rows["Flourished Longsword"]["identity_stat_ids"] == ["skill.parry"]
    assert rows["Ornate Longsword"]["identity_stat_ids"] == [
        "implicit.stat_3776010149",
    ]
    assert rows["Ornate Longsword"]["tags"] == ["oriath_basetype"]


def test_generated_identity_index_contains_all_v0162_soul_cores():
    generated = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    by_ref = {row["ref_name"]: row for row in generated["entries"]}
    assert EE2_SOUL_CORE_IDENTITIES <= by_ref.keys()
    assert by_ref["Jiquani's Soul Core of Targeting"]["names"]["ja"] == (
        "ジクアニの照準のソウルコア"
    )
    assert EE2_SOUL_CORE_REVISION in generated["source"]


def test_reviewed_runeforged_warden_bow_keeps_both_ironbound_bases():
    generated = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    identities = {
        (row.get("namespace"), row.get("ref_name"), row.get("base_ref", ""))
        for row in generated["entries"]
    }
    assert EE2_REVIEWED_RUNEFORGED_IDENTITIES <= identities
    assert {
        row.get("base_ref")
        for row in resolve_identity_candidates("アイアンバウンド", "UNIQUE")
    } >= {"Warden Bow", "Runeforged Warden Bow"}
    assert resolve_identity("ルーンフォージの監視者の弓", "ITEM")["ref_name"] == (
        "Runeforged Warden Bow"
    )


def test_reviewed_identity_japanese_overrides_are_in_runtime_index():
    overrides = json.loads(
        Path("scripts/poetore-poe2-identity-japanese-overrides.json").read_text(
            encoding="utf-8"
        )
    )["overrides"]
    identity = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    rebuilt = build_identity_index()
    by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in identity["entries"]
    }
    rebuilt_by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in rebuilt["entries"]
    }

    assert len(overrides) >= 15
    for override in overrides:
        key = (
            override["namespace"], override["ref_name"],
            override.get("base_ref", ""),
        )
        row = by_key[key]
        assert row["names"]["ja"] == override["japanese"]
        rebuilt_row = rebuilt_by_key[key]
        assert rebuilt_row["names"]["ja"] == override["japanese"]
        if override.get("category"):
            assert row["category"] == override["category"]
        if override.get("base_ref"):
            assert row["base_ref"] == override["base_ref"]

    assert by_key[("ITEM", "Uhtred's Saga", "")]["names"]["ja"] == (
        "ウートレッドの叙事詩"
    )
    assert not any(
        namespace == "ITEM" and ref_name == "Legacy of Edyrns Tusks"
        for namespace, ref_name, _base_ref in by_key
    )
    assert not any(
        namespace == "UNIQUE" and ref_name == "Edyrns Tusks"
        for namespace, ref_name, _base_ref in by_key
    )


def test_reviewed_official_trap_metadata_is_complete():
    trap_names = {
        "Basket Trap", "Lead Trap", "Heavy Trap", "Medallion Trap",
        "Clockwork Trap", "Mechanised Trap", "Refined Trap", "Masterwork Trap",
        "Clay Trap", "Clamping Trap", "Jaw Trap", "Urn Trap", "Amphora Trap",
        "Brazier Trap", "Arsonist's Trap", "Bladed Trap", "Lethal Trap",
        "Spike Trap", "Conduit Trap", "Voltaic Trap", "Snare Trap", "Hook Trap",
    }
    identity = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    trap_rows = {
        row["ref_name"]: row for row in identity["entries"]
        if row.get("namespace") == "ITEM" and row.get("category") == "Trap"
    }
    assert trap_rows.keys() == trap_names
    assert all(row["names"].get("ja") for row in trap_rows.values())

    stats = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in stats["entries"]}
    trap_stat_ids = {
        "explicit.stat_2941585404", "explicit.stat_3417757416",
        "explicit.stat_836472423", "explicit.stat_1010044143",
        "explicit.stat_93265040", "explicit.stat_239953100",
        "implicit.stat_4001105802", "implicit.stat_1010044143",
        "implicit.stat_3394747091", "implicit.stat_138409382",
        "fractured.stat_1010044143", "fractured.stat_3417757416",
        "fractured.stat_239953100", "desecrated.stat_3417757416",
        "desecrated.stat_239953100", "desecrated.stat_1010044143",
    }
    assert trap_stat_ids <= by_id.keys()
    assert by_id["implicit.stat_4001105802"]["text"] == {
        "en": "Skills which Throw Traps have +# Cooldown Use",
        "ja": "トラップを投げるスキルのクールダウン使用回数 +#回",
    }
    assert OFFICIAL_TRAP_SOURCE in identity["source_revisions"]
    assert OFFICIAL_TRAP_SOURCE in stats["source_revisions"]


def test_reviewed_tablet_gold_copy_aliases_are_runtime_ready():
    stats = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in stats["entries"]}
    rebuilt_by_id = {row["id"]: row for row in build_stat_index()["entries"]}
    aliases = ["マップで見つかるゴールドが#%追加する", "マップで見つかるゴールドが#%増加する"]

    for stat_id, stat_type in (
        ("explicit.stat_1276056105", "explicit"),
        ("fractured.stat_1276056105", "fractured"),
    ):
        row = by_id[stat_id]
        assert row["type"] == stat_type
        assert row["text_aliases"]["ja"] == aliases
        assert rebuilt_by_id[stat_id] == row
        for alias in aliases:
            candidates = resolve_stat_line_candidates(
                alias.replace("#", "31"), preferred_type=stat_type,
            )
            assert stat_id in {candidate["id"] for candidate, _values in candidates}


def test_reviewed_v0165_official_metadata_is_complete_and_runtime_ready():
    reviewed = json.loads(V0165_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    v103_reviewed = _v103_reviewed_overrides()
    v103_name_updates = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in v103_reviewed["identity_name_updates"]
    }
    identities = reviewed["identity_entries"]
    stats = reviewed["stat_entries"]
    excluded = reviewed["excluded_identity_candidates"]

    assert len(identities) == 99
    assert len(stats) == 39
    assert len(excluded) == 15
    assert {row["namespace"] for row in identities} == {"GEM", "ITEM", "UNIQUE"}
    assert not any(
        not row["ref_name"] or "INCOMPLETE" in row["ref_name"]
        for row in identities
    )
    assert len({
        (row["namespace"], row["ref_name"], row.get("base_ref", ""))
        for row in identities
    }) == len(identities)
    assert len({row["id"] for row in stats}) == len(stats)
    assert {
        "rune.stat_1078570138", "rune.stat_776287420",
    } <= {row["id"] for row in stats}
    assert {
        tuple(row["key"])
        for row in excluded
        if row["reason"] == "official_japanese_entry_missing"
    } == {("GEM", "Heavy Projectiles II", "")}

    runtime_identity = json.loads(
        (OUTPUT / "identity_index.json").read_text(encoding="utf-8")
    )
    runtime_by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in runtime_identity["entries"]
    }
    for row in identities:
        key = (row["namespace"], row["ref_name"], row.get("base_ref", ""))
        actual = runtime_by_key[key]
        if row["namespace"] == "UNIQUE" and "icon" not in row and "icon" in actual:
            assert actual["icon"].startswith(POE_CDN_ICON_PREFIX)
            actual = {k: v for k, v in actual.items() if k != "icon"}
        expected = row
        if key in v103_name_updates:
            update = v103_name_updates[key]
            expected = {
                **row,
                "names": {**row["names"], **update["names"]},
                "aliases": update["preserve_as_aliases"],
            }
        assert actual == expected

    runtime_stats = json.loads(
        (OUTPUT / "stat_index.json").read_text(encoding="utf-8")
    )
    runtime_stats_by_id = {row["id"]: row for row in runtime_stats["entries"]}
    v103_stats_by_id = {row["id"]: row for row in v103_reviewed["stat_entries"]}
    for row in stats:
        assert runtime_stats_by_id[row["id"]] == v103_stats_by_id.get(row["id"], row)

    source = _v0165_source(reviewed)
    assert source in runtime_identity["source_revisions"]
    assert source in runtime_stats["source_revisions"]


def test_reviewed_v101_metadata_is_complete_and_runtime_ready():
    reviewed = _v101_reviewed_overrides()
    v103_reviewed = _v103_reviewed_overrides()
    v103_category_keys = {
        (row["namespace"], row["ref_name"], row.get("base_ref", ""))
        for row in v103_reviewed["identity_category_updates"]
    }
    identities = reviewed["identity_entries"]
    stats = reviewed["stat_entries"]
    augments = reviewed["augment_entries"]

    assert V101_REVIEWED_OVERRIDES.is_file()
    assert reviewed["source"]["selection"] == {
        "identity_keys": 33,
        "identity_rows": 34,
        "stat": 710,
        "augment_new": 11,
        "augment_existing_updates": 3,
    }
    assert len({
        (row["namespace"], row["ref_name"], row.get("base_ref", ""))
        for row in identities
    }) == 33
    assert sum(row["ref_name"] == "Sevira's Third Signet" for row in identities) == 2
    assert {
        (row["ref_name"], row["names"]["ja"], row.get("base_ref"))
        for row in identities if row["namespace"] == "UNIQUE"
    } == {
        ("Belmund's Bandolier", "ベルムンドの弾帯", "Loaded Belt"),
        ("Makoto", "マコト", "Cursed Blade"),
        ("Penance", "苦行", "Conscripted Instrument"),
        ("Reins of the Lord", "君主の手綱", "Scarlet Pendant"),
    }
    assert len({row["id"] for row in stats}) == 710
    assert {
        row["id"].split(".", 1)[0] for row in stats
    } == {
        "crafted", "desecrated", "enchant", "explicit", "fractured",
        "implicit", "rune", "skill",
    }
    assert len({row["ref_name"] for row in augments}) == 13
    assert len(reviewed["augment_new_ref_names"]) == 11
    assert reviewed["augment_updated_ref_names"] == [
        "Legacy of Edyrn's Tusks", "Legacy of Lifesprig",
        "Legacy of Trampletoe",
    ]

    runtime_identity = json.loads(
        (OUTPUT / "identity_index.json").read_text(encoding="utf-8")
    )
    runtime_identity_variants = {
        (
            row.get("namespace", ""), row.get("ref_name", ""),
            row.get("base_ref", ""), tuple(row.get("tags") or ()),
            json.dumps(row.get("armour") or {}, sort_keys=True, separators=(",", ":")),
            row.get("category", ""),
        ): row
        for row in runtime_identity["entries"]
    }
    for row in identities:
        key = (
            row.get("namespace", ""), row.get("ref_name", ""),
            row.get("base_ref", ""), tuple(row.get("tags") or ()),
            json.dumps(row.get("armour") or {}, sort_keys=True, separators=(",", ":")),
            (
                "CrestShield"
                if (
                    row.get("namespace", ""), row.get("ref_name", ""),
                    row.get("base_ref", ""),
                ) in v103_category_keys
                else row.get("category", "")
            ),
        )
        actual = runtime_identity_variants[key]
        expected = row
        if key[-1] == "CrestShield" and row.get("category") == "Shield":
            expected = {**row, "category": "CrestShield"}
        if row["namespace"] == "UNIQUE" and "icon" not in row and "icon" in actual:
            assert actual["icon"].startswith(POE_CDN_ICON_PREFIX)
            actual = {k: v for k, v in actual.items() if k != "icon"}
        assert actual == expected

    runtime_stats = json.loads(
        (OUTPUT / "stat_index.json").read_text(encoding="utf-8")
    )
    runtime_stats_by_id = {row["id"]: row for row in runtime_stats["entries"]}
    v103_stats_by_id = {row["id"]: row for row in v103_reviewed["stat_entries"]}
    for row in stats:
        assert runtime_stats_by_id[row["id"]] == v103_stats_by_id.get(row["id"], row)

    runtime_augments = json.loads(
        (OUTPUT / "augment_index.json").read_text(encoding="utf-8")
    )
    runtime_augments_by_ref = {
        row["ref_name"]: row for row in runtime_augments["entries"]
    }
    for row in augments:
        assert runtime_augments_by_ref[row["ref_name"]] == row
    assert runtime_augments_by_ref["Legacy of Edyrn's Tusks"]["effects"][0][
        "trade_ids"
    ] == ["rune.stat_2881298780"]
    assert runtime_augments_by_ref["Legacy of Lifesprig"]["effects"][0][
        "trade_ids"
    ] == ["rune.stat_4185805262"]
    assert runtime_augments_by_ref["Legacy of Trampletoe"]["effects"][0][
        "trade_ids"
    ] == ["rune.stat_1993713050"]

    source = _v101_source(reviewed)
    assert source in runtime_identity["source_revisions"]
    assert source in runtime_stats["source_revisions"]
    assert source in runtime_augments["source_revisions"]


def test_reviewed_v101_identity_and_stat_texts_all_resolve():
    reviewed = _v101_reviewed_overrides()
    for row in reviewed["identity_entries"]:
        for name in row["names"].values():
            candidates = resolve_identity_candidates(name, row["namespace"])
            assert row["ref_name"] in {
                candidate["ref_name"] for candidate in candidates
            }
    for row in reviewed["stat_entries"]:
        for template in row["text"].values():
            rendered = template
            value = 1
            while "#" in rendered:
                rendered = rendered.replace("#", str(value), 1)
                value += 1
            candidates = resolve_stat_line_candidates(
                rendered, preferred_type=row["type"],
            )
            assert row["id"] in {
                candidate["id"] for candidate, _values in candidates
            }


def test_reviewed_v103_metadata_is_complete_and_runtime_ready():
    reviewed = _v103_reviewed_overrides()
    assert V103_REVIEWED_OVERRIDES.is_file()
    assert reviewed["source"]["selection"] == {
        "identity_new_keys": 40,
        "identity_name_updates": 12,
        "identity_ref_replacements": 3,
        "identity_crest_category_updates": 45,
        "stat_new_ids": 66,
        "stat_semantic_changed_ja_ids": 50,
        "stat_semantic_changed_en_ids": 3,
        "stat_already_current_ids": 45,
        "stat_applied_text_updates": 5,
        "augment_new": 6,
        "augment_updated": 1,
    }

    runtime_identity = json.loads(
        (OUTPUT / "identity_index.json").read_text(encoding="utf-8")
    )
    identity_by_key = {
        (
            row.get("namespace", ""), row.get("ref_name", ""),
            row.get("base_ref", ""),
        ): row
        for row in runtime_identity["entries"]
    }
    for row in reviewed["identity_entries"]:
        key = (row["namespace"], row["ref_name"], row.get("base_ref", ""))
        assert key in identity_by_key
        assert identity_by_key[key]["names"] == row["names"]
    for update in reviewed["identity_name_updates"]:
        key = (
            update["namespace"], update["ref_name"], update.get("base_ref", ""),
        )
        actual = identity_by_key[key]
        assert actual["names"]["ja"] == update["names"]["ja"]
        for alias in update["preserve_as_aliases"]["ja"]:
            assert alias in actual["aliases"]["ja"]
    assert not any(
        row["ref_name"] in {"Crimson Copper", "Crimson Leather", "Crimson Silver"}
        for row in runtime_identity["entries"]
    )
    for replacement in reviewed["identity_ref_replacements"]:
        actual = identity_by_key[(replacement["namespace"], replacement["new_ref_name"], "")]
        for language, aliases in replacement["preserve_as_aliases"].items():
            preserved = set(actual["aliases"][language]) | {actual["names"][language]}
            assert set(aliases) <= preserved
    for update in reviewed["identity_category_updates"]:
        key = (update["namespace"], update["ref_name"], update.get("base_ref", ""))
        assert identity_by_key[key]["category"] == "CrestShield"

    runtime_stats = json.loads(
        (OUTPUT / "stat_index.json").read_text(encoding="utf-8")
    )
    stats_by_id = {row["id"]: row for row in runtime_stats["entries"]}
    for row in reviewed["stat_entries"]:
        assert stats_by_id[row["id"]] == row
    assert "fractured.stat_264262054" not in stats_by_id
    for stat_id in reviewed["source"]["excluded"]["preserved_removed_stat_ids"]:
        assert stat_id in stats_by_id

    runtime_augments = json.loads(
        (OUTPUT / "augment_index.json").read_text(encoding="utf-8")
    )
    augments_by_ref = {row["ref_name"]: row for row in runtime_augments["entries"]}
    for row in reviewed["augment_entries"]:
        assert augments_by_ref[row["ref_name"]] == row
    bristleboar = augments_by_ref["Legacy of Bristleboar"]
    assert [effect["values"] for effect in bristleboar["effects"]] == [[5], [60]]
    assert bristleboar["max_count"] == 1

    source = _v103_source(reviewed)
    assert source in runtime_identity["source_revisions"]
    assert source in runtime_stats["source_revisions"]
    assert source in runtime_augments["source_revisions"]


def test_reviewed_v103_legacy_stat_aliases_resolve_to_current_ids():
    reviewed = _v103_reviewed_overrides()
    for row in reviewed["stat_entries"]:
        for language, aliases in (row.get("text_aliases") or {}).items():
            for template in aliases:
                rendered = template
                value = 1
                while "#" in rendered:
                    rendered = rendered.replace("#", str(value), 1)
                    value += 1
                candidates = resolve_stat_line_candidates(
                    rendered, preferred_type=row["type"],
                )
                assert row["id"] in {
                    candidate["id"] for candidate, _values in candidates
                }, (language, row["id"], rendered)


def test_reviewed_dagger_metadata_is_complete_and_runtime_ready():
    reviewed = json.loads(DAGGER_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    audited = reviewed["audited_dagger_pairs"]
    identities = reviewed["identity_entries"]
    stats = reviewed["stat_entries"]
    excluded = reviewed["excluded_candidates"]

    assert len(audited) == 22
    assert len({(row["en"], row["ja"]) for row in audited}) == 22
    canonical_pairs = json.dumps(
        [(row["en"], row["ja"]) for row in audited],
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    assert hashlib.sha256(canonical_pairs).hexdigest() == reviewed["source"][
        "classification_cross_check"
    ]["canonical_official_pairs_sha256"]
    assert len(identities) == 9
    assert all(row["namespace"] == "ITEM" for row in identities)
    assert all(row["category"] == "Dagger" for row in identities)
    assert len(stats) == 8
    assert all(row["type"] == "implicit" for row in stats)
    assert len({row["id"] for row in stats}) == len(stats)
    assert {(row["en"], row["ja"]) for row in excluded} == {
        ("Ethereal Blade", "イシリアルブレード"),
        ("Winged Dagger", "翼の短剣"),
    }

    runtime_identity = json.loads(
        (OUTPUT / "identity_index.json").read_text(encoding="utf-8")
    )
    runtime_by_ref = {
        row["ref_name"]: row for row in runtime_identity["entries"]
        if row.get("namespace") == "ITEM" and row.get("category") == "Dagger"
    }
    for row in audited:
        runtime = runtime_by_ref[row["en"]]
        assert runtime["names"]["ja"] == row["ja"]

    runtime_stats = json.loads(
        (OUTPUT / "stat_index.json").read_text(encoding="utf-8")
    )
    runtime_stats_by_id = {row["id"]: row for row in runtime_stats["entries"]}
    for row in stats:
        assert runtime_stats_by_id[row["id"]] == row

    source = _dagger_source(reviewed)
    assert source in runtime_identity["source_revisions"]
    assert source in runtime_stats["source_revisions"]


def test_reviewed_new_gem_metadata_is_complete_and_runtime_ready():
    reviewed = json.loads(GEM_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    audited = reviewed["audited_new_gem_pairs"]
    identities = reviewed["identity_entries"]
    excluded = reviewed["excluded_candidates"]

    assert len(audited) == 172
    assert len({(row["en"], row["ja"]) for row in audited}) == 172
    canonical_pairs = json.dumps(
        [(row["en"], row["ja"]) for row in audited],
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    assert hashlib.sha256(canonical_pairs).hexdigest() == reviewed["source"][
        "alignment"
    ]["canonical_new_pairs_sha256"]

    assert len(identities) == 116
    assert {row["namespace"] for row in identities} == {"GEM"}
    assert sum(row["category"] == "Active Skill Gem" for row in identities) == 55
    assert sum(row["category"] == "Support Skill Gem" for row in identities) == 61
    assert not any(row["category"] == "MetaSkillGem" for row in identities)
    assert not (
        {row["en"] for row in excluded}
        & {row["ref_name"] for row in identities}
    )
    canonical_classes = json.dumps(
        [
            (row["ref_name"], row["names"]["ja"], row["category"])
            for row in identities
        ],
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    assert hashlib.sha256(canonical_classes).hexdigest() == reviewed["source"][
        "classification_cross_check"
    ]["canonical_added_classifications_sha256"]
    assert {(row["en"], row["reason"]) for row in excluded} == {
        (
            "Heavy Projectiles II",
            "intentionally_skipped_duplicate_japanese_localization",
        ),
        ("Pinned", "removed_gem_stale_english_trade_index_entry"),
    }

    runtime = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    runtime_by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in runtime["entries"]
    }
    for row in identities:
        key = (row["namespace"], row["ref_name"], row.get("base_ref", ""))
        actual = runtime_by_key[key]
        if row["namespace"] == "UNIQUE" and "icon" not in row and "icon" in actual:
            assert actual["icon"].startswith(POE_CDN_ICON_PREFIX)
            actual = {k: v for k, v in actual.items() if k != "icon"}
        if "aliases" not in row:
            actual = {k: v for k, v in actual.items() if k != "aliases"}
        assert actual == row
    assert ("GEM", "Heavy Projectiles II", "") not in runtime_by_key
    # Pinned was intentionally excluded by this older snapshot, then restored
    # only after the v1.0.101 review confirmed the bilingual official identity.
    assert runtime_by_key[("GEM", "Pinned", "")]["names"]["ja"] == "足止め"
    assert resolve_identity("重量投射物 I", "GEM")["ref_name"] == "Heavy Projectiles I"
    heavy_projectiles_ii = next(
        row for row in excluded if row["en"] == "Heavy Projectiles II"
    )
    assert heavy_projectiles_ii["decision"] == (
        "skip_until_official_japanese_identity_is_unambiguous"
    )
    assert heavy_projectiles_ii["evidence"]["status"] == "intentionally_skipped"
    assert heavy_projectiles_ii["evidence"]["poe2db_ja_base_type"] == "重量投射物 I"
    assert _gem_source(reviewed) in runtime["source_revisions"]


def test_reviewed_new_unique_metadata_is_complete_and_runtime_ready():
    reviewed = json.loads(UNIQUE_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    audited = reviewed["audited_unique_pairs"]
    identities = reviewed["identity_entries"]
    stats = reviewed["stat_entries"]

    assert len(audited) == 88
    assert len(identities) == 99
    assert sum(row["namespace"] == "UNIQUE" for row in identities) == 78
    assert sum(row["namespace"] == "ITEM" for row in identities) == 21
    assert len({
        (row["namespace"], row["ref_name"], row.get("base_ref", ""))
        for row in identities
    }) == 99
    assert len(reviewed["already_supported_aliases"]) == 4
    assert len(reviewed["excluded_candidates"]) == 6
    assert {row["id"] for row in stats} == {
        "explicit.stat_931878318", "explicit.stat_2831903641",
        "explicit.stat_1574714713",
        "explicit.stat_2808883319", "explicit.stat_1513447578",
    }

    canonical = json.dumps(
        [
            (
                row["en"], row["ja"], row["base_en"], row["base_ja"],
                row["decision"],
            )
            for row in audited
        ],
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    assert hashlib.sha256(canonical).hexdigest() == reviewed["source"][
        "alignment"
    ]["canonical_audit_sha256"]

    runtime_identity = json.loads(
        (OUTPUT / "identity_index.json").read_text(encoding="utf-8")
    )
    runtime_by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in runtime_identity["entries"]
    }
    for row in identities:
        key = (row["namespace"], row["ref_name"], row.get("base_ref", ""))
        actual = runtime_by_key[key]
        if row["namespace"] == "UNIQUE" and "icon" not in row and "icon" in actual:
            assert actual["icon"].startswith(POE_CDN_ICON_PREFIX)
            actual = {k: v for k, v in actual.items() if k != "icon"}
        if row.get("category") == "Shield" and actual.get("category") == "CrestShield":
            actual = {**actual, "category": "Shield"}
        if "aliases" not in row:
            actual = {k: v for k, v in actual.items() if k != "aliases"}
        assert actual == row
    assert resolve_identity("ボーンメルド", "UNIQUE")["ref_name"] == "Bonemeld"
    assert resolve_identity("ブラッドバリア", "UNIQUE")["ref_name"] == "Bloodbarrier"
    assert resolve_identity("血の関門", "UNIQUE")["ref_name"] == "Bloodbarrier"

    runtime_stats = json.loads(
        (OUTPUT / "stat_index.json").read_text(encoding="utf-8")
    )
    runtime_stats_by_id = {row["id"]: row for row in runtime_stats["entries"]}
    for row in stats:
        assert runtime_stats_by_id[row["id"]] == row

    source = _unique_source(reviewed)
    assert source in runtime_identity["source_revisions"]
    assert source in runtime_stats["source_revisions"]


@pytest.mark.parametrize(
    ("japanese", "namespace", "ref_name"),
    [
        ("元素コンフルエンス", "GEM", "Elemental Confluence"),
        ("マンタンテ", "ITEM", "Montante"),
        ("ヴィゾマのソウルコア", "ITEM", "Soul Core of Vizoma"),
        ("崩壊する地平線", "UNIQUE", "Collapsing Horizon"),
    ],
)
def test_reviewed_v0165_identity_resolves(japanese, namespace, ref_name):
    assert resolve_identity(japanese, namespace)["ref_name"] == ref_name


@pytest.mark.parametrize(
    ("line", "stat_id"),
    [
        ("全てのハザードスキルジェムのレベル +1", "rune.stat_1078570138"),
        ("全てのヘラルドスキルジェムのレベル +1", "rune.stat_776287420"),
        ("スキルを付与: レベル20 サンドブリンク", "skill.sand_blink"),
    ],
)
def test_reviewed_v0165_stat_resolves_to_official_trade_id(line, stat_id):
    candidates = resolve_stat_line_candidates(line)
    assert any(row["id"] == stat_id for row, _values in candidates)


@pytest.mark.parametrize(
    ("namespace", "japanese", "ref_name"),
    [
        ("ITEM", "カマサの生贄のオーブ", "Kamasa's Orb of Sacrifice"),
        ("ITEM", "コペックの生贄のオーブ", "Kopec's Orb of Sacrifice"),
        ("ITEM", "ヤオマックの生贄のオーブ", "Yaomac's Orb of Sacrifice"),
        ("ITEM", "ユグルの生贄のオーブ", "Yugul's Orb of Sacrifice"),
        ("ITEM", "エディルンの牙の遺産", "Legacy of Edyrn's Tusks"),
        ("ITEM", "聖なる花", "Sacred Bloom"),
        ("GEM", "ウートレドの予兆", "Uhtred's Augury"),
        ("GEM", "ウートレドの星座", "Uhtred's Constellation"),
        ("GEM", "ウートレドの大移動", "Uhtred's Exodus"),
        ("GEM", "ウートレドの前兆", "Uhtred's Omen"),
        ("GEM", "ウートレドの儀式", "Uhtred's Rite"),
        ("ITEM", "ウートレドの聖杯の紋章", "Uhtred's Crest of the Chalice"),
        ("ITEM", "ウートレドの星読み", "Uhtred's Sidereus"),
        ("UNIQUE", "ウートレドの杯", "Uhtred's Chalice"),
    ],
)
def test_reviewed_japanese_identity_resolves(namespace, japanese, ref_name):
    assert resolve_identity(japanese, namespace)["ref_name"] == ref_name


def test_generated_augment_index_has_fixed_source_and_trade_ids():
    generated = json.loads((OUTPUT / "augment_index.json").read_text(encoding="utf-8"))
    assert EE2_SOUL_CORE_REVISION in generated["source"]
    assert len(generated["entries"]) == 309
    effects = [effect for row in generated["entries"] for effect in row["effects"]]
    assert len(effects) == 535
    assert all(effect["categories"] and effect["trade_ids"] for effect in effects)
    by_ref = {row["ref_name"]: row for row in generated["entries"]}
    automation = by_ref["Jiquani's Soul Core of Automation"]["effects"][0]
    assert automation["values"] == [1]
    assert automation["trade_ids"] == ["rune.stat_2336703514"]
    rallying = by_ref["Jiquani's Soul Core of Rallying"]["effects"][0]
    assert rallying["trade_ids"] == ["rune.stat_2148999925"]
    assert by_ref["Jiquani's Soul Core of Abundance"]["effects"][0]["trade_ids"] == [
        "rune.stat_2296009672"
    ]
    assert by_ref["Jiquani's Soul Core of Thundering"]["effects"][0]["trade_ids"] == [
        "rune.stat_1062190843"
    ]
    targeting = by_ref["Jiquani's Soul Core of Targeting"]["effects"][0]
    assert targeting["categories"] == ["Wand", "Staff", "Sceptre"]
    assert targeting["trade_ids"] == ["rune.stat_1992191903"]


def test_reviewed_v0161_augments_keep_each_effect_as_one_item():
    generated = json.loads((OUTPUT / "augment_index.json").read_text(encoding="utf-8"))
    by_ref = {row["ref_name"]: row for row in generated["entries"]}
    assert EE2_REVIEWED_V0161_AUGMENTS <= by_ref.keys()
    assert [effect["trade_ids"] for effect in by_ref["Idol of Alira"]["effects"]] == [
        ["rune.stat_3537994888"], ["rune.stat_4226127445"],
    ]
    assert [effect["trade_ids"] for effect in by_ref["Idol of Egrin"]["effects"]] == [
        ["rune.stat_1984310483"], ["rune.stat_3824372849"],
    ]
    assert [effect["trade_ids"] for effect in by_ref["Idol of Kraityn"]["effects"]] == [
        ["rune.stat_2916861134"], ["rune.stat_2211478554"],
    ]
    assert [effect["trade_ids"] for effect in by_ref["Idol of Oak"]["effects"]] == [
        ["rune.stat_1228682002"], ["rune.stat_1881314095"],
    ]
    assert [effect["trade_ids"] for effect in by_ref["Legacy of Horns of Bynden"]["effects"]] == [
        ["rune.stat_2995914769"], ["rune.stat_2709367754"],
    ]
    assert [effect["trade_ids"] for effect in by_ref["Legacy of The Sentry"]["effects"]] == [
        ["rune.stat_2968503605"], ["rune.stat_1573130764"],
    ]
    stats = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    assert EE2_REVIEWED_V0161_STAT_IDS <= {row["id"] for row in stats["entries"]}


def test_reviewed_v0161_identity_remainder_keeps_official_metadata_and_alias():
    generated = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    by_key = {
        (row.get("namespace"), row.get("ref_name"), row.get("base_ref", "")): row
        for row in generated["entries"]
    }
    assert EE2_REVIEWED_V0161_IDENTITIES <= by_key.keys()
    assert by_key[("ITEM", "Liquid Verisium", "")]["names"]["ja"] == "リキッドヴェリシウム"
    tethering = by_key[("ITEM", "Tethering Bands", "")]
    assert tethering["category"] == "Gloves"
    assert tethering["tags"] == ["str_int_armour", "karui_basetype"]
    assert tethering["armour"] == {"ar": [98, 98], "es": [27, 27]}
    reach = by_key[("UNIQUE", "The Master's Reach", "Tethering Bands")]
    assert reach["names"]["ja"] == "達人の間合い"
    bramblejack = by_key[("ITEM", "Legacy of Bramblejack", "")]
    assert bramblejack["names"]["ja"] == "ブランブルジャックの遺産"
    assert "ブランブルジャック" in bramblejack["aliases"]["ja"]
    assert resolve_identity("ブランブルジャックの遺産", "ITEM")["ref_name"] == (
        "Legacy of Bramblejack"
    )
    assert resolve_identity("ブランブルジャック", "ITEM")["ref_name"] == (
        "Legacy of Bramblejack"
    )


def test_reviewed_legacy_augments_have_one_item_cap_and_ordered_values():
    generated = json.loads((OUTPUT / "augment_index.json").read_text(encoding="utf-8"))
    by_ref = {row["ref_name"]: row for row in generated["entries"]}
    assert EE2_REVIEWED_V0161_LEGACY_AUGMENTS <= by_ref.keys()
    assert all(
        row.get("max_count") == 1
        for ref_name, row in by_ref.items()
        if ref_name.startswith("Legacy of ")
    )
    assert [effect["values"] for effect in by_ref["Legacy of Bristleboar"]["effects"]] == [
        [5], [60],
    ]
    assert [effect["values"] for effect in by_ref["Legacy of Elevore"]["effects"]] == [
        [60], [1],
    ]
    assert [effect["values"] for effect in by_ref["Legacy of The Blood Thorn"]["effects"]] == [
        [1], [4, 8],
    ]
    serle = by_ref["Legacy of Serle's Grit"]["effects"][0]
    assert serle["text"]["ja"] == "品質の最大値 #%"


def test_reviewed_stat_remainder_uses_official_bilingual_text():
    generated = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in generated["entries"]}
    expected = {
        "rune.stat_2174462855": ("Bonded: #% reduced Chill Duration on you", "絆 受ける冷却の持続時間が#%減少する"),
        "rune.stat_2861770798": ("Bonded: #% reduced Freeze Duration on you", "絆 受ける凍結の持続時間が#%減少する"),
        "rune.stat_2511217560": ("#% increased Stun Recovery", "スタン復帰が#%増加する"),
    }
    for stat_id, (english, japanese) in expected.items():
        assert by_id[stat_id] == {
            "id": stat_id,
            "type": "augment",
            "text": {"en": english, "ja": japanese},
        }
    assert by_id["rune.stat_3686997387"] == {
        "id": "rune.stat_3686997387",
        "type": "rune",
        "text": {
            "en": "Stun Threshold is Doubled while Blocking",
            "ja": "ブロック中にスタン閾値が二倍になる",
        },
        "text_aliases": {
            "en": ["Double Stun Threshold while Shield is Raised"],
            "ja": ["盾を掲げている時にスタン閾値が二倍になる"],
        },
    }


def test_build_augment_index_keeps_bilingual_effects_and_trade_ids(tmp_path):
    data = tmp_path / "renderer" / "public" / "data"
    for language, name, effect in (
        ("en", "Body Rune", "+# to Life"),
        ("ja", "肉体のルーン", "ライフ +#"),
    ):
        target = data / language
        target.mkdir(parents=True)
        row = {
            "name": name, "refName": "Body Rune", "namespace": "ITEM",
            "augment": [{
                "categories": ["Body Armour"], "string": effect, "values": [45],
                "tradeId": ["rune.stat_1"], "socketBound": False,
            }],
        }
        (target / "items.ndjson").write_text(
            json.dumps(row, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    revision = _commit_ee2_fixture(tmp_path)
    payload = build_augment_index(tmp_path, expected_revision=revision)
    assert payload["entries"] == [{
        "ref_name": "Body Rune",
        "names": {"en": "Body Rune", "ja": "肉体のルーン"},
        "effects": [{
            "categories": ["Body Armour"],
            "text": {"en": "+# to Life", "ja": "ライフ +#"},
            "values": [45], "trade_ids": ["rune.stat_1"], "socket_bound": False,
        }],
    }]
    assert payload["source"]["revision"] == revision


def test_build_identity_index_keeps_duplicate_variant_tags_and_base_armour(tmp_path):
    data = tmp_path / "renderer" / "public" / "data"
    rows = {
        "en": [
            {"name": "Bastion Sabatons", "refName": "Bastion Sabatons"},
            {"name": "Fortress Sabatons", "refName": "Fortress Sabatons"},
        ],
        "ja": [
            {"name": "要塞のサバトン", "refName": "Bastion Sabatons"},
            {"name": "要塞のサバトン", "refName": "Fortress Sabatons"},
        ],
    }
    for language in ("en", "ja"):
        target = data / language
        target.mkdir(parents=True)
        enriched = []
        for index, row in enumerate(rows[language]):
            enriched.append({
                **row, "namespace": "ITEM", "tags": ["str_dex_armour"],
                "armour": {"ar": [123 + index * 24] * 2, "ev": [111 + index * 23] * 2},
                "craftable": {"category": "Boots"},
            })
        (target / "items.ndjson").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in enriched),
            encoding="utf-8",
        )

    revision = _commit_ee2_fixture(tmp_path)
    entries = build_identity_index(tmp_path, expected_revision=revision)["entries"]
    assert [row["ref_name"] for row in entries[:2]] == ["Bastion Sabatons", "Fortress Sabatons"]
    assert entries[0]["tags"] == ["str_dex_armour"]
    assert entries[0]["armour"] == {"ar": [123, 123], "ev": [111, 111]}
    assert entries[1]["armour"] == {"ar": [147, 147], "ev": [134, 134]}


def test_build_identity_index_joins_reordered_rows_by_stable_key(tmp_path):
    data = tmp_path / "renderer" / "public" / "data"
    rows = {
        "en": [
            {"namespace": "ITEM", "refName": "Alpha", "name": "Alpha"},
            {"namespace": "ITEM", "refName": "Beta", "name": "Beta"},
        ],
        "ja": [
            {"namespace": "ITEM", "refName": "Beta", "name": "ベータ"},
            {"namespace": "ITEM", "refName": "Alpha", "name": "アルファ"},
        ],
    }
    for language, values in rows.items():
        target = data / language
        target.mkdir(parents=True)
        (target / "items.ndjson").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in values),
            encoding="utf-8",
        )
    revision = _commit_ee2_fixture(tmp_path)

    payload = build_identity_index(tmp_path, expected_revision=revision, verified_entries=[])

    selected = [
        (row["ref_name"], row["names"]["ja"]) for row in payload["entries"]
        if row["ref_name"] in {"Alpha", "Beta"}
    ]
    assert selected == [
        ("Alpha", "アルファ"), ("Beta", "ベータ"),
    ]


def test_build_identity_index_rejects_missing_final_row(tmp_path):
    data = tmp_path / "renderer" / "public" / "data"
    for language, values in {
        "en": [
            {"namespace": "ITEM", "refName": "Alpha", "name": "Alpha"},
            {"namespace": "ITEM", "refName": "Beta", "name": "Beta"},
        ],
        "ja": [{"namespace": "ITEM", "refName": "Alpha", "name": "アルファ"}],
    }.items():
        target = data / language
        target.mkdir(parents=True)
        (target / "items.ndjson").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in values),
            encoding="utf-8",
        )
    revision = _commit_ee2_fixture(tmp_path)

    with pytest.raises(ValueError, match="review required"):
        build_identity_index(tmp_path, expected_revision=revision, verified_entries=[])


def test_build_identity_index_rejects_unique_base_mismatch(tmp_path):
    data = tmp_path / "renderer" / "public" / "data"
    for language, base in (("en", "Alpha Base"), ("ja", "Beta Base")):
        target = data / language
        target.mkdir(parents=True)
        row = {
            "namespace": "UNIQUE", "refName": "Same Unique", "name": "同じユニーク",
            "unique": {"base": base},
        }
        (target / "items.ndjson").write_text(
            json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8",
        )
    revision = _commit_ee2_fixture(tmp_path)

    with pytest.raises(ValueError, match="review required"):
        build_identity_index(tmp_path, expected_revision=revision, verified_entries=[])


def test_japanese_override_adds_unique_base_variant_without_rewriting_existing():
    entries = [{
        "namespace": "UNIQUE",
        "ref_name": "Shared Unique",
        "base_ref": "Original Base",
        "names": {"en": "Shared Unique", "ja": "共有ユニーク"},
    }]

    _apply_japanese_identity_overrides(entries, ({
        "namespace": "UNIQUE",
        "ref_name": "Shared Unique",
        "base_ref": "New Base",
        "japanese": "共有ユニーク",
    },))

    assert {
        (row["ref_name"], row["base_ref"])
        for row in entries
    } == {
        ("Shared Unique", "Original Base"),
        ("Shared Unique", "New Base"),
    }


def test_build_identity_index_rejects_unreviewed_japanese_name_change(tmp_path):
    data = tmp_path / "renderer" / "public" / "data"
    for language, name in (("en", "Stable Unique"), ("ja", "急な誤訳")):
        target = data / language
        target.mkdir(parents=True)
        row = {"namespace": "UNIQUE", "refName": "Stable Unique", "name": name,
               "unique": {"base": "Stable Base"}}
        (target / "items.ndjson").write_text(
            json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8",
        )
    revision = _commit_ee2_fixture(tmp_path)
    verified = [{
        "namespace": "UNIQUE", "ref_name": "Stable Unique", "base_ref": "Stable Base",
        "names": {"en": "Stable Unique", "ja": "安定したユニーク"},
    }]

    with pytest.raises(ValueError, match="review required"):
        build_identity_index(
            tmp_path, expected_revision=revision, verified_entries=verified,
        )


def test_resolve_ee2_revision_rejects_non_git_and_mismatch(tmp_path):
    with pytest.raises(ValueError, match="Git checkout"):
        resolve_ee2_revision(tmp_path)
    revision = _commit_ee2_fixture(tmp_path)
    assert resolve_ee2_revision(tmp_path, expected_revision=revision) == revision
    with pytest.raises(ValueError, match="does not match expected revision"):
        resolve_ee2_revision(tmp_path, expected_revision="0" * 40)


def test_generated_related_items_match_locked_ee2_and_have_price_hints():
    generated = json.loads((OUTPUT / "related_item_groups.json").read_text(encoding="utf-8"))
    assert generated["source"]["revision"] == "dc19510b9fcd82ca590c67477bde2f0683277904"
    assert EE2_SOUL_CORE_REVISION in {
        row["revision"] for row in generated["source_revisions"]
    }
    assert len(generated["groups"]) == 73
    first = generated["groups"][0]
    assert first["query"][0] == {
        "id": "ITEM::Primary Calamity Fragment", "namespace": "ITEM",
        "name": "Primary Calamity Fragment", "display_name": "第一の災厄のフラグメント",
        "ninja_type": "Fragments",
    }
    prism = next(row for row in first["items"] if row["name"] == "Prism of Belief")
    assert prism["variant"] == "Diamond"
    assert prism["ninja_type"] == "UniqueJewels"
    thesis_group = next(
        group for group in generated["groups"]
        if any(row["name"] == "Quipolatl's Thesis" for row in group["query"])
    )
    thesis = next(
        row for row in thesis_group["query"]
        if row["name"] == "Quipolatl's Thesis"
    )
    assert thesis["ninja_type"] == "SoulCores"


def test_reviewed_related_item_japanese_overrides_are_in_runtime_indexes():
    overrides = json.loads(
        Path("scripts/poetore-poe2-related-japanese-overrides.json").read_text(encoding="utf-8")
    )["overrides"]
    identity = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    related = json.loads((OUTPUT / "related_item_groups.json").read_text(encoding="utf-8"))
    expected = {
        (row["namespace"], row["ref_name"]): row["japanese"] for row in overrides
    }
    identity_names = {
        (row["namespace"], row["ref_name"]): row["names"].get("ja")
        for row in identity["entries"]
    }
    related_names = {
        (row["namespace"], row["name"]): row.get("display_name")
        for group in related["groups"]
        for row in (*group.get("query", ()), *group.get("items", ()))
    }
    assert {key: identity_names.get(key) for key in expected} == expected
    active_expected = {
        key: value for key, value in expected.items() if key in related_names
    }
    assert {key: related_names.get(key) for key in active_expected} == active_expected
    assert active_expected[("UNIQUE", "Collapsing Horizon")] == "崩壊する地平線"
    assert len(expected) == 25


def test_reviewed_related_item_identity_updates_keep_price_hints():
    related = json.loads((OUTPUT / "related_item_groups.json").read_text(encoding="utf-8"))
    rows = [
        row for group in related["groups"]
        for row in (*group.get("query", ()), *group.get("items", ()))
    ]
    by_id = {row["id"]: row for row in rows}

    collapsing = by_id["UNIQUE::Collapsing Horizon // Aeonic Quarterstaff"]
    assert collapsing["display_name"] == "崩壊する地平線"
    assert collapsing["variant"] == "Aeonic Quarterstaff"
    assert collapsing["ninja_type"] == "UniqueWeapons"
    assert "UNIQUE::Collapsing Horizon // Wyrm Quarterstaff" not in by_id

    simulacrum = next(
        group for group in related["groups"]
        if any(row["name"] == "Simulacrum" for row in group["query"])
    )
    assert {row["name"] for row in simulacrum["query"]} == {
        "Simulacrum", "Simulacrum Splinter",
    }


def test_build_related_items_is_reproducible_from_locked_ee2():
    ee2_root = __import__("pathlib").Path("/tmp/ee2-audit-20261224")
    if not ee2_root.exists():
        pytest.skip("locked EE2 checkout is not available")
    generated = json.loads((OUTPUT / "related_item_groups.json").read_text(encoding="utf-8"))
    assert generated == build_related_item_groups(ee2_root)


def test_related_item_group_requires_the_unique_base_variant_when_known():
    assert related_item_group("UNIQUE", "The Last Flame", "Incense Relic") is not None
    assert related_item_group("UNIQUE", "The Last Flame", "Vase Relic") is None


def test_build_identity_index_preserves_audited_unique_cdn_icons_and_drops_not_found(tmp_path):
    data = tmp_path / "renderer" / "public" / "data"
    valid_icon = "https://web.poecdn.com/gen/image/example/Adorned.png"
    rows = {
        "en": [
            {
                "namespace": "UNIQUE", "refName": "The Adorned", "name": "The Adorned",
                "unique": {"base": "Diamond"}, "icon": valid_icon,
            },
            {
                "namespace": "UNIQUE", "refName": "Pale Sovereign's Demand",
                "name": "Pale Sovereign's Demand", "unique": {"base": "Diamond"},
                "icon": "%NOT_FOUND%",
            },
            {
                "namespace": "UNIQUE", "refName": "Untrusted Icon", "name": "Untrusted Icon",
                "unique": {"base": "Diamond"}, "icon": "https://evil.example/icon.png",
            },
            {
                "namespace": "UNIQUE", "refName": "INCOMPLETE", "name": "INCOMPLETE",
                "unique": {"base": "Diamond"}, "icon": valid_icon,
            },
            {
                "namespace": "ITEM", "refName": "Diamond", "name": "Diamond",
                "icon": valid_icon,
            },
        ],
        "ja": [
            {
                "namespace": "UNIQUE", "refName": "The Adorned", "name": "飾り立てられしもの",
                "unique": {"base": "Diamond"}, "icon": valid_icon,
            },
            {
                "namespace": "UNIQUE", "refName": "Pale Sovereign's Demand",
                "name": "青白い君主の要求", "unique": {"base": "Diamond"},
                "icon": "%NOT_FOUND%",
            },
            {
                "namespace": "UNIQUE", "refName": "Untrusted Icon", "name": "未監査",
                "unique": {"base": "Diamond"}, "icon": "https://evil.example/icon.png",
            },
            {
                "namespace": "UNIQUE", "refName": "INCOMPLETE", "name": "未完",
                "unique": {"base": "Diamond"}, "icon": valid_icon,
            },
            {
                "namespace": "ITEM", "refName": "Diamond", "name": "ダイヤモンド",
                "icon": valid_icon,
            },
        ],
    }
    for language, values in rows.items():
        target = data / language
        target.mkdir(parents=True)
        (target / "items.ndjson").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in values),
            encoding="utf-8",
        )
    revision = _commit_ee2_fixture(tmp_path)

    payload = build_identity_index(tmp_path, expected_revision=revision, verified_entries=[])
    by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in payload["entries"]
    }

    assert by_key[("UNIQUE", "The Adorned", "Diamond")]["icon"] == valid_icon
    assert "icon" not in by_key[("UNIQUE", "Pale Sovereign's Demand", "Diamond")]
    assert "icon" not in by_key[("UNIQUE", "Untrusted Icon", "Diamond")]
    assert "icon" not in by_key[("UNIQUE", "INCOMPLETE", "Diamond")]
    assert "icon" not in by_key[("ITEM", "Diamond", "")]


def test_apply_reviewed_ee2_unique_icons_is_idempotent_and_preserves_icons_across_overrides(
    tmp_path,
):
    ee2_root = tmp_path / "ee2"
    en_dir = ee2_root / "renderer" / "public" / "data" / "en"
    en_dir.mkdir(parents=True)
    adorned_icon = "https://web.poecdn.com/gen/image/example/Adorned.png"
    alpha_icon = "https://web.poecdn.com/gen/image/example/AlphasHowl.png"
    ee2_rows = [
        {
            "namespace": "UNIQUE", "refName": "The Adorned", "name": "The Adorned",
            "unique": {"base": "Diamond"}, "icon": adorned_icon,
        },
        {
            "namespace": "UNIQUE", "refName": "Pale Sovereign's Demand",
            "name": "Pale Sovereign's Demand", "unique": {"base": "Diamond"},
            "icon": "%NOT_FOUND%",
        },
        {
            "namespace": "UNIQUE", "refName": "Alpha's Howl", "name": "Alpha's Howl",
            "unique": {"base": "Plumed Cap"}, "icon": alpha_icon,
        },
        {
            "namespace": "UNIQUE", "refName": "INCOMPLETE", "name": "INCOMPLETE",
            "unique": {"base": "Diamond"}, "icon": adorned_icon,
        },
    ]
    (en_dir / "items.ndjson").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in ee2_rows),
        encoding="utf-8",
    )
    revision = _commit_ee2_fixture(ee2_root)

    identity_path = tmp_path / "identity_index.json"
    identity_path.write_text(
        json.dumps({
            "schema_version": 2,
            "source": "fixture",
            "entries": [
                {
                    "namespace": "UNIQUE", "ref_name": "The Adorned",
                    "base_ref": "Diamond",
                    "names": {"en": "The Adorned", "ja": "飾り立てられしもの"},
                },
                {
                    "namespace": "UNIQUE", "ref_name": "Pale Sovereign's Demand",
                    "base_ref": "Diamond", "icon": "%NOT_FOUND%",
                    "names": {"en": "Pale Sovereign's Demand", "ja": "青白い君主の要求"},
                },
                {
                    "namespace": "UNIQUE", "ref_name": "Alpha's Howl",
                    "base_ref": "Armoured Cap",
                    "names": {"en": "Alpha's Howl", "ja": "アルファの遠吠え"},
                },
                {
                    "namespace": "UNIQUE", "ref_name": "INCOMPLETE",
                    "base_ref": "Diamond", "icon": adorned_icon,
                    "names": {"en": "INCOMPLETE", "ja": "未完"},
                },
            ],
        }),
        encoding="utf-8",
    )

    apply_reviewed_ee2_unique_icons(
        ee2_root, expected_revision=revision, identity_path=identity_path,
    )
    first_raw = identity_path.read_text(encoding="utf-8")
    apply_reviewed_ee2_unique_icons(
        ee2_root, expected_revision=revision, identity_path=identity_path,
    )
    second_raw = identity_path.read_text(encoding="utf-8")
    assert first_raw == second_raw

    payload = json.loads(first_raw)
    by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in payload["entries"]
    }
    assert by_key[("UNIQUE", "The Adorned", "Diamond")]["icon"] == adorned_icon
    assert by_key[("UNIQUE", "Alpha's Howl", "Armoured Cap")]["icon"] == alpha_icon
    assert "icon" not in by_key[("UNIQUE", "Pale Sovereign's Demand", "Diamond")]
    assert "icon" not in by_key[("UNIQUE", "INCOMPLETE", "Diamond")]
    assert any(
        row.get("component") == "reviewed Unique CDN icons"
        and row.get("revision") == revision
        for row in payload["source_revisions"]
    )

    entries = payload["entries"]
    _replace_reviewed_identity_entries(
        entries,
        [{
            "namespace": "UNIQUE", "ref_name": "The Adorned",
            "base_ref": "Diamond",
            "names": {"en": "The Adorned", "ja": "飾り立てられしもの"},
        }],
        label="test",
    )
    _replace_reviewed_identity_variants(
        entries,
        [{
            "namespace": "UNIQUE", "ref_name": "Alpha's Howl",
            "base_ref": "Armoured Cap",
            "names": {"en": "Alpha's Howl", "ja": "アルファの遠吠え"},
        }],
        label="test",
    )
    refreshed = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in entries
    }
    assert refreshed[("UNIQUE", "The Adorned", "Diamond")]["icon"] == adorned_icon
    assert refreshed[("UNIQUE", "Alpha's Howl", "Armoured Cap")]["icon"] == alpha_icon


def test_runtime_identity_index_records_audited_unique_cdn_icons_from_ee2_v104():
    identity = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    assert any(
        row.get("component") == "reviewed Unique CDN icons"
        and row.get("revision") == EE2_UNIQUE_ICON_REVISION
        for row in identity.get("source_revisions", ())
    )
    uniques = [row for row in identity["entries"] if row.get("namespace") == "UNIQUE"]
    for row in uniques:
        if "icon" in row:
            assert row["ref_name"].upper() != "INCOMPLETE"
            assert row["icon"].startswith(POE_CDN_ICON_PREFIX)
            assert row["icon"] != "%NOT_FOUND%"
    diamonds = {
        row["ref_name"]: row for row in uniques if row.get("base_ref") == "Diamond"
    }
    assert len(diamonds) == 8
    assert sum("icon" in row for row in diamonds.values()) == 7
    assert "icon" not in diamonds["Pale Sovereign's Demand"]


def test_build_unique_candidates_index_is_reproducible_and_filters_stale_entries(tmp_path):
    items_en = tmp_path / "items_en.json"
    items_ja = tmp_path / "items_ja.json"
    identity_path = tmp_path / "identity_index.json"
    byrnabas_icon = "https://web.poecdn.com/gen/image/example/Byrnabas.png"
    adorned_icon = "https://web.poecdn.com/gen/image/example/Adorned.png"

    items_en.write_text(json.dumps({
        "result": [
            {
                "id": "accessory",
                "entries": [
                    {"name": "Byrnabas", "type": "Wide Belt", "flags": {"unique": True}},
                    {"name": "Birthright Buckle", "type": "Wide Belt", "flags": {"unique": True}},
                    {"name": "Birthright Buckle", "type": "Wide Belt", "flags": {"unique": True}},
                    {"type": "Wide Belt"},
                ],
            },
            {
                "id": "jewel",
                "entries": [
                    {"name": "The Adorned", "type": "Diamond", "flags": {"unique": True}},
                    {"name": "Pale Sovereign's Demand", "type": "Diamond", "flags": {"unique": True}},
                    {"name": "INCOMPLETE", "type": "Diamond", "flags": {"unique": True}},
                ],
            },
        ],
    }), encoding="utf-8")
    items_ja.write_text(json.dumps({
        "result": [
            {
                "id": "accessory",
                "entries": [
                    {"name": "バーナバス", "type": "幅広ベルト", "flags": {"unique": True}},
                    {"name": "遺産のバックル", "type": "幅広ベルト", "flags": {"unique": True}},
                    {"name": "遺産のバックル", "type": "幅広ベルト", "flags": {"unique": True}},
                    {"type": "幅広ベルト"},
                ],
            },
            {
                "id": "jewel",
                "entries": [
                    {"name": "飾り立てられしもの", "type": "ダイヤモンド", "flags": {"unique": True}},
                    {"name": "青白い君主の要求", "type": "ダイヤモンド", "flags": {"unique": True}},
                    {"name": "未完", "type": "ダイヤモンド", "flags": {"unique": True}},
                ],
            },
        ],
    }), encoding="utf-8")
    identity_path.write_text(json.dumps({
        "schema_version": 2,
        "source": "fixture",
        "source_revisions": [{
            "repository": "Kvan7/Exiled-Exchange-2",
            "revision": EE2_UNIQUE_ICON_REVISION,
            "component": "reviewed Unique CDN icons",
            "reason": "fixture",
        }],
        "entries": [
            {
                "namespace": "UNIQUE", "ref_name": "Brynabas", "base_ref": "Wide Belt",
                "names": {"en": "Byrnabas", "ja": "バーナバス"}, "icon": byrnabas_icon,
            },
            {
                "namespace": "UNIQUE", "ref_name": "Kingsguard", "base_ref": "Full Plate",
                "names": {"en": "Kingsguard", "ja": "キングスガード"}, "icon": adorned_icon,
            },
            {
                "namespace": "UNIQUE", "ref_name": "The Adorned", "base_ref": "Diamond",
                "names": {"en": "The Adorned", "ja": "飾り立てられしもの"}, "icon": adorned_icon,
            },
            {
                "namespace": "UNIQUE", "ref_name": "Pale Sovereign's Demand", "base_ref": "Diamond",
                "names": {"en": "Pale Sovereign's Demand", "ja": "青白い君主の要求"},
                "icon": "%NOT_FOUND%",
            },
        ],
    }), encoding="utf-8")

    first = build_unique_candidates_index(
        items_en, items_ja, identity_path=identity_path, verified_at="2026-12-18",
    )
    second = build_unique_candidates_index(
        items_en, items_ja, identity_path=identity_path, verified_at="2026-12-18",
    )
    assert first == second
    assert first["schema_version"] == 1
    assert first["source"]["verified_at"] == "2026-12-18"
    assert first["source"]["endpoints"]["items_en"] == {
        "url": OFFICIAL_TRADE2_ITEMS_EN_URL,
        "sha256": hashlib.sha256(items_en.read_bytes()).hexdigest(),
    }
    assert first["source"]["endpoints"]["items_ja"] == {
        "url": OFFICIAL_TRADE2_ITEMS_JA_URL,
        "sha256": hashlib.sha256(items_ja.read_bytes()).hexdigest(),
    }
    assert first["source"]["icon_source"]["revision"] == EE2_UNIQUE_ICON_REVISION
    assert first["entries"] == [
        {
            "base_ref": "Diamond",
            "candidates": [
                {"name": "Pale Sovereign's Demand", "ja": "青白い君主の要求"},
                {"name": "The Adorned", "ja": "飾り立てられしもの", "icon": adorned_icon},
            ],
        },
        {
            "base_ref": "Wide Belt",
            "candidates": [
                {"name": "Birthright Buckle", "ja": "遺産のバックル"},
                {"name": "Byrnabas", "ja": "バーナバス", "icon": byrnabas_icon},
            ],
        },
    ]


def test_runtime_unique_candidates_snapshot_matches_audited_official_invariants():
    payload = json.loads((OUTPUT / "unique_candidates.json").read_text(encoding="utf-8"))
    source = payload["source"]
    assert payload["schema_version"] == 1
    assert source["verified_at"] == "2026-12-18"
    assert source["endpoints"]["items_en"] == {
        "url": OFFICIAL_TRADE2_ITEMS_EN_URL,
        "sha256": "3d1bda6d456de3b3858c4d38e3b85a33597df14980e6b6901309477aae60af13",
    }
    assert source["endpoints"]["items_ja"] == {
        "url": OFFICIAL_TRADE2_ITEMS_JA_URL,
        "sha256": "0f7641225757c7fb2033369aec8a55b6a0ed73809922d835d8799e0d8a39a91e",
    }
    assert source["icon_source"]["revision"] == EE2_UNIQUE_ICON_REVISION

    entries = payload["entries"]
    multi = [row for row in entries if len(row["candidates"]) > 1]
    assert len(entries) == 701
    assert sum(len(row["candidates"]) for row in entries) == 817
    assert len(multi) == 71
    assert sum(len(row["candidates"]) for row in multi) == 187

    all_names = {
        candidate["name"]
        for row in entries
        for candidate in row["candidates"]
    }
    stale = {
        "Aerisvane's Wings", "Kingsguard", "The Dancing Mirage",
        "Infernoclasp", "Horns of Bynden", "Brynabas", "INCOMPLETE",
    }
    assert all_names.isdisjoint(stale)

    by_base = {row["base_ref"]: row["candidates"] for row in entries}
    assert len(by_base["Diamond"]) == 8
    assert [row["name"] for row in by_base["Wide Belt"]] == [
        "Birthright Buckle", "Byrnabas", "The Gnashing Sash",
    ]
    byrnabas = next(row for row in by_base["Wide Belt"] if row["name"] == "Byrnabas")
    assert byrnabas["ja"] == "バーナバス"
    assert byrnabas["icon"].startswith(POE_CDN_ICON_PREFIX)
    for row in entries:
        for candidate in row["candidates"]:
            assert candidate["name"] and candidate["ja"]
            assert "incomplete" not in candidate["name"].casefold()
            if "icon" in candidate:
                assert candidate["icon"].startswith(POE_CDN_ICON_PREFIX)
                assert candidate["icon"] != "%NOT_FOUND%"
