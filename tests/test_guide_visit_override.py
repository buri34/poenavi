import os
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from src.ui.main_window import MainWindow, POE1, POE2


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _make_visit_window(app, *, version=POE1):
    window = MainWindow.__new__(MainWindow)
    window.poe_version = version
    window.part2_mode = False
    window.visit_override = None
    window.visit_btn = QPushButton("自動")
    window.current_zone = ""
    window._current_zone_id = None
    window._current_zone_name = ""
    window._current_area_note = ""
    window.area_note_edit_button = QPushButton()
    window.area_note_label = QLabel()
    window.area_note_frame = QWidget()
    window.poelab_link_button = QPushButton()
    window._current_poelab_type = None
    window.guide_text_label = QLabel("初期ガイド")
    window.zone_label = QLabel()
    window.advice_label = QLabel()
    window.guide_font_size = 14
    window.config = {"poe_version": version, "mini_guide_overlay": {}}
    window.progress_flags = set()
    window.zone_visit_counts = {}
    window.monster_levels = {}
    window._restoring = False
    window._in_lab = False
    window._lab_zone_id = None
    window._visited_town = False
    window._last_visit_key = None
    window.is_running = False
    window.auto_lap = False
    window.map_thumbnail = MagicMock()
    window.map_thumbnail.auto_open = False
    window.map_thumbnail.current_paths = ()
    window.zone_data = {
        "Act 1": [
            {"id": "act1_area2", "zone": "海岸", "level": 2},
            {"id": "act1_area1", "zone": "ライオンアイの見張り場", "level": 1},
        ]
    }
    window.town_zones_by_version = {
        POE1: ["ライオンアイの見張り場"],
        POE2: ["クリアフェルの野営地"],
    }
    window.guide_data = {
        "act1_area2": {
            "visits": {
                "1": {"objective": "1回目ガイド: ウェイポイント起動"},
                "2": {"objective": "2回目ガイド: 潮だまりの島へ"},
            }
        }
    }
    window._reset_poelab_link_button = MagicMock()
    window._update_act4_checklist_for_zone = MagicMock()
    window._save_progress_flags = MagicMock()
    window._is_mini_navi_available = MagicMock(return_value=False)
    return window


def test_visit_override_cycles_auto_1_2_auto_after_area_note_sets_zone_id(app, monkeypatch):
    window = _make_visit_window(app, version=POE1)
    monkeypatch.setattr("src.ui.main_window.get_area_note", lambda *_a: "")
    window.current_zone = "海岸"
    window.zone_visit_counts = {"act1_area2": 2}
    # Simulate real runtime state where _update_area_note sets self._current_zone_id = "act1_area2"
    window._update_guide_and_map("海岸", "act1_area2", 2)
    assert window._current_zone_id == "act1_area2"
    assert "2回目ガイド" in window.guide_text_label.text()

    # auto -> 1回目
    window.toggle_visit_override()
    assert window.visit_override == 1
    assert window.visit_btn.text() == "1回目"
    assert "1回目ガイド" in window.guide_text_label.text()
    assert window.zone_visit_counts == {"act1_area2": 2}

    # 1回目 -> 2回目
    window.toggle_visit_override()
    assert window.visit_override == 2
    assert window.visit_btn.text() == "2回目"
    assert "2回目ガイド" in window.guide_text_label.text()
    assert window.zone_visit_counts == {"act1_area2": 2}

    # 2回目 -> 自動 (falls back to recorded visit count = 2)
    window.toggle_visit_override()
    assert window.visit_override is None
    assert window.visit_btn.text() == "自動"
    assert "2回目ガイド" in window.guide_text_label.text()
    assert window.zone_visit_counts == {"act1_area2": 2}


