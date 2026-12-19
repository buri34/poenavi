import importlib.util
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[1] / "scripts" / "build_poetore_poe2_desecration_tiers.py"
)
SPEC = importlib.util.spec_from_file_location("build_poetore_poe2_desecration_tiers", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(MODULE)


def test_spawn_weight_uses_first_matching_base_tag():
    row = {"weights": [("boots", 0), ("str_armour", 1), ("default", 0)]}
    profile = {"tags": ["boots", "str_armour", "armour", "default"]}
    assert MODULE.spawn_weight(row, profile) == 0


def test_warstaff_base_is_emitted_as_quarterstaff():
    assert MODULE.concrete_base_category("staff", ("staff",)) == "staff"
    assert MODULE.concrete_base_category("staff", ("warstaff",)) == "quarterstaff"
    assert MODULE.concrete_base_category("traptool", ("trap",)) == "trap"


def test_trap_base_profiles_are_emitted(tmp_path):
    (tmp_path / "traptool.lua").write_text(
        'itemBases["Clockwork Trap"] = {\n'
        'type = "Trap",\n'
        'tags = { trap = true, traptool = true, weapon = true, default = true },\n'
        '}\n',
        encoding="utf-8",
    )

    profiles = MODULE.parse_base_profiles(tmp_path)

    assert len(profiles) == 1
    assert profiles[0]["category"] == "trap"
    assert {"trap", "traptool", "weapon"} <= set(profiles[0]["tags"])


def test_positive_weight_named_tag_selects_category_specific_veiled_mod():
    row = {
        "source": "ModVeiled",
        "mod_id": "AbyssModTrapUlamanSuffixTrapLimit",
        "type": "Suffix",
        "group": "TrapGlobalLimit",
        "level": 65,
        "weights": [("trap", 1), ("default", 0), ("ulaman_mod", 1)],
        "mod_tags": [],
        "trade_hashes": {"1010044143": ["+1 to Trap Limit"]},
    }
    profiles = [{"id": "p000", "category": "trap", "tags": ["trap", "default"]}]

    selected = MODULE.classify([row], profiles)

    assert len(selected) == 1
    assert selected[0]["pool"] == "desecration_exclusive"
    assert selected[0]["profiles"] == ["p000"]


def test_trade_hashes_discards_blank_auxiliary_hashes():
    body = (
        'tradeHashes = { [2001530951] = { "" }, '
        '[3417757416] = { "(15-25)% increased Cooldown Recovery Rate for throwing Traps" }, }'
    )

    assert MODULE.trade_hashes(body) == {
        "3417757416": [
            "(15-25)% increased Cooldown Recovery Rate for throwing Traps",
        ],
    }


def test_value_ranges_accepts_pob_rolls_and_trade_local_suffix():
    assert MODULE.value_ranges(
        "# to Accuracy Rating (Local)", "+(47-72) to Accuracy Rating",
    ) == [[47.0, 72.0]]


def test_value_ranges_accepts_fixed_roll():
    assert MODULE.value_ranges(
        "#% increased Movement Speed", "30% increased Movement Speed",
    ) == [[30.0, 30.0]]


def test_directional_part_uses_pob2_polarity_for_text_and_range():
    resolved = MODULE.resolve_directional_part(
        "#% increased Attribute Requirements",
        "要求能力値が#%増加する",
        "25% reduced Attribute Requirements",
    )
    assert resolved == {
        "en": "#% reduced Attribute Requirements",
        "ja": "要求能力値が#%減少する",
        "ranges": [[25.0, 25.0]],
        "direction": "decrease",
    }


def test_directional_part_does_not_guess_when_more_than_direction_differs():
    assert MODULE.resolve_directional_part(
        "#% increased Attribute Requirements",
        "要求能力値が#%増加する",
        "25% reduced Mana Requirements",
    ) is None


def test_reviewed_fixed_source_value_uses_explicit_range_override():
    parts = MODULE.build_parts(
        {
            "trade_hashes": {
                "2250681686": ["Grenade Skills have +3 Cooldown Uses"],
            },
        },
        {
            "2250681686": [{
                "id": "desecrated.stat_2250681686",
                "type": "desecrated",
                "text": {
                    "en": "Grenade Skills have +# Cooldown Use",
                    "ja": "グレネードスキルのクールダウン使用回数 +#",
                },
            }],
        },
    )
    assert parts[0]["ranges"] == [[3.0, 3.0]]
    assert "current PoB2 fixed value" in parts[0]["range_override_evidence"]


def test_1_0_export_placeholder_uses_last_verified_range():
    parts = MODULE.build_parts(
        {
            "trade_hashes": {
                "3694078435": [
                    "You take {0:+%}% of damage from Blocked Hits while Blocking",
                ],
            },
        },
        {
            "3694078435": [{
                "id": "desecrated.stat_3694078435",
                "type": "desecrated",
                "text": {
                    "en": "You take #% of damage from Blocked Hits while Blocking",
                    "ja": "ブロック中にブロックしたヒットからダメージの#%を受ける",
                },
            }],
        },
    )
    assert parts[0]["ranges"] == [[8.0, 15.0]]
    assert "e7b50fa682e5617aa930bbdbd293f9acb36c1842" in (
        parts[0]["range_override_evidence"]
    )


def test_reviewed_legacy_stat_text_is_preserved_for_existing_ocr_fixtures():
    aliases = {
        "en": ["Attacks with this Weapon Penetrate #% Fire Resistance"],
        "ja": ["この武器によるアタックは#%の火耐性を貫通する"],
    }
    parts = MODULE.build_parts(
        {"trade_hashes": {"3398283493": [
            "Hits with this Weapon Penetrate (15-25)% Fire Resistance",
        ]}},
        {"3398283493": [{
            "id": "desecrated.stat_3398283493",
            "type": "desecrated",
            "text": {
                "en": "Hits with this Weapon Penetrate #% Fire Resistance",
                "ja": "この武器によるヒットは#%の火耐性を貫通する",
            },
            "text_aliases": aliases,
        }]},
    )

    assert parts[0]["text_aliases"] == aliases


def test_generated_database_has_audited_population_and_fixed_sources():
    payload = __import__("json").loads(MODULE.DEFAULT_OUTPUT.read_text(encoding="utf-8"))
    assert len(payload["profiles"]) == 529
    assert len(payload["entries"]) == 1722
    assert payload["source"]["pob2_revision"] == (
        "868135ae474ee4014a32e3bd6a4a1d7a6e1ad4e9"
    )
    assert payload["diagnostics"]["selected_rows"] == 1722
    assert payload["diagnostics"]["fully_matchable_rows"] == 1711
    assert len(payload["diagnostics"]["rows_with_unparsed_parts"]) == 11
    assert len(payload["diagnostics"]["polarity_adjusted_rows"]) == 24
    assert payload["diagnostics"]["source_range_override_rows"] == [
        "AbyssModShieldUlamanSuffixLightningTakenAsPhysAndGlancingWhileActiveBlocking",
        "GrenadeSkillAdditionalCooldownUse3",
    ]
    assert payload["diagnostics"]["mixed_fixed_dynamic_parts"] == 73
    assert payload["diagnostics"]["mixed_fixed_dynamic_templates"] == 32
    assert payload["diagnostics"]["numeric_skeleton_collisions"] == []
    assert len(payload["source"]["pob2_bases_sha256"]) == 64

    requirements = next(
        row for row in payload["entries"]
        if row["mod_id"] == "ReducedLocalAttributeRequirements3"
    )
    assert requirements["parts"][0]["text"]["ja"] == "要求能力値が#%減少する"
    assert requirements["parts"][0]["ranges"] == [[25.0, 25.0]]
    assert requirements["parts"][0]["direction"] == "decrease"

    source_ids = {
        mod_id
        for row in payload["entries"]
        for mod_id in row["mod_id"].split(";")
    }
    for prefix in (
        "AbyssModDagger", "AbyssModTrap", "AbyssMod1HSword", "AbyssMod2HSword",
    ):
        assert sum(mod_id.startswith(prefix) for mod_id in source_ids) == 12
