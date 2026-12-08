from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from src.ui.mini_navi import MiniNaviOverlay


def test_compact_size_follows_text_and_preserves_anchor(qapp, monkeypatch):
    parent = QWidget()
    parent.config = {"mini_guide_overlay": {"enabled": True, "display_mode": "compact", "font_size": 18,
                     "compact_geometry": {"width": 600, "height": 110, "position": {"x": 30, "y": 40}}}}
    parent.is_act4_checklist_available_context = lambda: True
    monkeypatch.setattr(MiniNaviOverlay, "_available_screen_geometry", lambda self: QRect(0, 0, 640, 360))
    monkeypatch.setattr("src.ui.mini_navi.QApplication.screenAt", lambda _point: None)
    overlay = MiniNaviOverlay(parent)
    try:
        overlay.show_waiting_for_area()
        assert overlay.width() < 500
        assert overlay.height() < 50
        assert overlay.text_label.text() == "エリア入場待ち"
        overlay.update_content({"text": "先へ進む"})
        qapp.processEvents()
        short = overlay.size()
        assert short.height() < 50
        assert overlay.geometry().contains(overlay.lock_button_window.geometry())
        assert overlay.text_scroll.verticalScrollBar().maximum() == 0
        assert overlay.pos() == QPoint(30, 40)
        controls = overlay.lock_button_window
        assert not controls.geometry().intersects(overlay.text_label.rect().translated(overlay.text_label.mapToGlobal(QPoint())))
        overlay.update_content({"text": "\n".join(["長い案内です。詳細を確認して次の場所へ進みます。"] * 40)})
        assert overlay.width() > short.width()
        assert QRect(0, 0, 640, 360).contains(overlay.geometry())
        bar = overlay.text_scroll.verticalScrollBar()
        assert bar.maximum() > 0
        bar.setValue(bar.maximum())
        long = overlay._current_content
        overlay.update_content(long)
        assert bar.value() > 0
        overlay.update_content(long, zone_id="next-area")
        assert bar.value() == 0
        overlay.update_content({"text": "先へ進む"})
        assert overlay.size() == short
        assert overlay.pos() == QPoint(30, 40)
    finally:
        overlay.close()


def test_narrow_right_edge_keeps_all_locked_ribbon_controls_inside(qapp, monkeypatch):
    available = QRect(0, 0, 215, 180)
    monkeypatch.setattr(MiniNaviOverlay, "_available_screen_geometry", lambda self: available)
    monkeypatch.setattr("src.ui.mini_navi.QApplication.screenAt", lambda _: None)
    monkeypatch.setattr("src.ui.mini_navi.ConfigManager.save_config", lambda _: None)
    parent = QWidget()
    parent.config = {"mini_guide_overlay": {"enabled": True, "display_mode": "compact", "locked": True,
                     "compact_geometry": {"position": {"x": 208, "y": 136}}}}
    parent.is_act4_checklist_available_context = lambda: True
    overlay = MiniNaviOverlay(parent)
    try:
        overlay.update_content({"text": "グレルウッドへ進む"})
        qapp.processEvents()
        controls = overlay.lock_button_window
        assert available.contains(overlay.geometry())
        assert overlay.geometry().contains(controls.geometry())
        assert all(button.isVisible() for button in (controls.restore_button, controls.act4_button, controls.button))
        body = overlay.text_scroll.rect().translated(overlay.text_scroll.mapToGlobal(QPoint()))
        assert not controls.geometry().intersects(body)
        QTest.mouseClick(controls.button, Qt.LeftButton)
        assert not overlay.config()["locked"]
    finally:
        overlay.close()


def test_settings_keep_obs_waiting_and_refit_visible_content(qapp, monkeypatch):
    parent = QWidget()
    cfg = parent.config = {"mini_guide_overlay": {"enabled": True, "display_mode": "standard"}}
    monkeypatch.setattr("src.ui.mini_navi.ConfigManager.save_config", lambda _: None)
    overlay = MiniNaviOverlay(parent)
    try:
        position, handle = overlay.pos(), overlay.winId()
        overlay.apply_settings()
        assert overlay.size().toTuple() == (8, 8)
        assert overlay.pos() == position and overlay.winId() == handle
        assert overlay.windowOpacity() <= .01
        overlay.update_content({"text": "先へ進む"}, exp_guide={"text": "info"})
        standard = overlay.width()
        assert not overlay.exp_label.isHidden()
        cfg["mini_guide_overlay"]["display_mode"] = "compact"
        overlay.apply_settings()
        assert overlay.width() < standard
        assert overlay.exp_label.isHidden()
        cfg["mini_guide_overlay"]["display_mode"] = "standard"
        overlay.apply_settings()
        assert overlay.width() == standard
        assert not overlay.exp_label.isHidden()
    finally:
        overlay.close()


def test_drag_defers_poe_only_demotion_and_resumes_on_release(qapp, monkeypatch):
    parent = QWidget()
    parent.config = {"mini_guide_overlay": {"enabled": True, "locked": False}}
    state = {"active": True}
    calls = []
    monkeypatch.setattr(MiniNaviOverlay, "_poe_is_active_context", lambda self: state["active"])
    monkeypatch.setattr("src.ui.mini_navi.set_native_window_topmost", lambda widget, enabled: calls.append(enabled) or True)
    monkeypatch.setattr("src.ui.mini_navi.native_window_z_order_state", lambda *_: {"topmost": bool(calls and calls[-1]), "foreground_above": None})
    monkeypatch.setattr("src.ui.mini_navi.ConfigManager.save_config", lambda _: None)
    overlay = MiniNaviOverlay(parent)
    try:
        overlay.update_content({"text": "先へ進む"})
        assert overlay._last_topmost_state is True
        point = overlay.rect().center()
        QTest.mousePress(overlay, Qt.LeftButton, pos=point)
        assert overlay._drag_pos is not None
        state["active"] = False
        calls.clear()
        QCoreApplication.sendEvent(overlay, QEvent(QEvent.WindowDeactivate))
        assert overlay._drag_pos is not None
        overlay._refresh_topmost_state()
        assert not calls
        QTest.mouseRelease(overlay, Qt.LeftButton, pos=point)
        assert calls and all(value is False for value in calls)
    finally:
        overlay.close()
