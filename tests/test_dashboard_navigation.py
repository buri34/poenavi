import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton, QToolButton, QWidget, QVBoxLayout

from src.ui.main_window import ConfigManager, MainWindow, POE1, POE2


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def make_window(app, monkeypatch, version):
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    host = QWidget()
    layout = QVBoxLayout(host)
    window.setCentralWidget(host)
    window.poe_version = version
    window.config = {"client_log_paths": {}, "detached_panels": {}}
    window.detached_panel_windows = {}
    window.panel_registry = {}
    window.guide_lower_widget = QWidget()
    window.global_controls_widget = QWidget()
    utility_layout = QVBoxLayout(window.global_controls_widget)
    for name in ("restore_all_panels_btn", "memo_btn", "vendor_search_btn", "cheat_sheets_btn", "settings_btn"):
        button = QToolButton()
        button.setToolTip(name)
        setattr(window, name, button)
        utility_layout.addWidget(button)
    window.restore_all_panels_btn.hide()
    holder = QWidget()
    window.timer_button_layout = QHBoxLayout(holder)
    window.timer_button_layout.addWidget(window.global_controls_widget)
    monkeypatch.setattr(ConfigManager, "save_config", lambda _config: None)
    for key in ("timer", "guide", "map", "gem"):
        item = QWidget()
        layout.addWidget(item)
        window.panel_registry[key] = {"content": item, "title": key, "layout": layout, "index": layout.indexOf(item)}
    window._install_dashboard(layout)
    window._main_window_initialized = True
    window._initial_positioned = True
    window.resize(635, 867)
    window.show()
    app.processEvents()
    return window


def test_startup_home_opens_existing_settings_from_unconfigured_cta(app, monkeypatch):
    window = make_window(app, monkeypatch, POE2)
    dashboard = window.dashboard
    assert dashboard.current_page == "home"
    assert dashboard.settings_cta.isVisible()
    assert dashboard.settings_cta.parentWidget() is dashboard.home_primary_card
    assert dashboard.home_title.parentWidget() is dashboard.home_primary_card
    assert dashboard.home_timer_card.isHidden()
    QTest.mouseClick(dashboard.settings_cta, Qt.LeftButton)
    app.processEvents()
    assert dashboard.current_page == "settings"
    assert dashboard.buttons["settings"].isChecked()
    assert window._embedded_settings_dialog is not None
    assert window._embedded_settings_dialog.settings_tabs.currentIndex() == 0


def test_configured_home_waits_for_real_location_and_uses_real_summary(app, monkeypatch, tmp_path):
    window = make_window(app, monkeypatch, POE2)
    # Missing file path shows PoE2 clarity and keeps setup CTA visible.
    missing = tmp_path / "missing-Client.txt"
    window.config["client_log_paths"][POE2] = str(missing)
    window._refresh_dashboard_home()
    assert window.dashboard.settings_cta.isVisible()
    assert "PoE2" in window.dashboard.home_title.text()
    assert "見つかりません" in window.dashboard.home_title.text()
    assert "PoE2" in window.dashboard.settings_cta.text()

    log = tmp_path / "Client.txt"
    log.touch()
    window.config["client_log_paths"][POE2] = str(log)
    window._refresh_dashboard_home()
    assert window.dashboard.settings_cta.isHidden()
    assert "未検知" in window.dashboard.home_title.text()
    assert "設定済み" in window.dashboard.home_detail.text()
    assert "PoE2" in window.dashboard.home_detail.text()
    window._refresh_dashboard_home("クリアフェル", {"objective": "ベイラを倒す\nグレルウッドへ進む"})
    assert window.dashboard.home_title.text() == "クリアフェル"
    assert window.dashboard.home_detail.text() == "ベイラを倒す"


