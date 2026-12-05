import json
import os
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.ui.main_window import ConfigManager, MainWindow, POE1, POE2
from src.ui.settings_dialog import SettingsDialog, SettingsPanel


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _make_dashboard_window(app, monkeypatch, tmp_path, *, version=POE2, config=None):
    monkeypatch.setenv("POENAVI_USER_DATA_DIR", str(tmp_path))
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    host = QWidget()
    layout = QVBoxLayout(host)
    window.setCentralWidget(host)
    window.poe_version = version
    window.config = {
        "poe_version": version,
        "client_log_paths": {},
        "detached_panels": {},
        "hotkeys": {
            "start_stop": "F7",
            "reset": "F8",
            "lap": "none",
            "undo_lap": "none",
            "click_through": "F6",
            "logout": "none",
            "exit": "F5",
            "monastery": "F12",
            "search_string_test": "F4",
            "poetore_capture": "alt+d",
            "poetore_auto_hide": "ctrl+d",
            "map_check": "alt+f",
            "gem_shop_search": "F2",
            "cheat_sheets_toggle": "shift+space",
        },
        "custom_commands": [],
        "mini_guide_overlay": {"font_size": 15, "topmost_mode": "poe_only", "x": 120},
        "startup": {
            "preferred_mode": "poenavi",
            "show_mode_selector": True,
            "windows_autostart_poetore": False,
        },
        "poetore": {"league": "Standard"},
        "voicevox": {"enabled": False, "speaker_id": 3},
        "timer_size": "large",
        "guide_font_size": 14,
        "window_opacity": 100,
        "text_opacity": 100,
        "window_locked": False,
        "always_on_top": True,
        "auto_open_map": False,
        "auto_position_map": True,
        "stash_tab_scroll_enabled": True,
        **(config or {}),
    }
    window.detached_panel_windows = {}
    window.panel_registry = {}
    window.guide_lower_widget = QWidget()
    window.global_controls_widget = QWidget()
    global_layout = QHBoxLayout(window.global_controls_widget)
    window.settings_btn = QPushButton("")
    window.settings_btn.clicked.connect(window.open_settings)
    global_layout.addWidget(window.settings_btn)
    holder = QWidget()
    window.timer_button_layout = QHBoxLayout(holder)
    window.timer_button_layout.addWidget(window.global_controls_widget)

    window.timer_size = "large"
    window.TIMER_SIZES = {"small": {}, "medium": {}, "large": {}}
    window.current_zone = None
    window.town_zones_by_version = {POE1: [], POE2: []}
    window.zone_visit_counts = {}
    window.gem_tracker_expanded = False
    window.window_locked = False
    window.guide_font_size = window.config["guide_font_size"]
    window.zone_label = QLabel()
    window.advice_label = QLabel()
    window.guide_text_label = QLabel()
    window.map_thumbnail = MagicMock()
    window.map_thumbnail.current_paths = ()
    window.gem_tracker_frame = QWidget()
    window.part2_btn = QPushButton()
    window.stash_tab_scroll = MagicMock()
    window.log_watcher = MagicMock()
    window.log_watcher.is_active = False
    window.mini_navi_overlay = MagicMock()
    window.act4_checklist_window = MagicMock()
    window._set_timer_ready = MagicMock()
    window._apply_mini_navi_related_settings = MagicMock()
    window._refresh_gem_shop_search_preview = MagicMock()
    window._apply_window_flags = MagicMock()
    window.register_hotkeys = MagicMock()
    window._update_click_through_label = MagicMock()
    window._update_cheat_sheets_hotkey_tooltip = MagicMock()
    window._update_area_note = MagicMock()
    window._update_poelab_link_visibility = MagicMock()
    window._show_route_selection_dialog = MagicMock()
    window._sync_voicevox_service = MagicMock()
    window._enforce_feature_support = MagicMock()
    window._refresh_mini_navi_toggle = MagicMock()
    window._apply_timer_size = MagicMock()
    window._apply_bg_opacity = MagicMock()
    window._apply_text_opacity = MagicMock()
    window._apply_detached_panel_window_settings = MagicMock()
    window._refresh_ready_button = MagicMock()
    window.update_level_guide_display = MagicMock()
    window._get_zone_id = MagicMock(return_value="poe2_act1_area1")
    window._update_guide_and_map = MagicMock()
    window._reset_guide_progress_from_settings = MagicMock()
    window._check_for_updates_from_settings = MagicMock()

    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    monkeypatch.setattr("src.app_restart.confirm_mode_switch_restart", lambda *_a, **_kw: False)
    monkeypatch.setattr(
        "src.windows_autostart.sync_windows_poetore_autostart_with_error",
        lambda *_a, **_kw: None,
    )
    monkeypatch.setattr(
        SettingsDialog,
        "exec",
        lambda _self: (_ for _ in ()).throw(
            AssertionError("SettingsDialog.exec() must not be called for embedded settings")
        ),
    )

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
    window._main_window_initialized = True
    window._initial_positioned = True
    window.resize(635, 867)
    window.show()
    app.processEvents()
    return window


