from unittest.mock import Mock

import pytest

from src.ui.main_window import MainWindow
from src.utils.poe2_act2_levels import (
    resolve_poe2_act2_area_level,
    resolve_poe2_act2_next_route,
)
from src.utils.poe_version_data import POE1, POE2

ROUTE_CASES = {
    "keth": {
        "zones": {
            "poe2_act2_area06": (21, 23, 25),
            "poe2_act2_area07": (22, 24, 26),
            "poe2_act2_area08": (23, 25, 27),
        },
        "other_completion_zones": ("poe2_act2_area11", "poe2_act2_area14"),
        "own_completion_zone": "poe2_act2_area08",
    },
    "mastodon": {
        "zones": {
            "poe2_act2_area10": (21, 24, 26),
            "poe2_act2_area11": (22, 25, 27),
        },
        "other_completion_zones": ("poe2_act2_area08", "poe2_act2_area14"),
        "own_completion_zone": "poe2_act2_area11",
    },
    "titan": {
        "zones": {
            "poe2_act2_area13": (21, 24, 26),
            "poe2_act2_area14": (22, 25, 27),
        },
        "other_completion_zones": ("poe2_act2_area08", "poe2_act2_area11"),
        "own_completion_zone": "poe2_act2_area14",
    },
}


@pytest.mark.parametrize("route", ROUTE_CASES)
def test_route_levels_follow_completed_other_routes(route):
    case = ROUTE_CASES[route]
    first_other, second_other = case["other_completion_zones"]
    visit_states = (
        ({}, 0),
        ({first_other: 1}, 1),
        ({second_other: 1}, 1),
        ({first_other: 1, second_other: 1}, 2),
    )

    for zone_id, expected_levels in case["zones"].items():
        for visits, expected_stage in visit_states:
            assert resolve_poe2_act2_area_level(zone_id, visits) == expected_levels[expected_stage]


@pytest.mark.parametrize("route", ROUTE_CASES)
def test_own_route_completion_does_not_raise_its_levels(route):
    case = ROUTE_CASES[route]
    visits = {case["own_completion_zone"]: 1}

    for zone_id, expected_levels in case["zones"].items():
        assert resolve_poe2_act2_area_level(zone_id, visits) == expected_levels[0]


def test_league_1_0_second_route_levels_match_observed_keth_and_mastodon_values():
    keth_completed = {"poe2_act2_area08": 1}
    assert resolve_poe2_act2_area_level("poe2_act2_area10", keth_completed) == 24
    assert resolve_poe2_act2_area_level("poe2_act2_area11", keth_completed) == 25

    mastodon_completed = {"poe2_act2_area11": 1}
    assert resolve_poe2_act2_area_level("poe2_act2_area06", mastodon_completed) == 23
    assert resolve_poe2_act2_area_level("poe2_act2_area07", mastodon_completed) == 24
    assert resolve_poe2_act2_area_level("poe2_act2_area08", mastodon_completed) == 25


@pytest.mark.parametrize("visit_counts", (None, {}, {"poe2_act2_area08": "1"}, {"poe2_act2_area08": True}))
def test_non_numeric_or_missing_visit_counts_are_not_completed(visit_counts):
    assert resolve_poe2_act2_area_level("poe2_act2_area10", visit_counts) == 21


def test_non_branch_area_uses_normal_level_resolution():
    assert resolve_poe2_act2_area_level("poe2_act2_area12", {"poe2_act2_area08": 1}) is None
    assert resolve_poe2_act2_area_level(None, {}) is None


@pytest.mark.parametrize(
    ("zone_id", "visit_counts", "expected"),
    (
        ("poe2_act2_area08", {}, "mastodon"),
        ("poe2_act2_area08", {"poe2_act2_area11": 1}, "titan"),
        (
            "poe2_act2_area08",
            {"poe2_act2_area11": 1, "poe2_act2_area14": 1},
            "onward",
        ),
        ("poe2_act2_area11", {}, "keth"),
        ("poe2_act2_area11", {"poe2_act2_area08": 1}, "titan"),
        (
            "poe2_act2_area11",
            {"poe2_act2_area08": 1, "poe2_act2_area14": 1},
            "onward",
        ),
        ("poe2_act2_area14", {}, "mastodon"),
        ("poe2_act2_area14", {"poe2_act2_area11": 1}, "keth"),
        (
            "poe2_act2_area14",
            {"poe2_act2_area11": 1, "poe2_act2_area08": 1},
            "onward",
        ),
    ),
)
def test_route_endpoint_resolves_one_of_three_next_guide_patterns(
    zone_id, visit_counts, expected,
):
    assert resolve_poe2_act2_next_route(zone_id, visit_counts) == expected


