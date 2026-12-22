from types import SimpleNamespace
from unittest.mock import Mock

from src.ui.main_window import MainWindow
from src.utils.log_watcher import LogWatcher


def make_window(current_zone="海岸"):
    window = MainWindow.__new__(MainWindow)
    window.current_zone = current_zone
    window.guide_follow_paused = False
    window._guide_follow_pause_origin_zone = None
    window._guide_follow_latest_zone = None
    window.guide_follow_toggle_btn = Mock()
    window.guide_follow_status_label = Mock()
    window.on_zone_entered = Mock()
    return window


def test_pause_collapses_log_entries_to_latest_zone_without_processing_them():
    window = make_window()

    window.toggle_guide_follow()
    window._on_log_zone_entered("水没した海底洞窟")
    window._on_log_zone_entered("船の墓場")

    assert window.guide_follow_paused is True
    assert window._guide_follow_pause_origin_zone == "海岸"
    assert window._guide_follow_latest_zone == "船の墓場"
    window.on_zone_entered.assert_not_called()
    window.guide_follow_status_label.setText.assert_called_with(
        "⏸ 追従一時停止中｜現在地: 船の墓場"
    )


def test_real_log_entry_reaches_pause_boundary_without_guide_side_effects():
    window = make_window()
    window.toggle_guide_follow()
    watcher = LogWatcher()
    watcher.zone_entered.connect(window._on_log_zone_entered)

    watcher._parse_line(
        "2026/12/18 10:00:00 123456 abc [INFO Client 1234] "
        ": You have entered The Ship Graveyard."
    )

    assert window._guide_follow_latest_zone == "The Ship Graveyard"
    window.on_zone_entered.assert_not_called()


def test_resume_processes_only_latest_different_zone_once():
    window = make_window()
    window.toggle_guide_follow()
    window._on_log_zone_entered("水没した海底洞窟")
    window._on_log_zone_entered("船の墓場")

    window.toggle_guide_follow()

    assert window.guide_follow_paused is False
    assert window._guide_follow_latest_zone is None
    window.on_zone_entered.assert_called_once_with(
        "船の墓場", actual_entry=True
    )


def test_resume_same_zone_repaints_without_entry_side_effects():
    window = make_window()
    window.toggle_guide_follow()
    window._on_log_zone_entered("海岸")

    window.toggle_guide_follow()

    window.on_zone_entered.assert_called_once_with("海岸", actual_entry=False)


def test_log_progress_and_special_events_are_ignored_while_paused():
    window = make_window()
    window.guide_follow_paused = True
    window.set_progress_flag = Mock()
    window.poe_version = "poe1"
    window.part2_mode = False
    window._set_part2 = Mock()
    window._auto_lap_kitava = Mock()
    window._update_guide_and_map = Mock()

    window._on_log_progress_flag_detected("boss_dead")
    window.on_kitava_defeated()
    window.on_act10_cleared()
    window.on_poe2_act4_cleared()
    window.on_poe2_act6_cleared()

    window.set_progress_flag.assert_not_called()
    window._set_part2.assert_not_called()
    window._auto_lap_kitava.assert_not_called()
    window._update_guide_and_map.assert_not_called()


def test_level_display_updates_but_guide_progress_does_not_while_paused():
    window = make_window()
    window.guide_follow_paused = True
    window.level_label = Mock()
    window._twilight_strand_entered = True
    window._reset_guide_progress_state = Mock()

    window.on_level_up("Ranger", 2)

    assert window.player_level == 2
    window.level_label.setText.assert_called_once_with("キャラLv. 2")
    window._reset_guide_progress_state.assert_not_called()
    window.on_zone_entered.assert_not_called()


def test_manual_visit_switch_still_updates_guide_while_paused():
    window = make_window()
    window.guide_follow_paused = True
    window.visit_override = None
    window.zone_visit_counts = {"act1_area2": 1}
    window._update_visit_btn = Mock()
    window._current_zone_id = Mock(return_value="act1_area2")
    window._update_guide_and_map = Mock()

    window.toggle_visit_override()

    assert window.visit_override == 1
    window._update_guide_and_map.assert_called_once_with(
        "海岸", "act1_area2", 1
    )


def test_timer_stop_and_start_do_not_release_guide_pause():
    window = make_window(current_zone="")
    window.guide_follow_paused = True
    window.timer_ready = False
    window.timer = Mock()
    window.is_running = True
    window.start_time = 10.0
    window.accumulated_time = 5.0
    window._save_timer_state = Mock()
    window._refresh_ready_button = Mock()
    window._set_timer_ready = Mock()
    window._record_zone_segment = Mock()

    window.stop_timer()
    window.start_timer()

    assert window.guide_follow_paused is True


def test_reset_and_saved_timer_restore_release_pause_without_syncing_latest():
    window = make_window()
    window.poe_version = "poe1"
    window.guide_follow_paused = True
    window._guide_follow_pause_origin_zone = "海岸"
    window._guide_follow_latest_zone = "船の墓場"
    window.config = {"confirm_reset": False}
    window.accumulated_time = 0.0
    window.is_running = False
    window.lap_times = [None]
    window.lap_record_order = []
    window.segment_recorder = SimpleNamespace(segments=[], reset=Mock())
    window.update_text = Mock()
    window.update_lap_display = Mock()
    window._set_part2 = Mock()
    window.zone_visit_counts = {}
    window.visit_override = None
    window._update_visit_btn = Mock()
    window.map_thumbnail = Mock()
    window._clear_saved_timer = Mock()
    window._set_timer_ready = Mock()
    window._refresh_ready_button = Mock()
    window.stop_timer = Mock()

    window.reset_timer()

    assert window.guide_follow_paused is False
    window.on_zone_entered.assert_not_called()

    window.guide_follow_paused = True
    window._guide_follow_latest_zone = "水没した海底洞窟"
    window._load_timer_state_payload = Mock(return_value=None)
    window._migrate_legacy_timer_state_from_config = Mock(return_value=None)

    window._restore_timer_state()

    assert window.guide_follow_paused is False
    assert window._guide_follow_latest_zone is None
    window.on_zone_entered.assert_not_called()


def test_guide_follow_button_labels_and_tooltips():
    window = MainWindow.__new__(MainWindow)
    btn = Mock()
    window.guide_follow_toggle_btn = btn

    window.guide_follow_paused = False
    window._refresh_guide_follow_button()
    btn.setText.assert_called_with("ガイド追従を一時停止")
    btn.setToolTip.assert_called_with("タイマーを止めずにClient.txtからの自動追従だけを止めます")

    window.guide_follow_paused = True
    window._refresh_guide_follow_button()
    btn.setText.assert_called_with("ガイド追従を再開")
    btn.setToolTip.assert_called_with("最新の現在地へ同期してガイド追従を再開します")


def test_guide_progress_reset_button_uses_normal_follow_style():
    window = MainWindow.__new__(MainWindow)

    window.guide_follow_paused = False
    normal_follow_style = window._guide_follow_button_style()
    reset_style = window._guide_header_button_style()

    window.guide_follow_paused = True
    paused_follow_style = window._guide_follow_button_style()

    assert reset_style == normal_follow_style
    assert reset_style != paused_follow_style