def test_settings_page_is_constructed_lazily_only_on_first_visit(app, monkeypatch, tmp_path):
    created = []
    real_cls = SettingsPanel

    def spy_settings(*args, **kwargs):
        instance = real_cls(*args, **kwargs)
        created.append(instance)
        return instance

    monkeypatch.setattr("src.ui.main_window.SettingsPanel", spy_settings)
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    try:
        assert created == []
        assert window._embedded_settings_dialog is None

        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()

        assert len(created) == 1
        assert window._embedded_settings_dialog is created[0]
        assert window.dashboard.current_page == "settings"
        assert window.dashboard.buttons["settings"].isChecked()

        # Re-visiting without finishing must reuse the existing instance.
        QTest.mouseClick(window.dashboard.buttons["guide"], Qt.LeftButton)
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        assert len(created) == 1
    finally:
        window.close()


def test_all_settings_entry_points_embed_in_right_pane_without_exec_or_resize(app, monkeypatch, tmp_path):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    exec_called = []
    monkeypatch.setattr(SettingsDialog, "exec", lambda _self: exec_called.append(True))
    try:
        initial_size = window.size()

        # 1. Home CTA
        QTest.mouseClick(window.dashboard.settings_cta, Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog
        assert dialog is not None
        assert window.dashboard.current_page == "settings"
        assert window.dashboard.buttons["settings"].isChecked()
        assert not dialog.isWindow()
        assert dialog.isVisible()
        assert dialog.parentWidget() is window.dashboard.hosts["settings"]
        assert window.size() == initial_size
        assert exec_called == []

        # 2. Bottom tools gear button from another page
        QTest.mouseClick(window.dashboard.buttons["guide"], Qt.LeftButton)
        app.processEvents()
        QTest.mouseClick(window.settings_btn, Qt.LeftButton)
        app.processEvents()
        assert window.dashboard.current_page == "settings"
        assert window._embedded_settings_dialog is dialog
        assert window.size() == initial_size

        # 3. Direct open_settings() (used by right-click context menu)
        QTest.mouseClick(window.dashboard.buttons["map"], Qt.LeftButton)
        app.processEvents()
        window.open_settings()
        app.processEvents()
        assert window.dashboard.current_page == "settings"
        assert window._embedded_settings_dialog is dialog
        assert exec_called == []
    finally:
        window.close()


def test_open_settings_from_compact_mode_restores_dashboard_and_shows_settings(app, monkeypatch, tmp_path):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    try:
        for key in ("timer", "guide", "map"):
            window.minimize_panel(key)
        app.processEvents()
        assert window.dashboard.isHidden()

        QTest.mouseClick(window.settings_btn, Qt.LeftButton)
        app.processEvents()

        assert window.dashboard.isVisible()
        assert window.dashboard.current_page == "settings"
        assert window._embedded_settings_dialog is not None
        assert window._embedded_settings_dialog.isVisible()
    finally:
        window.close()


def test_draft_edits_persist_across_page_switches_until_save_or_cancel(app, monkeypatch, tmp_path):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog
        dialog.guide_font_spin.setValue(19)
        dialog.auto_open_map_check.setChecked(True)

        QTest.mouseClick(window.dashboard.buttons["guide"], Qt.LeftButton)
        QTest.mouseClick(window.dashboard.buttons["map"], Qt.LeftButton)
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()

        assert window._embedded_settings_dialog is dialog
        assert dialog.guide_font_spin.value() == 19
        assert dialog.auto_open_map_check.isChecked() is True
    finally:
        window.close()


def test_save_applies_once_writes_config_avoids_stale_overwrite_and_rebuilds_next_visit(
    app, monkeypatch, tmp_path
):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    apply_calls = []
    real_apply = MainWindow._apply_settings_dialog_result

    def spy_apply(self, dialog, accepted, **kwargs):
        apply_calls.append(accepted)
        return real_apply(self, dialog, accepted, **kwargs)

    monkeypatch.setattr(MainWindow, "_apply_settings_dialog_result", spy_apply)
    try:
        QTest.mouseClick(window.dashboard.buttons["guide"], Qt.LeftButton)
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()

        dialog = window._embedded_settings_dialog
        log_file = tmp_path / "Client.txt"
        log_file.write_text("", encoding="utf-8")
        dialog.log_path_edits[POE2].setText(str(log_file))
        dialog.guide_font_spin.setValue(18)

        # Simulate background config updates while settings draft is open.
        window.config = {
            **window.config,
            "mini_guide_overlay": {
                **window.config["mini_guide_overlay"],
                "x": 450,
            },
            "poetore": {"league": "KeepThisLeague"},
            "startup": {
                **window.config["startup"],
                "windows_autostart_poetore": True,
            },
        }

        QTest.mouseClick(dialog.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert apply_calls == [True]
        assert window._embedded_settings_dialog is None
        assert window.dashboard.current_page == "guide"
        assert window.guide_font_size == 18
        assert window.config["client_log_paths"][POE2] == str(log_file)
        assert window.config["mini_guide_overlay"]["x"] == 450
        assert window.config["poetore"]["league"] == "KeepThisLeague"
        assert window.config["startup"]["windows_autostart_poetore"] is True

        saved_disk = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
        assert saved_disk["guide_font_size"] == 18
        assert saved_disk["poetore"]["league"] == "KeepThisLeague"
        assert saved_disk["mini_guide_overlay"]["x"] == 450

        # Next visit creates a fresh SettingsDialog reflecting saved config.
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        next_dialog = window._embedded_settings_dialog
        assert next_dialog is not None
        assert next_dialog is not dialog
        assert next_dialog.guide_font_spin.value() == 18
    finally:
        window.close()


def test_cancel_discards_draft_does_not_save_and_reloads_immediate_guide_edits(
    app, monkeypatch, tmp_path
):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    window.current_zone = "クリアフェル"
    save_calls = []
    monkeypatch.setattr(ConfigManager, "save_config", lambda cfg: save_calls.append(cfg))
    reloaded = []
    monkeypatch.setattr(
        "src.ui.main_window.load_guide_data",
        lambda version: reloaded.append(version) or {},
    )
    try:
        QTest.mouseClick(window.dashboard.buttons["map"], Qt.LeftButton)
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()

        dialog = window._embedded_settings_dialog
        dialog.guide_font_spin.setValue(20)
        dialog.guide_data_changed = True

        QTest.mouseClick(dialog.cancel_btn, Qt.LeftButton)
        app.processEvents()

        assert save_calls == []
        assert window.guide_font_size == 14
        assert window._embedded_settings_dialog is None
        assert window.dashboard.current_page == "map"
        assert reloaded == [POE2]
        window._update_guide_and_map.assert_called_once()

        # Re-opening shows original persisted value, not cancelled draft.
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        assert window._embedded_settings_dialog.guide_font_spin.value() == 14
    finally:
        window.close()


def test_validation_failure_keeps_embedded_settings_open_until_fixed(app, monkeypatch, tmp_path):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog
        dialog.start_stop_btn.key_text = "F8"  # Duplicates reset_btn ("F8")

        QTest.mouseClick(dialog.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert len(warnings) == 1
        assert window._embedded_settings_dialog is dialog
        assert window.dashboard.current_page == "settings"
        assert dialog.isVisible()

        dialog.start_stop_btn.key_text = "F7"
        QTest.mouseClick(dialog.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert window._embedded_settings_dialog is None
        assert window.dashboard.current_page == "home"
    finally:
        window.close()


def test_version_switch_restart_confirmation_runs_once_and_callbacks_work(
    app, monkeypatch, tmp_path
):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    restart_calls = []
    monkeypatch.setattr(
        "src.app_restart.confirm_mode_switch_restart",
        lambda parent, cfg, current_poe_version=None: (
            restart_calls.append((parent, cfg["poe_version"], current_poe_version)) or True
        ),
    )
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog

        # Update check button & guide progress reset callback stay wired.
        dialog.settings_tabs.setCurrentIndex(dialog.settings_tabs.count() - 1)
        app.processEvents()
        update_btn = dialog.findChild(QPushButton, "appInfoUpdateButton")
        update_btn.click()
        window._check_for_updates_from_settings.assert_called_once_with(window)

        dialog.settings_tabs.setCurrentIndex(dialog.settings_tabs.count() - 2)
        app.processEvents()
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
            patch.object(QMessageBox, "information"),
        ):
            dialog.guide_progress_reset_btn.click()
        window._reset_guide_progress_from_settings.assert_called_once_with(POE2)

        # Child modal dialog (area note editor) works from embedded SettingsDialog.
        saved_notes = []
        monkeypatch.setattr("src.ui.settings_dialog.get_area_note", lambda *_a: "既存")
        monkeypatch.setattr(
            "src.ui.settings_dialog.set_area_note",
            lambda version, zid, text: saved_notes.append((version, zid, text)),
        )
        fake_note = MagicMock()
        fake_note.exec.return_value = True
        fake_note.content.return_value = "更新"
        monkeypatch.setattr("src.ui.settings_dialog.AreaNoteDialog", MagicMock(return_value=fake_note))
        dialog._open_area_note_editor("poe2_act1_area1", "クリアフェル")
        assert saved_notes == [(POE2, "poe2_act1_area1", "更新")]

        # Switching version + Save triggers restart confirmation cleanly once.
        dialog.poe_version_radios[POE1].setChecked(True)
        QTest.mouseClick(dialog.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert restart_calls == [(window, POE1, POE2)]
        assert window._embedded_settings_dialog is None
    finally:
        window.close()


@pytest.mark.parametrize("version", [POE1, POE2])
@pytest.mark.parametrize("height", [867, 635, 600])
def test_embedded_settings_tabs_scroll_and_controls_are_reachable_at_635_width(
    app, monkeypatch, tmp_path, version, height
):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=version)
    try:
        window.resize(635, height)
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()

        dialog = window._embedded_settings_dialog
        assert dialog is not None
        assert window.width() == 635
        assert window.dashboard.rail.width() == 66

        # All tabs are selectable without forcing window width growth.
        for index in range(dialog.settings_tabs.count()):
            dialog.settings_tabs.setCurrentIndex(index)
            app.processEvents()
            assert window.width() == 635

        # General tab has scrollable content and footer buttons stay inside viewport.
        dialog.settings_tabs.setCurrentIndex(0)
        app.processEvents()
        general_scroll = dialog.settings_tabs.widget(0)
        assert isinstance(general_scroll, QScrollArea)
        assert general_scroll.verticalScrollBar().maximum() > 0

        right_rect = window.dashboard.scroll_areas["settings"].viewport().rect()
        for button in (dialog.cancel_btn, dialog.ok_btn):
            pos = button.mapTo(window.dashboard.scroll_areas["settings"].viewport(), button.rect().center())
            assert right_rect.contains(pos)
    finally:
        window.close()


def test_embedded_a_theme_only_styles_its_own_panel(app, monkeypatch):
    monkeypatch.delenv("POENAVI_DASHBOARD_CLASSIC", raising=False)
    panel = SettingsPanel(current_config={})
    try:
        assert panel.objectName() == "dashboardSettingsPanel"
        assert "background: #b0ff7b" in panel.styleSheet()
        assert "background: #252825" in panel.styleSheet()
        assert 'QPushButton[buttonRole]:focus' in panel.styleSheet()
    finally:
        panel.deleteLater()
    monkeypatch.setenv("POENAVI_DASHBOARD_CLASSIC", "1")
    classic = SettingsPanel(current_config={})
    assert classic.objectName() != "dashboardSettingsPanel"
    classic.deleteLater()


def test_standalone_settings_dialog_remains_top_level_qdialog(app):
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    try:
        assert isinstance(dialog, QDialog)
        assert dialog.isWindow()
    finally:
        dialog.close()


def test_unrelated_save_preserves_concurrent_timer_expansion_and_disk_map_geometry(
    app, monkeypatch, tmp_path
):
    window = _make_dashboard_window(
        app,
        monkeypatch,
        tmp_path,
        version=POE2,
        config={"timer_size": "off", "timer_size_before_off": "medium", "timer_expanded": False},
    )
    window.timer_size = "medium"
    window.timer_expanded = False
    window._set_timer_expanded = lambda expanded: setattr(window, "timer_expanded", expanded)
    window._refresh_main_window_minimum_height = MagicMock()
    window._adjust_panel_or_main = MagicMock()
    ConfigManager.save_config(window.config)
    try:
        # Open settings while timer_size is "off".
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog
        assert dialog.timer_size_combo.currentData() == "off"

        # Leave settings, manually expand timer (restoring timer_size to "medium"),
        # and simulate MapViewer saving geometry directly to config.json.
        QTest.mouseClick(window.dashboard.buttons["timer"], Qt.LeftButton)
        app.processEvents()
        window.toggle_timer()
        assert window.config["timer_size"] == "medium"

        disk_cfg = ConfigManager.load_config()
        disk_cfg["map_viewer_width"] = 920
        disk_cfg["map_viewer_height"] = 740
        ConfigManager.save_config(disk_cfg)

        # Return to settings, change only an unrelated setting, and Save.
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog.guide_font_spin.setValue(18)
        QTest.mouseClick(dialog.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert window.guide_font_size == 18
        assert window.config["timer_size"] == "medium"
        assert window.config["map_viewer_width"] == 920
        assert window.config["map_viewer_height"] == 740

        saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
        assert saved["guide_font_size"] == 18
        assert saved["timer_size"] == "medium"
        assert saved["map_viewer_width"] == 920
        assert saved["map_viewer_height"] == 740
    finally:
        window.close()


def test_immediate_area_note_and_guide_edits_refresh_guide_before_closing_settings(
    app, monkeypatch, tmp_path
):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    window.current_zone = "クリアフェル"
    window._current_zone_id = "poe2_act1_area1"
    window._current_zone_name = "クリアフェル"
    window._current_area_note = "A"
    window.area_note_edit_button = QPushButton()
    window.area_note_label = QLabel("A")
    window.area_note_frame = QWidget()
    window._update_area_note = MainWindow._update_area_note.__get__(window, MainWindow)

    notes_store = {(POE2, "poe2_act1_area1"): "A"}
    monkeypatch.setattr(
        "src.ui.settings_dialog.get_area_note",
        lambda version, zid: notes_store.get((version, zid), ""),
    )
    monkeypatch.setattr(
        "src.ui.settings_dialog.set_area_note",
        lambda version, zid, content: notes_store.__setitem__((version, zid), content),
    )
    monkeypatch.setattr(
        "src.ui.main_window.get_area_note",
        lambda version, zid: notes_store.get((version, zid), ""),
    )
    monkeypatch.setattr(
        "src.ui.main_window.set_area_note",
        lambda version, zid, content: notes_store.__setitem__((version, zid), content),
    )
    reloaded_guides = []
    monkeypatch.setattr(
        "src.ui.main_window.load_guide_data",
        lambda version: reloaded_guides.append(version) or {"poe2_act1_area1": {"objective": "更新"}},
    )
    monkeypatch.setattr("src.ui.settings_dialog.save_guide_data", lambda *_a: None)
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog

        # 1. Edit area note inside Settings ("A" -> "B") without closing Settings.
        fake_note_editor = MagicMock()
        fake_note_editor.exec.return_value = True
        fake_note_editor.content.return_value = "B"
        monkeypatch.setattr(
            "src.ui.settings_dialog.AreaNoteDialog",
            MagicMock(return_value=fake_note_editor),
        )
        dialog._open_area_note_editor("poe2_act1_area1", "クリアフェル")

        # MainWindow area note cache & label must already reflect "B".
        assert window._current_area_note == "B"
        assert window.area_note_label.text() == "B"

        # Opening area note editor from Guide must see "B" (even if cache was stale).
        window._current_area_note = "STALE_A"
        captured_initial = []

        def fake_guide_note_dialog(parent, title, initial):
            captured_initial.append(initial)
            dlg = MagicMock()
            dlg.exec.return_value = QDialog.Rejected
            return dlg

        monkeypatch.setattr("src.ui.main_window.AreaNoteDialog", fake_guide_note_dialog)
        window.open_area_note_editor()
        assert captured_initial == ["B"]

        # 2. Immediate guide save inside Settings refreshes MainWindow guide immediately
        #    and preserves visit_num keyed by zone_id (2nd visit does not reset to 1).
        window.zone_visit_counts = {"poe2_act1_area1": 2}
        dialog._save_edited_guide_data()
        assert reloaded_guides == [POE2]
        window._update_guide_and_map.assert_called_once_with(
            "クリアフェル", "poe2_act1_area1", 2
        )
    finally:
        window.close()


def test_clearing_poe1_regex_term_override_removes_key_on_embedded_save(
    app, monkeypatch, tmp_path
):
    window = _make_dashboard_window(
        app,
        monkeypatch,
        tmp_path,
        version=POE1,
        config={"gem_shop_search_term_overrides": {}},
    )
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog
        # Pick the first real gem key & its valid automatic term as initial persisted override.
        gem_key, auto_term = next(
            iter(dialog.gem_shop_search_term_review._automatic_terms.items())
        )
        QTest.mouseClick(dialog.cancel_btn, Qt.LeftButton)
        app.processEvents()

        window.config["gem_shop_search_term_overrides"] = {gem_key: auto_term}
        ConfigManager.save_config(window.config)

        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog
        assert dialog.gem_shop_search_term_review._term_edits[gem_key].text() == auto_term

        # Clear override back to automatic (empty) and Save.
        dialog.gem_shop_search_term_review._term_edits[gem_key].clear()
        QTest.mouseClick(dialog.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert gem_key not in window.config["gem_shop_search_term_overrides"]
        saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
        assert gem_key not in saved["gem_shop_search_term_overrides"]
    finally:
        window.close()


def test_update_check_uses_main_window_parent_and_rejects_reentrant_calls(
    app, monkeypatch, tmp_path
):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    window._check_for_updates_from_settings = (
        MainWindow._check_for_updates_from_settings.__get__(window, MainWindow)
    )
    ConfigManager.save_config(window.config)

    calls = []

    def fake_manual_update_check(cfg, parent):
        calls.append(parent)
        # Re-entrant call while check is already active must be ignored.
        window._check_for_updates_from_settings(parent)
        return True

    monkeypatch.setattr(
        "src.update.startup_gate.run_manual_update_check",
        fake_manual_update_check,
    )
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog
        dialog.settings_tabs.setCurrentIndex(dialog.settings_tabs.count() - 1)
        app.processEvents()
        update_btn = dialog.findChild(QPushButton, "appInfoUpdateButton")
        update_btn.click()

        assert calls == [window]
        assert getattr(window, "_manual_update_check_running", False) is False
    finally:
        window.close()


@pytest.mark.parametrize("version", [POE1, POE2])
def test_embedded_general_tab_has_no_horizontal_overflow_at_635_width_with_app_font(
    app, monkeypatch, tmp_path, version
):
    from pathlib import Path
    from PySide6.QtGui import QFont, QFontDatabase

    font_path = Path("assets/fonts/NotoSansJP[wght].ttf")
    if font_path.is_file():
        fid = QFontDatabase.addApplicationFont(str(font_path))
        families = QFontDatabase.applicationFontFamilies(fid)
        if families:
            app.setFont(QFont(families[0], 10))
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=version)
    try:
        window.resize(635, 867)
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        dialog = window._embedded_settings_dialog
        general_scroll = dialog.settings_tabs.widget(0)
        assert general_scroll.horizontalScrollBar().maximum() == 0
    finally:
        window.close()


@pytest.mark.parametrize("version", [POE1, POE2])
def test_embedded_settings_uses_pure_qwidget_root_with_zero_toplevel_shows(
    app, monkeypatch, tmp_path, version
):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=version)
    window.resize(635, 600)
    app.processEvents()

    toplevel_shows = []
    winid_changes = []

    class _Spy(QObject):
        def eventFilter(self, obj, ev):
            if isinstance(obj, QWidget):
                if ev.type() == QEvent.Type.Show and obj.isWindow():
                    toplevel_shows.append((type(obj).__name__, obj.objectName()))
                elif ev.type() == QEvent.Type.WinIdChange:
                    winid_changes.append((type(obj).__name__, obj.objectName()))
            return False

    spy = _Spy()
    app.installEventFilter(spy)
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()

        panel = window._embedded_settings_dialog
        assert isinstance(panel, SettingsPanel)
        assert isinstance(panel, QWidget)
        assert not isinstance(panel, QDialog)
        assert not panel.isWindow()
        assert toplevel_shows == []
        assert winid_changes == []
    finally:
        app.removeEventFilter(spy)
        window.close()


@pytest.mark.parametrize("version", [POE1, POE2])
def test_embedded_settings_builds_unvisited_tabs_lazily_and_saves_untouched_tabs(
    app, monkeypatch, tmp_path, version
):
    from src.ui import custom_command_settings as ccs_mod
    from src.ui import settings_dialog as sd_mod

    calls = {"zone": 0, "gem": 0, "about": 0, "custom": 0}
    orig_rebuild = SettingsPanel._rebuild_zone_tab
    orig_gem = sd_mod.GemShopSearchTermOverridesDialog
    orig_about = sd_mod.AppInfoWidget
    orig_custom = ccs_mod.CustomCommandSettingsWidget

    def spy_rebuild(self):
        calls["zone"] += 1
        return orig_rebuild(self)

    def spy_gem(*a, **kw):
        calls["gem"] += 1
        return orig_gem(*a, **kw)

    def spy_about(*a, **kw):
        calls["about"] += 1
        return orig_about(*a, **kw)

    def spy_custom(*a, **kw):
        calls["custom"] += 1
        return orig_custom(*a, **kw)

    monkeypatch.setattr(SettingsPanel, "_rebuild_zone_tab", spy_rebuild)
    monkeypatch.setattr(sd_mod, "GemShopSearchTermOverridesDialog", spy_gem)
    monkeypatch.setattr(sd_mod, "AppInfoWidget", spy_about)
    monkeypatch.setattr(ccs_mod, "CustomCommandSettingsWidget", spy_custom)

    existing_commands = [
        {"enabled": True, "name": "Hideout", "hotkey": "F11", "command": "/hideout"}
    ]
    window = _make_dashboard_window(
        app,
        monkeypatch,
        tmp_path,
        version=version,
        config={"custom_commands": existing_commands},
    )
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()

        # First open lands on 基本設定 and must NOT build heavy unvisited tabs.
        assert calls == {"zone": 0, "gem": 0, "about": 0, "custom": 0}

        panel = window._embedded_settings_dialog
        # Visit エリア情報 -> builds zone tab once.
        panel.settings_tabs.setCurrentIndex(2)
        app.processEvents()
        assert calls["zone"] == 1
        assert calls["gem"] == 0
        assert calls["about"] == 0

        # Re-visit 基本設定 then エリア情報 -> does NOT rebuild zone tab.
        panel.settings_tabs.setCurrentIndex(0)
        panel.settings_tabs.setCurrentIndex(2)
        app.processEvents()
        assert calls["zone"] == 1

        # Visit アプリ情報 -> builds AppInfoWidget once.
        panel.settings_tabs.setCurrentIndex(panel.settings_tabs.count() - 1)
        app.processEvents()
        assert calls["about"] == 1

        # In PoE1, visiting Regex短縮設定 builds GemShopSearchTermOverridesDialog once.
        if version == POE1:
            panel.settings_tabs.setCurrentIndex(3)
            app.processEvents()
            assert calls["gem"] == 1
        else:
            assert calls["gem"] == 0

        # Saving preserves untouched custom_commands without building if unvisited.
        panel.guide_font_spin.setValue(16)
        QTest.mouseClick(panel.ok_btn, Qt.LeftButton)
        app.processEvents()
        assert calls["custom"] == 0
        assert window.config["custom_commands"] == existing_commands
        assert window.guide_font_size == 16

        # Re-open and visit 任意コマンド設定 -> builds CustomCommandSettingsWidget once.
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        panel2 = window._embedded_settings_dialog
        panel2.settings_tabs.setCurrentIndex(1)
        app.processEvents()
        assert calls["custom"] == 1
        panel2.settings_tabs.setCurrentIndex(0)
        panel2.settings_tabs.setCurrentIndex(1)
        app.processEvents()
        assert calls["custom"] == 1
    finally:
        window.close()


def test_version_switch_and_hidden_clear_zones_are_preserved_across_zone_tab_visits(
    app, monkeypatch, tmp_path
):
    from copy import deepcopy
    from src.utils.zone_master_data import load_zone_master_data as real_load

    base_master = real_load()
    # Inject a hidden zone and PoE2 "クリア" act into the fixture to prove neither is dropped.
    poe1_first_act = next(iter(base_master["zone_data_by_version"][POE1]))
    poe2_first_act = next(iter(base_master["zone_data_by_version"][POE2]))
    fixture_master = deepcopy(base_master)
    fixture_master["zone_data_by_version"][POE1][poe1_first_act].append(
        {"id": "act1_hidden_probe", "zone": "隠しエリアPoE1", "level": 1, "hidden": True}
    )
    fixture_master["zone_data_by_version"][POE2][poe2_first_act].append(
        {"id": "poe2_hidden_probe", "zone": "隠しエリアPoE2", "level": 1, "hidden": True}
    )
    fixture_master["zone_data_by_version"][POE2]["クリア"] = [
        {"id": "poe2_clear_probe", "zone": "クリア確認", "level": 65}
    ]

    monkeypatch.setattr(
        "src.ui.settings_dialog.load_zone_master_data",
        lambda: deepcopy(fixture_master),
    )
    saved_masters = []
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_zone_master_data",
        lambda z_by_v, t_by_v: saved_masters.append((deepcopy(z_by_v), deepcopy(t_by_v))),
    )
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE1)
    try:
        # 1. PoE1 -> open エリア情報 -> back to 基本設定 -> switch to PoE2 -> Save without revisiting エリア情報.
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        panel = window._embedded_settings_dialog
        panel.settings_tabs.setCurrentIndex(2)  # エリア情報 (PoE1)
        app.processEvents()

        panel.settings_tabs.setCurrentIndex(0)  # 基本設定
        app.processEvents()
        panel.poe_version_radios[POE2].setChecked(True)
        app.processEvents()
        QTest.mouseClick(panel.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert saved_masters == []
        assert panel.zone_data_changed is False
        assert panel.zone_data_by_version[POE1] == fixture_master["zone_data_by_version"][POE1]
        assert panel.zone_data_by_version[POE2] == fixture_master["zone_data_by_version"][POE2]

        # 2. PoE1 -> open エリア情報 -> 基本設定 -> PoE2 -> back to PoE1 (round-trip while dirty) -> Save.
        window.poe_version = POE1
        window.config["poe_version"] = POE1
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        panel2 = window._embedded_settings_dialog
        panel2.settings_tabs.setCurrentIndex(2)
        app.processEvents()

        panel2.settings_tabs.setCurrentIndex(0)
        panel2.poe_version_radios[POE2].setChecked(True)
        panel2.poe_version_radios[POE1].setChecked(True)
        app.processEvents()
        QTest.mouseClick(panel2.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert saved_masters == []
        assert panel2.zone_data_changed is False
        assert panel2.zone_data_by_version[POE1] == fixture_master["zone_data_by_version"][POE1]
        assert panel2.zone_data_by_version[POE2] == fixture_master["zone_data_by_version"][POE2]

        # 3. Direct PoE2 visit to エリア情報 + Save preserves hidden zone and "クリア" act.
        window.poe_version = POE2
        window.config["poe_version"] = POE2
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        panel3 = window._embedded_settings_dialog
        panel3.settings_tabs.setCurrentIndex(2)
        app.processEvents()
        QTest.mouseClick(panel3.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert saved_masters == []
        assert panel3.zone_data_changed is False
        assert panel3.zone_data_by_version[POE2] == fixture_master["zone_data_by_version"][POE2]
    finally:
        window.close()


def test_lazy_zone_master_load_preserves_saved_custom_town_zones(
    app, monkeypatch, tmp_path
):
    from copy import deepcopy
    from src.utils.zone_master_data import load_zone_master_data as real_load

    base_master = real_load()
    custom_master = deepcopy(base_master)
    custom_master["town_zones_by_version"][POE2] = (
        list(custom_master["town_zones_by_version"][POE2]) + ["カスタム保存街"]
    )
    monkeypatch.setattr(
        "src.ui.settings_dialog.load_zone_master_data",
        lambda: deepcopy(custom_master),
    )
    saved_masters = []
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_zone_master_data",
        lambda z_by_v, t_by_v: saved_masters.append((z_by_v, t_by_v)),
    )
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        panel = window._embedded_settings_dialog

        # Visiting エリア情報 lazily loads zone master data; hidden town_zones_edit must sync custom towns.
        panel.settings_tabs.setCurrentIndex(2)
        app.processEvents()
        assert "カスタム保存街" in panel.town_zones_edit.toPlainText()

        panel.settings_tabs.setCurrentIndex(0)
        panel.guide_font_spin.setValue(17)
        QTest.mouseClick(panel.ok_btn, Qt.LeftButton)
        app.processEvents()

        assert saved_masters == []
        assert panel.zone_data_changed is False
        assert "カスタム保存街" in panel.town_zones_by_version[POE2]
    finally:
        window.close()


def test_cancelling_settings_does_not_mutate_shared_zone_master_cache(
    app, monkeypatch, tmp_path
):
    from copy import deepcopy
    from src.utils.zone_master_data import load_zone_master_data as real_load

    shared_cache = deepcopy(real_load())
    expected_towns_poe2 = list(shared_cache["town_zones_by_version"][POE2])
    expected_zones_poe2 = deepcopy(shared_cache["zone_data_by_version"][POE2])
    monkeypatch.setattr(
        "src.ui.settings_dialog.load_zone_master_data",
        lambda: shared_cache,
    )
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    try:
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        panel = window._embedded_settings_dialog
        panel.settings_tabs.setCurrentIndex(2)
        app.processEvents()
        panel.town_zones_edit.append("キャンセルされる一時街")
        panel.poe_version_radios[POE1].setChecked(True)
        app.processEvents()
        QTest.mouseClick(panel.cancel_btn, Qt.LeftButton)
        app.processEvents()

        assert shared_cache["town_zones_by_version"][POE2] == expected_towns_poe2
        assert shared_cache["zone_data_by_version"][POE2] == expected_zones_poe2
    finally:
        window.close()


@pytest.mark.parametrize("version,other", [(POE1, POE2), (POE2, POE1)])
@pytest.mark.parametrize("mode", ["unconfigured", "missing"])
def test_home_cta_selects_general_tab_focuses_matching_log_without_modal_and_keeps_rail_ordinary(
    app, monkeypatch, tmp_path, version, other, mode
):
    from PySide6.QtWidgets import QFileDialog

    file_dialog_calls = []
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *a, **kw: file_dialog_calls.append((a, kw)) or ("", ""),
    )
    cfg = {"client_log_paths": {}}
    if mode == "missing":
        cfg["client_log_paths"][version] = str(tmp_path / "does_not_exist_Client.txt")

    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=version, config=cfg)
    window.resize(635, 600)
    window.activateWindow()
    app.processEvents()
    try:
        # Home CTA copy clearly states PoE1/PoE2.
        expected_label = "PoE1" if version == POE1 else "PoE2"
        assert expected_label in window.dashboard.home_title.text()
        assert expected_label in window.dashboard.settings_cta.text()
        assert window.dashboard.settings_cta.isVisible()

        # First open settings normally, switch draft to another tab and modify a field.
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        panel = window._embedded_settings_dialog
        panel.guide_font_spin.setValue(18)
        general_scroll = panel.settings_tabs.widget(0)
        general_scroll.verticalScrollBar().setValue(
            general_scroll.verticalScrollBar().maximum()
        )
        panel.settings_tabs.setCurrentIndex(2)  # エリア情報
        app.processEvents()
        assert panel.settings_tabs.currentIndex() == 2

        # Go back to Home and click the setup CTA.
        QTest.mouseClick(window.dashboard.buttons["home"], Qt.LeftButton)
        app.processEvents()
        QTest.mouseClick(window.dashboard.settings_cta, Qt.LeftButton)
        app.processEvents()

        # Must reuse draft, select General tab (0), scroll matching log row into view,
        # focus matching Browse/field, NOT auto-open QFileDialog, and keep other version accessible.
        assert window._embedded_settings_dialog is panel
        assert window.dashboard.current_page == "settings"
        assert panel.settings_tabs.currentIndex() == 0
        assert panel.guide_font_spin.value() == 18
        assert file_dialog_calls == []

        target_btn = panel.log_browse_buttons[version]
        target_edit = panel.log_path_edits[version]
        assert target_btn.hasFocus() or target_edit.hasFocus()
        vp = general_scroll.viewport()
        target_widget = target_btn if target_btn.hasFocus() else target_edit
        pos = target_widget.mapTo(vp, target_widget.rect().center())
        assert vp.rect().contains(pos)
        assert panel.log_path_edits[other].isVisible()
        assert panel.log_browse_buttons[other].isVisible()

        # Ordinary rail / open_settings behavior remains unchanged (keeps current draft tab).
        panel.settings_tabs.setCurrentIndex(2)
        app.processEvents()
        QTest.mouseClick(window.dashboard.buttons["guide"], Qt.LeftButton)
        app.processEvents()
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        assert panel.settings_tabs.currentIndex() == 2

        QTest.mouseClick(window.dashboard.buttons["guide"], Qt.LeftButton)
        app.processEvents()
        window.open_settings()
        app.processEvents()
        assert panel.settings_tabs.currentIndex() == 2
    finally:
        window.close()


def test_escape_cancels_settings_panel_but_hotkey_capture_takes_priority(
    app, monkeypatch, tmp_path
):
    window = _make_dashboard_window(app, monkeypatch, tmp_path, version=POE2)
    try:
        QTest.mouseClick(window.dashboard.buttons["guide"], Qt.LeftButton)
        QTest.mouseClick(window.dashboard.buttons["settings"], Qt.LeftButton)
        app.processEvents()
        panel = window._embedded_settings_dialog
        panel.guide_font_spin.setValue(19)

        # 1. When HotkeyButton is capturing, Escape only cancels capture and keeps Settings open.
        panel.start_stop_btn.setChecked(True)
        assert panel.start_stop_btn.isChecked()
        QTest.keyClick(panel.start_stop_btn, Qt.Key_Escape)
        app.processEvents()
        assert not panel.start_stop_btn.isChecked()
        assert window._embedded_settings_dialog is panel
        assert window.dashboard.current_page == "settings"

        # 2. Same for TriggerKeyButton inside AutoHideHotkeyWidget.
        trigger_btn = panel.poetore_auto_hide_btn.key_button
        trigger_btn.setChecked(True)
        assert trigger_btn.isChecked()
        QTest.keyClick(trigger_btn, Qt.Key_Escape)
        app.processEvents()
        assert not trigger_btn.isChecked()
        assert window._embedded_settings_dialog is panel
        assert window.dashboard.current_page == "settings"

        # 3. Normal Escape inside SettingsPanel cancels settings and discards draft.
        QTest.keyClick(panel.guide_font_spin, Qt.Key_Escape)
        app.processEvents()
        assert window._embedded_settings_dialog is None
        assert window.dashboard.current_page == "guide"
        assert window.guide_font_size == 14
    finally:
        window.close()