@pytest.mark.parametrize("zone", ["クリアフェルの野営地", "The Ziggurat Refuge"])
def test_town_entry_does_not_report_previous_zone_objective(app, monkeypatch, tmp_path, zone):
    window = make_window(app, monkeypatch, POE2)
    log = tmp_path / "Client.txt"
    log.touch()
    window.config["client_log_paths"][POE2] = str(log)
    window.zone_label, window.advice_label = QLabel(), QLabel()
    window.zone_visit_counts = {}
    window._restoring = False
    monkeypatch.setattr(window, "_update_act4_checklist_for_zone", lambda *_: None)
    monkeypatch.setattr(window, "_is_town_zone", lambda _zone: True)
    window._refresh_dashboard_home("クリアフェル", {"objective": "ベイラを倒す"})
    window.on_zone_entered(zone, actual_entry=False)
    assert window.dashboard.home_title.text() == zone
    assert "ベイラ" not in window.dashboard.home_detail.text()


def test_valid_log_path_replacement_invalidates_cached_location(app, monkeypatch, tmp_path):
    window = make_window(app, monkeypatch, POE2)
    first, second = tmp_path / "Client-A.txt", tmp_path / "Client-B.txt"
    first.touch()
    second.touch()
    paths = window.config["client_log_paths"]
    paths[POE2] = str(first)
    window._refresh_dashboard_home("旧ログのエリア", {"objective": "旧ログの目的"})
    paths[POE2] = str(second)
    window._refresh_dashboard_home()
    assert "未検知" in window.dashboard.home_title.text()
    window._refresh_dashboard_home("新ログのエリア")
    assert window.dashboard.home_title.text() == "新ログのエリア"


def test_poe2_startup_does_not_restore_saved_poe1_gem_window(app, monkeypatch):
    window = make_window(app, monkeypatch, POE2)
    original = {"detached": True, "x": 40, "y": 40, "width": 400, "height": 300}
    window.config["detached_panels"]["gem"] = {**original, "minimized": True}
    window._restore_detached_panels()
    window.restore_all_minimized_panels()
    assert "gem" not in window.detached_panel_windows
    assert window.config["detached_panels"]["gem"] == {**original, "minimized": True}


def test_reparented_panels_and_tools_retain_text_opacity(app, monkeypatch):
    window = make_window(app, monkeypatch, POE1)
    window.map_thumbnail = QWidget()
    window.gem_tracker_frame = QWidget()
    window._apply_text_opacity(65)
    for widget in (window.map_thumbnail, window.gem_tracker_frame, window.global_controls_widget):
        assert widget.graphicsEffect() is not None
        assert widget.graphicsEffect().opacity() == pytest.approx(.65)


def test_sidebar_only_switches_right_pane_and_keeps_window_size(app, monkeypatch):
    window = make_window(app, monkeypatch, POE2)
    dashboard = window.dashboard
    assert dashboard.rail.width() == 66
    assert dashboard.utility_group.isVisible()
    assert window.global_controls_widget.parentWidget() is dashboard.utility_group
    assert not window._dashboard_tools.isVisible()
    assert dashboard.rail.mapTo(dashboard, dashboard.rail.rect().topLeft()).x() == 0
    size = window.size()
    for page in ("guide", "timer", "map", "settings", "home"):
        QTest.mouseClick(dashboard.buttons[page], Qt.LeftButton)
        assert dashboard.current_page == page
        assert dashboard.buttons[page].isChecked()
        assert window.size() == size
    assert dashboard.buttons["gem"].isHidden()
    window.activateWindow()
    dashboard.buttons["home"].setFocus()
    app.processEvents()
    QTest.keyClick(dashboard.buttons["home"], Qt.Key_Tab)
    assert dashboard.buttons["guide"].hasFocus()
    QTest.keyClick(dashboard.buttons["guide"], Qt.Key_Space)
    assert dashboard.current_page == "guide"
    dashboard.buttons["map"].setFocus()
    app.processEvents()
    QTest.keyClick(dashboard.buttons["map"], Qt.Key_Tab)
    assert dashboard.buttons["settings"].hasFocus()
    QTest.keyClick(dashboard.buttons["settings"], Qt.Key_Space)
    assert dashboard.current_page == "settings"
    assert dashboard.buttons["settings"].isChecked()