def test_visit_override_in_town_preserves_prior_guide_and_keeps_home_on_town(
    app, monkeypatch, tmp_path
):
    from PySide6.QtWidgets import QHBoxLayout, QMainWindow, QVBoxLayout
    from src.ui.main_window import ConfigManager

    window = _make_visit_window(app, version=POE1)
    QMainWindow.__init__(window)
    host = QWidget()
    layout = QVBoxLayout(host)
    window.setCentralWidget(host)
    log_file = tmp_path / "Client.txt"
    log_file.touch()
    window.config["client_log_paths"] = {POE1: str(log_file)}
    window.config["detached_panels"] = {}
    window.detached_panel_windows = {}
    window.panel_registry = {}
    window.guide_lower_widget = QWidget()
    window.global_controls_widget = QWidget()
    holder = QWidget()
    window.timer_button_layout = QHBoxLayout(holder)
    window.timer_button_layout.addWidget(window.global_controls_widget)
    monkeypatch.setattr(ConfigManager, "save_config", lambda _cfg: None)
    for key in ("timer", "guide", "map", "gem"):
        item = QWidget()
        layout.addWidget(item)
        window.panel_registry[key] = {
            "content": item,
            "title": key,
            "layout": layout,
            "index": layout.indexOf(item),
        }
    window._install_dashboard(layout)
    monkeypatch.setattr("src.ui.main_window.get_area_note", lambda *_a: "")

    window.current_zone = "海岸"
    window.zone_visit_counts = {"act1_area2": 2}
    window._update_guide_and_map("海岸", "act1_area2", 2)
    assert window.dashboard.home_title.text() == "海岸"

    # Enter town: current_zone becomes town, Home shows town without combat objective, prior guide stays displayed.
    window.on_zone_entered("ライオンアイの見張り場", actual_entry=True)
    assert window.current_zone == "ライオンアイの見張り場"
    assert window.dashboard.home_title.text() == "ライオンアイの見張り場"
    assert "2回目ガイド" not in window.dashboard.home_detail.text()
    assert "2回目ガイド" in window.guide_text_label.text()

    # Manual visit override while in town refreshes prior combat zone guide
    # WITHOUT leaking prior combat zone or its objective back onto Home.
    window.toggle_visit_override()
    assert window.visit_override == 1
    assert window.visit_btn.text() == "1回目"
    assert "1回目ガイド" in window.guide_text_label.text()
    assert "ガイドデータはありません" not in window.guide_text_label.text()
    assert window.dashboard.home_title.text() == "ライオンアイの見張り場"
    assert "1回目ガイド" not in window.dashboard.home_detail.text()
    assert window._current_zone_id == "act1_area2"
    assert window.zone_visit_counts == {"act1_area2": 2}
    window.close()


def test_visit_override_without_actionable_target_is_noop_and_keeps_button_auto(
    app, monkeypatch
):
    window = _make_visit_window(app, version=POE1)
    update_spy = MagicMock()
    window._update_guide_and_map = update_spy

    # 1. No current zone
    window.current_zone = ""
    window.toggle_visit_override()
    assert window.visit_override is None
    assert window.visit_btn.text() == "自動"
    update_spy.assert_not_called()

    # 2. Town without any prior combat zone
    window.current_zone = "ライオンアイの見張り場"
    window._current_zone_id = None
    window.toggle_visit_override()
    assert window.visit_override is None
    assert window.visit_btn.text() == "自動"
    update_spy.assert_not_called()
    assert window.zone_visit_counts == {}

    # 3. Unknown zone (_get_zone_id -> None)
    window.current_zone = "未知のエリア"
    window.toggle_visit_override()
    assert window.visit_override is None
    assert window.visit_btn.text() == "自動"
    update_spy.assert_not_called()
    assert window.zone_visit_counts == {}


