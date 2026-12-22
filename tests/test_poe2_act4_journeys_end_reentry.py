import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from src.ui.main_window import MainWindow
from src.utils.guide_data import (
    POE2_ACT4_HARTLIN_FLAG,
    POE2_ACT4_JOURNEYS_END_ZONE_ID,
    derive_guide_active_flags,
    get_zone_guide,
)
from src.utils.poe_version_data import POE2, get_town_zones
from src.utils.zone_data_poe2 import DEFAULT_ZONE_DATA_POE2


@pytest.fixture(scope="module")
def guide_data():
    return json.loads(Path("guide_data_poe2.json").read_text(encoding="utf-8"))


def _make_poe2_window(guide_data: dict) -> MainWindow:
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window.zone_data = DEFAULT_ZONE_DATA_POE2
    window.town_zones_by_version = {POE2: get_town_zones(POE2)}
    window.guide_data = guide_data
    window.config = {}
    window.progress_flags = set()
    window.zone_visit_counts = {}
    window._last_visit_key = None
    window._visited_town = False
    window._last_log_zone = None
    window._last_voicevox_guide_key = None
    window._poe2_act5_unknown_start_zone = None
    window._restoring = False
    window.is_running = False
    window.part2_mode = False
    window.part2_only_zones = set()
    window._in_lab = False
    window._lab_zone_id = None
    window.visit_override = None
    window.current_zone = None
    window.guide_font_size = 18
    window.player_level = 50
    window.monster_levels = {}
    window._current_area_note = ""
    window.zone_label = Mock()
    window.advice_label = Mock()
    window.level_label = Mock()
    window.guide_text_label = Mock()
    window.map_thumbnail = Mock()
    window.map_thumbnail.auto_open = False
    window.map_thumbnail.current_paths = []
    window._update_act4_checklist_for_zone = Mock()
    window._track_live_new_character_candidate = Mock()
    window._record_last_non_town_zone = Mock()
    window._handle_interlude_lap_progress = Mock()
    window._try_auto_lap = Mock()
    window._capture_poe2_act5_unknown_start = Mock()
    window._sync_gem_tracker_act_from_zone_act = Mock()
    window._save_progress_flags = Mock()
    window._update_area_note = Mock()
    window._update_poelab_link_visibility = Mock()
    window._speak_poe2_guide = Mock()
    return window


@pytest.mark.parametrize(
    "visit_counts",
    [
        None,
        {},
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: 0},
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: 1},
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: True},
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: "2"},
    ],
)
def test_first_visit_suppresses_persisted_hartlin_flag_for_display(
    guide_data, visit_counts,
):
    progress_flags = {POE2_ACT4_HARTLIN_FLAG}

    active_flags = derive_guide_active_flags(
        progress_flags,
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        visit_counts,
    )

    assert POE2_ACT4_HARTLIN_FLAG not in active_flags
    assert progress_flags == {POE2_ACT4_HARTLIN_FLAG}
    selected = get_zone_guide(
        guide_data,
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        visit=1,
        active_flags=active_flags,
    )
    assert "ハートリン船長" in selected["objective"]
    assert "オムニファビア" not in selected["objective"]


@pytest.mark.parametrize("visits", [2, 3])
def test_second_visit_without_dialogue_flag_keeps_default_guide(
    guide_data, visits,
):
    progress_flags = set()

    active_flags = derive_guide_active_flags(
        progress_flags,
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: visits},
    )

    assert POE2_ACT4_HARTLIN_FLAG not in active_flags
    assert progress_flags == set()
    selected = get_zone_guide(
        guide_data,
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        visit=visits,
        active_flags=active_flags,
    )
    assert "ハートリン船長" in selected["objective"]
    assert "オムニファビア" not in selected["objective"]


@pytest.mark.parametrize("visits", [2, 3])
def test_second_visit_with_dialogue_flag_activates_hartlin_stage(
    guide_data, visits,
):
    progress_flags = {POE2_ACT4_HARTLIN_FLAG}

    active_flags = derive_guide_active_flags(
        progress_flags,
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: visits},
    )

    assert POE2_ACT4_HARTLIN_FLAG in active_flags
    assert progress_flags == {POE2_ACT4_HARTLIN_FLAG}
    selected = get_zone_guide(
        guide_data,
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        visit=visits,
        active_flags=active_flags,
    )
    assert "フレイヤ・ハートリン" in selected["objective"]
    assert "オムニファビア" in selected["objective"]


