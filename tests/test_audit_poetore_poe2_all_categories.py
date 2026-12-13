from __future__ import annotations

import importlib.util
import json
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[1] / "scripts" / "audit_poetore_poe2_all_categories.py"
)
ROOT = MODULE_PATH.parents[1]
SPEC = importlib.util.spec_from_file_location("audit_poetore_poe2_all_categories", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(MODULE)


def test_parse_poe2db_extracts_title_and_whiteitem_identity():
    parsed = MODULE.parse_poe2db(
        b"<title>Embroidered Boots - PoE2DB</title>"
        b'<a class="whiteitem Boots" href="Embroidered_Boots">'
        b"Embroidered Boots</a>"
    )

    assert parsed.title == "Embroidered Boots"
    assert parsed.rows == [
        ("Embroidered_Boots", "whiteitem Boots", "Embroidered Boots")
    ]


def test_official_missing_respects_namespaces_and_aliases():
    items = {
        "result": [
            {
                "id": "armour",
                "entries": [
                    {"type": "Known Boots"},
                    {"type": "Old Alias Boots"},
                    {"type": "New Boots"},
                ],
            },
            {
                "id": "gem",
                "entries": [
                    {"type": "Known Support"},
                    {"type": "Uncut Skill Gem"},
                    {"type": "New Support"},
                ],
            },
        ]
    }
    identity = [
        {
            "namespace": "ITEM",
            "ref_name": "Known Boots",
            "names": {"en": "Known Boots"},
            "aliases": {"en": ["Old Alias Boots"]},
        },
        {
            "namespace": "ITEM",
            "ref_name": "Uncut Skill Gem",
            "names": {"en": "Uncut Skill Gem"},
        },
        {
            "namespace": "GEM",
            "ref_name": "Known Support",
            "names": {"en": "Known Support"},
        },
    ]

    assert MODULE._official_missing(items, identity) == [
        {"kind": "type", "group": "armour", "name": "New Boots"},
        {"kind": "type", "group": "gem", "name": "New Support"},
    ]


def test_reviewed_all_category_overrides_are_present_in_runtime_identity_index():
    reviewed = json.loads(
        (ROOT / "scripts" / "poetore-poe2-all-category-reviewed-overrides.json").read_text(
            encoding="utf-8"
        )
    )
    runtime = json.loads(
        (ROOT / "data" / "poetore" / "poe2" / "identity_index.json").read_text(
            encoding="utf-8"
        )
    )
    runtime_by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in runtime["entries"]
    }

    assert len(reviewed["identity_entries"]) == 176
    assert len(reviewed["identity_alias_updates"]) == 11
    assert {row["name"] for row in reviewed["held_identities"]} == {
        "Heavy Projectiles II", "Pinned",
    }
    for expected in reviewed["identity_entries"]:
        key = (
            expected["namespace"], expected["ref_name"], expected.get("base_ref", ""),
        )
        assert runtime_by_key[key] == expected

    for update in reviewed["identity_alias_updates"]:
        key = (
            update["namespace"], update["ref_name"], update.get("base_ref", ""),
        )
        actual = runtime_by_key[key]
        assert actual["names"] | update["names"] == actual["names"]
        for language, aliases in update["preserve_as_aliases"].items():
            assert set(aliases) <= set(actual["aliases"][language])


def test_alias_audit_baseline_accepts_already_applied_current_name():
    ref_name, current, previous = MODULE.IDENTITY_ALIAS_UPDATES[0]
    target = {
        "namespace": "ITEM",
        "ref_name": ref_name,
        "names": {"ja": current},
        "aliases": {"ja": [previous]},
    }

    assert MODULE._valid_alias_baseline(target, current, previous)
