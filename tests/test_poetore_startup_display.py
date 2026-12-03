from PySide6.QtWidgets import QMainWindow

from src.ui.poetore_mode_window import PoetoreModeWindow
from src.utils.poe_version_data import POE2


def test_metadata_prewarm_starts_after_show_and_only_once(qtbot, monkeypatch):
    calls = []
    monkeypatch.setattr('src.poetore.prewarm.start_search_metadata_prewarm', calls.append)
    window = PoetoreModeWindow.__new__(PoetoreModeWindow)
    QMainWindow.__init__(window)
    window.poe_version = POE2
    try:
        assert calls == []
        window.show()
        assert calls == []
        qtbot.waitUntil(lambda: calls == [POE2], timeout=3000)
        window.hide()
        window.show()
        qtbot.wait(300)
        assert calls == [POE2]
    finally:
        window.hide()
        window.deleteLater()


def test_scheduled_metadata_prewarm_does_not_run_after_shutdown(qtbot, monkeypatch):
    calls = []
    monkeypatch.setattr('src.poetore.prewarm.start_search_metadata_prewarm', calls.append)
    window = PoetoreModeWindow.__new__(PoetoreModeWindow)
    QMainWindow.__init__(window)
    window.poe_version = POE2
    try:
        window.show()
        window._closed_for_shutdown = True
        window.hide()
        qtbot.wait(350)
        assert calls == []
    finally:
        window.deleteLater()
