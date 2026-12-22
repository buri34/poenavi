from unittest.mock import Mock, patch

import pytest

from src.ui.main_window import MainWindow
from src.utils.log_watcher import LogWatcher
from src.utils.poe_progress_data import (
    get_auto_lap_triggers,
    get_special_lap_event,
    migrate_poe2_timer_state_to_act6,
)
from src.utils.poe_version_data import POE1, POE2, get_lap_labels

ACT4_CLEAR_LINE = "フードをかぶった者: 終わりだ、タヴァカイ。"
ACT6_CLEAR_LINE = "フードをかぶった者: ついに……終わったのだ！"


def test_poe2_one_point_zero_lap_layout_and_triggers():
    assert get_lap_labels(POE2) == [
        "Act 1",
        "Act 2",
        "Act 3",
        "Act 4",
        "Act 5",
        "Act 6",
    ]
    triggers = get_auto_lap_triggers(POE2)
    assert triggers["残骸"] == 5
    assert triggers["All That Remains"] == 5
    assert "ジッグラトの避難所" not in triggers
    assert "The Ziggurat Refuge" not in triggers
    assert get_special_lap_event(POE2, "act4_clear") == 4
    assert get_special_lap_event(POE2, "act6_clear") == 6
    assert get_special_lap_event(POE2, "final_clear") is None


@pytest.mark.parametrize("zone_name", ["残骸", "All That Remains"])
def test_entering_all_that_remains_records_act5_lap_once(zone_name):
    window = MainWindow.__new__(MainWindow)
    window.auto_lap = True
    window.is_running = True
    window.poe_version = POE2
    window.part2_mode = False
    window.current_act = 5
    window.record_lap = Mock(side_effect=lambda: setattr(window, "current_act", 6))

    window._try_auto_lap(zone_name)
    window._try_auto_lap(zone_name)

    window.record_lap.assert_called_once_with()


def test_act4_clear_dialogue_is_the_existing_act4_lap_condition():
    watcher = LogWatcher()
    watcher.set_poe_version(POE2)
    flags = []
    clears = []
    watcher.progress_flag_detected.connect(flags.append)
    watcher.act4_cleared.connect(lambda: clears.append(True))

    watcher._parse_line(f"2026/12/22 [INFO Client] {ACT4_CLEAR_LINE}")

    assert flags == ["act4_tavakai_dead"]
    assert clears == [True]


def test_act6_clear_dialogue_emits_only_in_poe2_mode():
    poe2_watcher = LogWatcher()
    poe2_watcher.set_poe_version(POE2)
    poe2_clears = []
    poe2_watcher.act6_cleared.connect(lambda: poe2_clears.append(True))

    poe2_watcher._parse_line(f"2026/12/22 [INFO Client] {ACT6_CLEAR_LINE}")
    poe2_watcher._parse_line("フードをかぶった者: ついに終わったのだ！")

    poe1_watcher = LogWatcher()
    poe1_watcher.set_poe_version(POE1)
    poe1_clears = []
    poe1_watcher.act6_cleared.connect(lambda: poe1_clears.append(True))
    poe1_watcher._parse_line(ACT6_CLEAR_LINE)

    assert poe2_clears == [True]
    assert poe1_clears == []


def test_act6_clear_handler_records_act6_lap_and_respects_pause():
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window.guide_follow_paused = False
    window._auto_lap_kitava = Mock()

    window.on_poe2_act6_cleared()
    window._auto_lap_kitava.assert_called_once_with(6)

    window.guide_follow_paused = True
    window.on_poe2_act6_cleared()
    window._auto_lap_kitava.assert_called_once_with(6)


def test_act6_is_the_final_timer_lap_without_a_separate_clear_slot():
    window = MainWindow.__new__(MainWindow)
    window.auto_lap = True
    window.is_running = True
    window.current_act = 6
    window.lap_times = [10, 20, 30, 40, 50, None]
    window.lap_record_order = [1, 2, 3, 4, 5]
    window.segment_recorder = Mock(segments=[])
    window.get_elapsed_time = Mock(return_value=60)
    window.update_lap_display = Mock()
    window._save_timer_state = Mock()
    window._has_pob_import_data = Mock(return_value=False)

    with patch("src.ui.main_window.LapRecorder.save_run") as save_run:
        window._auto_lap_kitava(6)

    assert window.lap_times == [10, 20, 30, 40, 50, 60]
    assert window.lap_record_order == [1, 2, 3, 4, 5, 6]
    assert window.current_act == 6
    save_run.assert_called_once()


def test_pre_1_0_eight_lap_state_keeps_act1_to_4_and_adds_act5_and_act6():
    saved = {
        "accumulated_time": 123.0,
        "lap_times": [10, 20, 30, 40, 50, 60, 70, 80],
        "lap_record_order": [1, 2, 3, 4, 6, 5, 7, 8],
        "current_act": 6,
        "segments": [],
    }

    migrated = migrate_poe2_timer_state_to_act6(saved)

    assert migrated["lap_times"] == [10, 20, 30, 40, None, None]
    assert migrated["lap_record_order"] == [1, 2, 3, 4]
    assert migrated["current_act"] == 5
    assert saved["lap_times"] == [10, 20, 30, 40, 50, 60, 70, 80]


def test_interim_ten_lap_state_drops_removed_interludes_and_clear_slot():
    saved = {
        "lap_times": [10, 20, 30, 40, 50, None, 70, 80, 90, 100],
        "lap_record_order": [1, 2, 3, 4, 5, 7, 8, 9, 10],
        "current_act": 8,
    }

    migrated = migrate_poe2_timer_state_to_act6(saved)

    assert migrated["lap_times"] == [10, 20, 30, 40, 50, None]
    assert migrated["lap_record_order"] == [1, 2, 3, 4, 5]
    assert migrated["current_act"] == 6


def test_current_timer_state_is_not_migrated_again():
    saved = {
        "lap_times": [None] * 6,
        "lap_record_order": [],
        "current_act": 1,
    }

    assert migrate_poe2_timer_state_to_act6(saved) is saved
