import os
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget

from src.ui.window_flags import (
    TopmostModeController,
    topmost_mode_from_config,
)


def test_topmost_mode_keeps_legacy_boolean_appearance():
    assert topmost_mode_from_config({"always_on_top": True}) == "always"
    assert topmost_mode_from_config({"always_on_top": False}) == "never"
    assert topmost_mode_from_config({}) == "always"


def test_poe_only_mode_tracks_direct_foreground_without_stealing_focus():
    QApplication.instance() or QApplication([])
    widget = QWidget()
    widget.config = {"topmost_mode": "poe_only"}
    controller = TopmostModeController(widget)
    try:
        with (
            patch("src.ui.window_flags.sys.platform", "win32"),
            patch("src.ui.window_flags.get_foreground_window", return_value=123),
            patch("src.ui.window_flags.is_path_of_exile_window", return_value=True),
            patch("src.ui.window_flags.set_native_window_topmost", return_value=True) as set_topmost,
        ):
            controller.configure()

            assert controller._timer.isActive()
            set_topmost.assert_called_once_with(
                widget,
                True,
                place_at_bottom=True,
            )
    finally:
        controller.stop()
        widget.close()


def test_own_window_keeps_poe_context_from_window_behind_it():
    QApplication.instance() or QApplication([])
    widget = QWidget()
    widget.config = {"topmost_mode": "poe_only"}
    controller = TopmostModeController(widget)
    own_handle = int(widget.winId())
    try:
        with (
            patch("src.ui.window_flags.sys.platform", "win32"),
            patch("src.ui.window_flags.get_foreground_window", return_value=own_handle),
            patch(
                "src.ui.window_flags.get_next_visible_window_after",
                return_value=456,
            ) as next_window,
            patch("src.ui.window_flags.is_path_of_exile_window", return_value=True),
            patch("src.ui.window_flags.set_native_window_topmost", return_value=True) as set_topmost,
        ):
            controller.configure()

            next_window.assert_called_once_with(
                own_handle,
                skip_current_process=True,
            )
            set_topmost.assert_called_once_with(
                widget,
                True,
                place_at_bottom=False,
            )
    finally:
        controller.stop()
        widget.close()


def test_own_foreground_drops_topmost_without_sending_window_to_bottom():
    QApplication.instance() or QApplication([])
    widget = QWidget()
    widget.config = {"topmost_mode": "poe_only"}
    controller = TopmostModeController(widget)
    own_handle = int(widget.winId())
    try:
        with (
            patch("src.ui.window_flags.sys.platform", "win32"),
            patch("src.ui.window_flags.get_foreground_window", return_value=own_handle),
            patch(
                "src.ui.window_flags.get_next_visible_window_after",
                return_value=456,
            ),
            patch("src.ui.window_flags.is_path_of_exile_window", return_value=False),
            patch(
                "src.ui.window_flags.set_native_window_topmost",
                return_value=True,
            ) as set_topmost,
        ):
            controller.configure()

            set_topmost.assert_called_once_with(
                widget,
                False,
                place_at_bottom=False,
            )
    finally:
        controller.stop()
        widget.close()


def test_always_and_never_modes_use_static_flags_without_polling():
    QApplication.instance() or QApplication([])
    widget = QWidget()
    controller = TopmostModeController(widget)
    try:
        for mode in ("always", "never"):
            widget.config = {"topmost_mode": mode}
            with (
                patch("src.ui.window_flags.sys.platform", "win32"),
                patch(
                    "src.ui.window_flags.set_native_window_topmost",
                    return_value=True,
                ) as set_topmost,
            ):
                controller.configure()

                assert not controller._timer.isActive()
                set_topmost.assert_not_called()
    finally:
        controller.stop()
        widget.close()