def test_unrelated_flags_and_other_zones_are_preserved():
    progress_flags = {POE2_ACT4_HARTLIN_FLAG, "act4_tavakai_dead", "custom_flag"}

    first_visit_flags = derive_guide_active_flags(
        progress_flags,
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: 1},
    )
    assert first_visit_flags == {"act4_tavakai_dead", "custom_flag"}

    second_visit_without_flag = derive_guide_active_flags(
        {"custom_flag"},
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: 2},
    )
    assert second_visit_without_flag == {"custom_flag"}

    second_visit_with_flag = derive_guide_active_flags(
        {"custom_flag", POE2_ACT4_HARTLIN_FLAG},
        POE2_ACT4_JOURNEYS_END_ZONE_ID,
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: 2},
    )
    assert second_visit_with_flag == {"custom_flag", POE2_ACT4_HARTLIN_FLAG}

    other_zone_flags = derive_guide_active_flags(
        progress_flags,
        "poe2_act4_area16",
        {POE2_ACT4_JOURNEYS_END_ZONE_ID: 1, "poe2_act4_area16": 1},
    )
    assert other_zone_flags == progress_flags
    assert progress_flags == {
        POE2_ACT4_HARTLIN_FLAG,
        "act4_tavakai_dead",
        "custom_flag",
    }


def test_dialogue_flag_on_first_visit_is_recorded_without_switching_guide(
    guide_data,
):
    window = _make_poe2_window(guide_data)
    window.on_zone_entered("ケッジ湾")
    window.on_zone_entered("旅の終わり")

    first_html = window.guide_text_label.setText.call_args.args[0]
    assert "ハートリン船長" in first_html
    assert "オムニファビア" not in first_html

    window._save_progress_flags.reset_mock()
    window._speak_poe2_guide.reset_mock()

    window.set_progress_flag(POE2_ACT4_HARTLIN_FLAG)

    assert POE2_ACT4_HARTLIN_FLAG in window.progress_flags
    window._save_progress_flags.assert_called_once()
    after_flag_html = window.guide_text_label.setText.call_args.args[0]
    assert "ハートリン船長" in after_flag_html
    assert "オムニファビア" not in after_flag_html
    window._speak_poe2_guide.assert_not_called()


def test_town_mediated_reentry_without_flag_stays_default_and_duplicate_unchanged(
    guide_data,
):
    window = _make_poe2_window(guide_data)

    window.on_zone_entered("ケッジ湾")
    window.on_zone_entered("旅の終わり")
    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 1
    assert "ハートリン船長" in window.guide_text_label.setText.call_args.args[0]

    # Duplicate same-zone log line without visiting town must not increment.
    window.on_zone_entered("旅の終わり")
    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 1
    assert "ハートリン船長" in window.guide_text_label.setText.call_args.args[0]
    assert "オムニファビア" not in window.guide_text_label.setText.call_args.args[0]

    # Visit town, then re-enter Journey's End without any dialogue flag.
    window.on_zone_entered("キングスマーチ")
    assert window._visited_town is True
    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 1

    window.on_zone_entered("旅の終わり")
    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 2
    assert window._visited_town is False
    assert POE2_ACT4_HARTLIN_FLAG not in window.progress_flags
    reentry_html = window.guide_text_label.setText.call_args.args[0]
    assert "ハートリン船長" in reentry_html
    assert "オムニファビア" not in reentry_html

    # Duplicate same-zone log line after visit 2 without town must not increment.
    window.on_zone_entered("旅の終わり")
    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 2


def test_town_mediated_reentry_with_flag_switches_guide(guide_data):
    window = _make_poe2_window(guide_data)

    window.on_zone_entered("ケッジ湾")
    window.on_zone_entered("旅の終わり")
    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 1

    window.set_progress_flag(POE2_ACT4_HARTLIN_FLAG)
    assert POE2_ACT4_HARTLIN_FLAG in window.progress_flags
    assert "ハートリン船長" in window.guide_text_label.setText.call_args.args[0]
    assert "オムニファビア" not in window.guide_text_label.setText.call_args.args[0]

    # Visit town, then re-enter Journey's End with dialogue flag persisted.
    window.on_zone_entered("キングスマーチ")
    assert window._visited_town is True

    window.on_zone_entered("旅の終わり")
    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 2
    assert window._visited_town is False
    reentry_html = window.guide_text_label.setText.call_args.args[0]
    assert "フレイヤ・ハートリン" in reentry_html
    assert "オムニファビア" in reentry_html

    # Duplicate same-zone log line after visit 2 without town must not increment.
    window.on_zone_entered("旅の終わり")
    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 2


def test_non_town_round_trip_counts_as_second_visit_but_still_requires_flag(
    guide_data,
):
    window = _make_poe2_window(guide_data)

    window.on_zone_entered("ケッジ湾")
    window.on_zone_entered("旅の終わり")
    window.on_zone_entered("ケッジ湾")
    window.on_zone_entered("旅の終わり")

    assert window.zone_visit_counts[POE2_ACT4_JOURNEYS_END_ZONE_ID] == 2
    without_flag_html = window.guide_text_label.setText.call_args.args[0]
    assert "ハートリン船長" in without_flag_html
    assert "オムニファビア" not in without_flag_html

    window.set_progress_flag(POE2_ACT4_HARTLIN_FLAG)

    with_flag_html = window.guide_text_label.setText.call_args.args[0]
    assert "フレイヤ・ハートリン" in with_flag_html
    assert "オムニファビア" in with_flag_html
