from __future__ import annotations

import json

from scripts.build_poetore_poe2_stat_resolvers import (
    EXPECTED_GROUP_COUNT,
    EXPECTED_STRATEGIES,
    _official_entries,
)


def test_official_entries_are_keyed_by_complete_trade_id(tmp_path):
    source = tmp_path / "stats.json"
    source.write_text(json.dumps({
        "result": [
            {"entries": [
                {"id": "explicit.stat_1", "type": "explicit", "text": "One"},
                {"id": "skill.test", "type": "skill", "text": "Skill"},
            ]},
        ],
    }), encoding="utf-8")

    assert _official_entries(source) == {
        "explicit.stat_1": {
            "id": "explicit.stat_1", "type": "explicit", "text": "One",
        },
        "skill.test": {"id": "skill.test", "type": "skill", "text": "Skill"},
    }


def test_generator_inventory_contract_matches_reviewed_ee2_revision():
    assert EXPECTED_GROUP_COUNT == 47
    assert EXPECTED_STRATEGIES == {
        "select": 30,
        "trivial-merge": 14,
        "filter": 1,
        "only-type": 1,
        "with-ref": 1,
    }