def test_settings_save_and_immediate_guide_save_in_town_preserve_prior_guide_and_home(
    app, monkeypatch, tmp_path
):
    from PySide6.QtWidgets import QHBoxLayout, QMainWindow, QVBoxLayout
    from src.ui.main_window import ConfigManager

    window = _make_visit_window(app, version=POE1)
    QMainWindow.__init__(window)
    host = QWidget()
    layout = QVBoxLayout(host)
    window.setCentralWidget(host)
    log_file = tmp_path / "Client.txt"
    log_file.touch()
    window.config.update({
        "client_log_paths": {POE1: str(log_file)},
        "detached_panels": {},
        "hotkeys": {},
        "custom_commands": [],
        "startup": {"windows_autostart_poetore": False},
        "voicevox": {"enabled": False},
        "timer_size": "large",
        "guide_font_size": 14,
        "window_opacity": 100,
        "text_opacity": 100,
        "window_locked": False,
        "always_on_top": True,
        "auto_open_map": False,
        "auto_position_map": True,
        "stash_tab_scroll_enabled": True,
    })
    window.detached_panel_windows = {}
    window.panel_registry = {}
    window.guide_lower_widget = QWidget()
    window.global_controls_widget = QWidget()
    holder = QWidget()
    window.timer_button_layout = QHBoxLayout(holder)
    window.timer_button_layout.addWidget(window.global_controls_widget)
    window._set_timer_ready = MagicMock()
    window._refresh_gem_shop_search_preview = MagicMock()
    window._refresh_ready_button = MagicMock()
    window.update_level_guide_display = MagicMock()
    window.stash_tab_scroll = MagicMock()
    window.log_watcher = MagicMock()
    monkeypatch.setattr(ConfigManager, "save_config", lambda _cfg: None)
    monkeypatch.setattr("src.app_restart.confirm_mode_switch_restart", lambda *_a, **_kw: False)
    monkeypatch.setattr("src.ui.main_window.get_area_note", lambda *_a: "")
    for key in ("timer", "guide", "map", "gem"):
        item = QWidget()
        layout.addWidget(item)
        window.panel_registry[key] = {
            "content": item,
            "title": key,
            "layout": layout,
            "index": layout.indexOf(item),
        }
    window._install_dashboard(layout)

    # 海岸 -> 街 -> 1回目 override
    window.current_zone = "海岸"
    window.zone_visit_counts = {"act1_area2": 2}
    window._update_guide_and_map("海岸", "act1_area2", 2)
    window.on_zone_entered("ライオンアイの見張り場", actual_entry=True)
    window.toggle_visit_override()
    assert window.visit_override == 1
    assert "1回目ガイド" in window.guide_text_label.text()
    assert window.dashboard.home_title.text() == "ライオンアイの見張り場"

    # 1. Settings save (guide font size change) must keep 海岸 1回目 guide + map AND keep Home on town.
    fake_dialog = MagicMock()
    fake_dialog.zone_data_changed = False
    fake_dialog.guide_data_changed = False
    window.map_thumbnail.load_maps.reset_mock()
    MainWindow._apply_settings_dialog_result(
        window, fake_dialog, True, new_settings={"guide_font_size": 18}
    )
    assert window.guide_font_size == 18
    assert "1回目ガイド" in window.guide_text_label.text()
    assert "font-size: 18px" in window.guide_text_label.styleSheet()
    assert "ガイドデータはありません" not in window.guide_text_label.text()
    assert window.map_thumbnail.load_maps.call_args.args[0] == "海岸"
    assert window.dashboard.home_title.text() == "ライオンアイの見張り場"
    assert "1回目ガイド" not in window.dashboard.home_detail.text()

    # 2. Immediate guide save while in town reloads updated guide for 海岸 and keeps Home on town.
    updated_guide = {
        "act1_area2": {
            "visits": {
                "1": {"objective": "更新済み1回目ガイド"},
                "2": {"objective": "2回目ガイド"},
            }
        }
    }
    monkeypatch.setattr("src.ui.main_window.load_guide_data", lambda _ver: updated_guide)
    window._on_embedded_guide_data_saved(POE1)
    assert "更新済み1回目ガイド" in window.guide_text_label.text()
    assert window.dashboard.home_title.text() == "ライオンアイの見張り場"
    assert "更新済み1回目ガイド" not in window.dashboard.home_detail.text()
    window.close()


def test_settings_redraw_skips_town_without_prior_guide_and_preserves_unknown_fallback(
    app, monkeypatch
):
    window = _make_visit_window(app, version=POE1)
    update_spy = MagicMock()
    window._update_guide_and_map = update_spy
    monkeypatch.setattr("src.ui.main_window.load_guide_data", lambda _ver: {})

    # Town without prior combat zone -> no redraw.
    window.current_zone = "ライオンアイの見張り場"
    window._current_zone_id = None
    window._on_embedded_guide_data_saved(POE1)
    update_spy.assert_not_called()

    # Non-town unknown zone -> preserves existing unknown fallback redraw.
    window.current_zone = "未知のエリア"
    window._on_embedded_guide_data_saved(POE1)
    update_spy.assert_called_once_with("未知のエリア", None, 1)