def test_short_rail_tab_reveals_utilities_and_keeps_single_settings(app, monkeypatch):
    window = make_window(app, monkeypatch, POE1)
    window.resize(300, 400)
    window.minimize_panel("guide")
    window.activateWindow()
    selected = window.dashboard.buttons["settings"]
    selected.setFocus()
    app.processEvents()
    assert not window.settings_btn.isVisible()
    assert [button.text() for button in (window.memo_btn, window.vendor_search_btn, window.cheat_sheets_btn)] == ["メモ", "検索", "シート"]
    for button in (window.memo_btn, window.vendor_search_btn, window.cheat_sheets_btn):
        assert button.toolButtonStyle() == Qt.ToolButtonTextUnderIcon
        assert not button.isCheckable()
        assert button.width() == selected.width()
    viewport = window.dashboard.rail.parentWidget()
    for button in (window.restore_all_panels_btn, window.memo_btn, window.vendor_search_btn, window.cheat_sheets_btn):
        QTest.keyClick(selected, Qt.Key_Tab)
        assert button.hasFocus()
        assert viewport.rect().contains(button.mapTo(viewport, button.rect().center()))
        selected = button


def test_dashboard_defaults_to_a_without_a_visible_appearance_toggle(app, monkeypatch):
    monkeypatch.delenv("POENAVI_DASHBOARD_CLASSIC", raising=False)
    window = make_window(app, monkeypatch, POE2)
    dashboard = window.dashboard
    window._apply_bg_opacity(50)
    assert "rgba(0,0,0,48)" in dashboard.home_primary_card.styleSheet()
    assert "rgba(0,0,0,48)" in window._dashboard_timer_card.styleSheet()
    assert {button.text() for button in dashboard.hosts["home"].findChildren(QPushButton)} == {
        dashboard.settings_cta.text(), "攻略を開く", "タイマーを開く",
    }


def test_dashboard_classic_appearance_remains_available_at_launch(app, monkeypatch):
    monkeypatch.setenv("POENAVI_DASHBOARD_CLASSIC", "1")
    window = make_window(app, monkeypatch, POE2)
    window._apply_bg_opacity(50)
    assert window.dashboard.classic_appearance
    assert "rgba(22,32,23,85)" in window.dashboard.home_primary_card.styleSheet()
    assert "rgba(22,32,23,85)" in window._dashboard_timer_card.styleSheet()


@pytest.mark.parametrize("panel_id", ["guide", "map"])
def test_embedded_guide_map_cards_exclude_detached_content(app, monkeypatch, panel_id):
    monkeypatch.delenv("POENAVI_DASHBOARD_CLASSIC", raising=False)
    window = make_window(app, monkeypatch, POE2)
    window.dashboard.select(panel_id)
    card = window.dashboard.embedded_cards[panel_id]
    content = window.panel_registry[panel_id]["content"]
    assert content.parentWidget() is card and card.isVisible()
    window._apply_bg_opacity(50)
    assert "rgba(0,0,0,48)" in card.styleSheet()
    window.detach_panel(panel_id)
    assert card.isHidden() and not card.isAncestorOf(content)
    window.restore_panel(panel_id)
    assert card.isVisible() and content.parentWidget() is card
    monkeypatch.setenv("POENAVI_DASHBOARD_CLASSIC", "1")
    classic = make_window(app, monkeypatch, POE2)
    assert not classic.dashboard.embedded_cards


def test_dashboard_home_buttons_express_roles_without_overriding_classic(app, monkeypatch):
    monkeypatch.delenv("POENAVI_DASHBOARD_CLASSIC", raising=False)
    window = make_window(app, monkeypatch, POE2)
    dashboard = window.dashboard
    assert "background: #b0ff7b" in dashboard.settings_cta.styleSheet()
    assert "background: #252825" in dashboard.home_timer_action.styleSheet()
    assert "QPushButton:focus" in dashboard.guide_cta.styleSheet()
    monkeypatch.setenv("POENAVI_DASHBOARD_CLASSIC", "1")
    classic = make_window(app, monkeypatch, POE2)
    assert "background-color: #c5eaa3" in classic.dashboard.settings_cta.styleSheet()
    assert "#252825" not in classic.dashboard.home_timer_action.styleSheet()


