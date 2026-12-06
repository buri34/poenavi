from unittest.mock import Mock, patch

from PySide6.QtWidgets import QMainWindow

from src.poetore.ui import prepare_poetore_window
from src.ui.poetore_mode_window import PoetoreModeWindow
from src.utils.poe_version_data import POE2


def test_metadata_prewarm_starts_after_show_and_only_once(qtbot, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.poetore.prewarm.start_search_metadata_prewarm", calls.append,
    )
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


def test_scheduled_metadata_prewarm_does_not_run_after_shutdown(
    qtbot, monkeypatch,
):
    calls = []
    monkeypatch.setattr(
        "src.poetore.prewarm.start_search_metadata_prewarm", calls.append,
    )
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


def test_prepare_poetore_window_can_skip_prewarm_and_reuse_window(qapp):
    owner = Mock()
    owner._poetore_window = None
    owner.config = {"poe_version": POE2}

    with patch(
        "src.poetore.prewarm.start_search_metadata_prewarm",
    ) as start_prewarm:
        window = prepare_poetore_window(owner, prewarm=False)
        reused = prepare_poetore_window(owner, prewarm=False)

    try:
        assert reused is window
        start_prewarm.assert_not_called()
    finally:
        window.close()


def test_prepare_poetore_window_prewarms_selected_version_by_default(qapp):
    owner = Mock()
    owner._poetore_window = None
    owner.config = {"poe_version": POE2}

    with patch(
        "src.poetore.prewarm.start_search_metadata_prewarm",
    ) as start_prewarm:
        window = prepare_poetore_window(owner)

    try:
        start_prewarm.assert_called_once_with(POE2)
    finally:
        window.close()