def test_next_route_resolution_is_limited_to_route_endpoints():
    assert resolve_poe2_act2_next_route("poe2_act2_area10", {}) is None
    assert resolve_poe2_act2_next_route(None, {}) is None


def test_main_window_resolves_dynamic_level_for_display_and_exp_guidance():
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window.zone_visit_counts = {"poe2_act2_area11": 1}

    assert window._resolve_campaign_zone_level("poe2_act2_area06", 21) == 23
    assert window._resolve_campaign_zone_level("poe2_act2_area12", 22) == 22


def test_poe1_level_resolution_is_unchanged():
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE1
    window.zone_visit_counts = {
        "poe2_act2_area08": 1,
        "poe2_act2_area11": 1,
        "poe2_act2_area14": 1,
    }

    assert window._resolve_campaign_zone_level("poe2_act2_area06", 99) == 99


def test_dynamic_level_is_passed_to_mini_navi_exp_guidance():
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window.zone_visit_counts = {"poe2_act2_area11": 1}
    window.zone_data = {
        "Act 2": [
            {
                "id": "poe2_act2_area06",
                "zone": "ケス",
                "zone_en": "Keth",
                "level": 21,
            }
        ]
    }
    window.guide_data = {
        "poe2_act2_area06": {
            "objective": "ケスを攻略する",
            "mini_navi": {"text": "ケスを攻略する"},
        }
    }
    window.config = {"mini_guide_overlay": {"enabled": True, "display_mode": "standard"}}
    window.progress_flags = set()
    window.visit_override = None
    window.part2_mode = False
    window.guide_font_size = 18
    window.player_level = 21
    window.monster_levels = {}
    window._restoring = False
    window._current_area_note = ""
    window.guide_text_label = Mock()
    window.mini_navi_overlay = Mock()
    window.map_thumbnail = Mock()
    window._update_area_note = Mock()
    window._update_poelab_link_visibility = Mock()
    window._is_mini_navi_available = Mock(return_value=True)

    window._update_guide_and_map("ケス", "poe2_act2_area06", 1)

    exp_guide = window.mini_navi_overlay.update_content.call_args.args[1]
    assert exp_guide["enemy_level"] == 23


def test_main_window_selects_dynamic_route_guide_from_visit_counts():
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window.zone_visit_counts = {"poe2_act2_area08": 1}
    window.zone_data = {
        "Act 2": [
            {
                "id": "poe2_act2_area11",
                "zone": "骨の穴",
                "zone_en": "The Bone Pits",
                "level": 22,
            }
        ]
    }
    window.guide_data = {
        "poe2_act2_area11": {
            "default": {
                "objective": "通常本文",
                "mini_navi": {"text": "通常みにナビ"},
            },
            "flags": {},
            "act2_route_guides": {
                "titan": {
                    "objective": "タイタンへ向かう本文",
                    "mini_navi": {"text": "タイタンへ向かうみにナビ"},
                }
            },
        }
    }
    window.config = {
        "mini_guide_overlay": {"enabled": True, "display_mode": "standard"},
    }
    window.progress_flags = set()
    window.visit_override = None
    window.part2_mode = False
    window.guide_font_size = 18
    window.player_level = 22
    window.monster_levels = {}
    window._restoring = False
    window._current_area_note = ""
    window.guide_text_label = Mock()
    window.mini_navi_overlay = Mock()
    window.map_thumbnail = Mock()
    window._update_area_note = Mock()
    window._update_poelab_link_visibility = Mock()
    window._is_mini_navi_available = Mock(return_value=True)

    window._update_guide_and_map("骨の穴", "poe2_act2_area11", 1)

    assert "タイタンへ向かう本文" in window.guide_text_label.setText.call_args.args[0]
    mini_guide = window.mini_navi_overlay.update_content.call_args.args[0]
    assert mini_guide["text"] == "タイタンへ向かうみにナビ"