def test_timer_card_tracks_real_detach_restore_and_minimize(app, monkeypatch):
    window = make_window(app, monkeypatch, POE1)
    monkeypatch.setattr(window, "_apply_timer_size", lambda: None)
    from src.ui.styles import Styles

    window.dashboard.classic_appearance = False
    controls = []
    for name in ("start_btn", "stop_btn", "reset_btn", "ready_btn"):
        control = QToolButton()
        control.setStyleSheet("ready sentinel" if name == "ready_btn" else Styles.BUTTON)
        setattr(window, name, control)
        controls.append(control)
    window._timer_button_roles_embedded = None
    window.dashboard.select("timer")
    embedded = tuple(control.styleSheet() for control in controls)
    assert "#b0ff7b" in embedded[0] and "#252825" in embedded[1] and "#252825" in embedded[2]
    assert embedded[3] == "ready sentinel"
    panel = window.panel_registry["timer"]["content"]
    card = window._dashboard_timer_card
    assert panel.parentWidget() is card and card.isVisible()
    window.detach_panel("timer")
    assert card.isHidden()
    assert window.detached_panel_windows["timer"].content is panel
    assert tuple(control.styleSheet() for control in controls) == (Styles.BUTTON,) * 3 + ("ready sentinel",)
    window.restore_panel("timer")
    assert tuple(control.styleSheet() for control in controls) == embedded
    assert panel.parentWidget() is card and card.isVisible()
    window.minimize_panel("timer")
    assert card.isHidden()
    window.restore_all_minimized_panels()
    assert card.isVisible()


def test_poe1_gem_detach_and_restore_remain_on_gem_page(app, monkeypatch):
    window = make_window(app, monkeypatch, POE1)
    dashboard = window.dashboard
    QTest.mouseClick(dashboard.buttons["gem"], Qt.LeftButton)
    record = window.panel_registry["gem"]
    widget = record["content"]
    assert dashboard.current_page == "gem"
    assert widget.isVisible()
    window.detach_panel("gem")
    assert window.detached_panel_windows["gem"].content is widget
    window.restore_panel("gem")
    assert widget.parentWidget() is dashboard.hosts["gem"]
    assert widget.isVisible()


def test_compact_startup_expands_inside_available_screen(app, monkeypatch):
    window = make_window(app, monkeypatch, POE2)
    available = QRect(0, 0, 800, 620)
    monkeypatch.setattr(window, "screen", lambda: type("Screen", (), {"availableGeometry": lambda _self: available})())
    window._main_window_initialized = False
    window.resize(635, 1200)
    for key in ("timer", "guide", "map"):
        window.minimize_panel(key)
    window.move(50, 480)
    window._main_window_initialized = True
    window.dashboard.compact_home.click()
    assert available.contains(window.geometry())


def test_minimize_all_shows_compact_home_and_restore_keeps_selected_page(app, monkeypatch):
    window = make_window(app, monkeypatch, POE2)
    window.dashboard.buttons["map"].click()
    for key in ("timer", "guide", "map"):
        window.minimize_panel(key)
    app.processEvents()
    assert window.dashboard.isHidden()
    assert window.dashboard.compact_home.isVisible()
    assert window.height() == 90
    available = QRect(0, 0, 1200, 1000)
    monkeypatch.setattr(window, "screen", lambda: type("Screen", (), {"availableGeometry": lambda _self: available})())
    window.move(50, 900)
    window.restore_all_minimized_panels()
    app.processEvents()
    assert window.size().toTuple() == (635, 867)
    assert available.contains(window.geometry())
    assert window.dashboard.current_page == "map"
    assert window.panel_registry["map"]["content"].isVisible()
    for key in ("timer", "guide", "map"):
        window.minimize_panel(key)
    window.dashboard.compact_home.click()
    app.processEvents()
    assert window.dashboard.current_page == "home"
    assert window.size().toTuple() == (635, 867)
