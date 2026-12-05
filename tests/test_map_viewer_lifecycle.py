import os
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "minimal")

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from src.ui.map_viewer import MapImageDialog, MapThumbnailWidget, geometry_inside_available_screens


class WindowVisibilityRecorder(QObject):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.labels_shown_as_windows = []
        self.map_events = []

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show and isinstance(obj, QLabel) and obj.isWindow():
            self.labels_shown_as_windows.append(obj.text())
        if isinstance(obj, MapImageDialog) and event.type() in (QEvent.Show, QEvent.Hide):
            self.map_events.append(event.type())
        return False

    def __enter__(self):
        self.app.installEventFilter(self)
        return self

    def __exit__(self, *_):
        self.app.removeEventFilter(self)


def test_poe2_notice_never_shows_as_a_standalone_window():
    app = QApplication.instance() or QApplication([])
    with WindowVisibilityRecorder(app) as events:
        dialog = MapImageDialog("missing-map.png", poe_version="PoE2")
        assert events.labels_shown_as_windows == []
    dialog.close()


def test_positioned_map_shows_once_and_stays_visible():
    app = QApplication.instance() or QApplication([])
    thumb = MapThumbnailWidget()
    thumb.current_paths = ["missing-map.png"]
    try:
        with WindowVisibilityRecorder(app) as events:
            thumb.open_first_map()
            QTest.qWait(50)
            dialog = thumb._open_dialog
            assert dialog is not None and dialog.isVisible()
            assert events.map_events == [QEvent.Show]
            screen = dialog.screen()
            assert screen.availableGeometry().contains(dialog.frameGeometry().topLeft())
    finally:
        thumb.clear()
        thumb.close()


def test_preview_is_top_aligned_and_resizes_with_its_pane(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    path = str(tmp_path / "map.png")
    image = QPixmap(500, 250)
    image.fill(Qt.darkGreen)
    assert image.save(path)
    monkeypatch.setattr("src.ui.map_viewer.load_zone_maps", lambda *_args, **_kwargs: [path])
    pane = MapThumbnailWidget()
    pane.resize(510, 480)
    pane.load_maps("クリアフェル", poe_version="PoE2")
    pane.show()
    app.processEvents()
    preview = pane._thumbs[0]
    assert "表示エリア" in pane.header_label.text()
    assert "クリアフェル" in pane.header_label.text()
    assert preview.width() >= 300
    assert abs(preview.height() * 2 - preview.width()) < 12
    assert pane.thumb_scroll.y() - pane.header_label.geometry().bottom() < 18
    pane.resize(245, 480)
    app.processEvents()
    assert preview.width() <= 245
    assert pane.thumb_scroll.horizontalScrollBar().maximum() == 0
    pane.close()


def test_keyboard_opens_the_focused_map_and_empty_load_clears_it(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    paths = [str(tmp_path / name) for name in ("first.png", "second.png")]
    image = QPixmap(500, 250)
    image.fill(Qt.darkGreen)
    for path in paths:
        assert image.save(path)
    monkeypatch.setattr("src.ui.map_viewer.load_zone_maps", lambda zone, **_: paths if zone else [])
    pane = MapThumbnailWidget()
    pane.resize(245, 420)
    pane.load_maps("クリアフェル")
    pane.show()
    pane.activateWindow()
    app.processEvents()
    first, second = pane._thumbs
    first.setFocus()
    QTest.keyClick(first, Qt.Key_Tab)
    assert second.hasFocus()
    viewport = pane.thumb_scroll.viewport()
    mapped = second.mapTo(viewport, second.rect().center())
    assert viewport.rect().contains(mapped)
    assert viewport.height() >= second.height()
    pane.hide()
    pane.show()
    app.processEvents()
    assert second.isVisible()
    QTest.keyClick(second, Qt.Key_Return)
    assert pane._open_dialog.image_path == paths[1]
    existing = pane._open_dialog
    QTest.mouseClick(first, Qt.LeftButton)
    assert pane._open_dialog is existing
    assert existing.image_path == paths[0]
    QTest.keyClick(existing, Qt.Key_Escape)
    app.processEvents()
    assert pane.focusWidget() is first
    QTest.keyClick(first, Qt.Key_Space)
    assert pane._open_dialog.image_path == paths[0]
    pane.load_maps("")
    assert not pane.current_paths
    assert not pane._thumbs
    assert pane._open_dialog is None
    pane.close()


def test_unreadable_map_does_not_show_the_previous_image(tmp_path):
    app = QApplication.instance() or QApplication([])
    valid, broken = tmp_path / "valid.png", tmp_path / "broken.png"
    image = QPixmap(120, 80)
    image.fill(Qt.darkGreen)
    assert image.save(str(valid))
    broken.write_bytes(b"not a PNG")
    dialog = MapImageDialog(str(valid), all_paths=[str(valid), str(broken)])
    try:
        assert not dialog.image_label.pixmap().isNull()
        QTest.keyClick(dialog, Qt.Key_Right)
        assert dialog.image_label.pixmap().isNull()
        assert "読み込めません" in dialog.image_label.text()
        QTest.keyClick(dialog, Qt.Key_Left)
        assert not dialog.image_label.pixmap().isNull()
        assert not dialog.image_label.text()
    finally:
        dialog.close()
        app.processEvents()


def test_map_image_dialog_does_not_quit_the_application_when_closed():
    QApplication.instance() or QApplication([])
    with patch("src.utils.config_manager.ConfigManager.load_config", return_value={}):
        dialog = MapImageDialog("missing-map.png")

    assert not dialog.testAttribute(Qt.WA_QuitOnClose)
    dialog.close()


def test_map_image_notice_is_only_shown_for_poe2():
    QApplication.instance() or QApplication([])
    with patch("src.utils.config_manager.ConfigManager.load_config", return_value={}):
        poe1_dialog = MapImageDialog("missing-map.png", poe_version="PoE1")
        poe2_dialog = MapImageDialog("missing-map.png", poe_version="PoE2")

    assert poe1_dialog.notice_label.isHidden()
    assert not poe2_dialog.notice_label.isHidden()
    assert poe2_dialog.notice_label.text() == (
        "リーグ毎でPoE2はマップ構造自体が大きく変わり、掲載画像が現行リーグと異なる場合があるため、"
        "参考情報としてご利用ください。"
    )
    poe1_dialog.close()
    poe2_dialog.close()


def test_map_image_geometry_is_clamped_inside_monitor_work_area():
    corrected = geometry_inside_available_screens(
        QRect(1700, -80, 500, 600), [QRect(0, 0, 1920, 1040)],
    )

    assert corrected == QRect(1420, 0, 500, 600)


def test_map_image_geometry_supports_negative_monitor_coordinates():
    corrected = geometry_inside_available_screens(
        QRect(-2200, -120, 640, 700),
        [QRect(-1920, 0, 1920, 1040), QRect(0, 0, 2560, 1400)],
    )

    assert corrected == QRect(-1920, 0, 640, 700)


def test_oversized_map_image_is_reduced_to_available_work_area():
    corrected = geometry_inside_available_screens(
        QRect(5000, 400, 3000, 1800),
        [QRect(-1920, 0, 1920, 1040), QRect(0, 0, 2560, 1400)],
    )

    assert corrected == QRect(0, 0, 2560, 1400)
