from unittest.mock import Mock, patch

import pytest
from pynput.keyboard import Key
from PySide6.QtCore import QTimer

from src.poetore.ui import PoetoreWindow


@pytest.mark.parametrize("ctrl_held", [True, False])
@pytest.mark.parametrize("use_release_callback", [True, False])
def test_auto_hide_copy_uses_ctrl_c_if_ctrl_was_already_released(
    qtbot, ctrl_held, use_release_callback,
):
    window = PoetoreWindow()
    qtbot.addWidget(window)
    scheduled = []
    with (
        patch("src.poetore.ui.get_foreground_window", return_value=42),
        patch("src.poetore.ui.is_path_of_exile_window", return_value=True),
        patch("pynput.keyboard.Controller"),
        patch.object(
            QTimer,
            "singleShot",
            side_effect=lambda _ms, callback: scheduled.append(callback),
        ),
        patch.object(window, "_send_copy") as send_copy,
    ):
        window._physical_capture_ctrl_down = Mock(return_value=ctrl_held)
        window.capture_from_poe(auto_hide=True, capture_hotkey="ctrl+d")
        if use_release_callback:
            window.capture_hotkey_released()
        else:
            scheduled[0]()
        for follow_up in scheduled:
            follow_up()
        send_copy.assert_called_once_with(
            ("c",) if ctrl_held else (Key.ctrl, "c"),
            window._capture_item_copy,
        )


@pytest.mark.parametrize("has_verified_target", [True, False])
def test_pending_capture_never_sends_copy_without_a_matching_target(
    qtbot, has_verified_target,
):
    window = PoetoreWindow()
    qtbot.addWidget(window)
    with (
        patch("src.poetore.ui.get_foreground_window", side_effect=[42, 43]),
        patch(
            "src.poetore.ui.is_path_of_exile_window",
            return_value=has_verified_target,
        ),
        patch("pynput.keyboard.Controller"),
        patch.object(QTimer, "singleShot"),
        patch.object(window, "_send_copy") as send_copy,
    ):
        window.capture_from_poe(auto_hide=False)
        window.capture_hotkey_released()
        send_copy.assert_not_called()


@pytest.mark.parametrize("poe_captured", [True, False])
def test_auto_hide_trigger_release_requires_verified_foreground(
    qtbot, poe_captured,
):
    window = PoetoreWindow()
    qtbot.addWidget(window)
    with (
        patch("src.poetore.ui.get_foreground_window", side_effect=[42, 43]),
        patch(
            "src.poetore.ui.is_path_of_exile_window",
            return_value=poe_captured,
        ),
        patch("pynput.keyboard.Controller") as controller,
        patch.object(QTimer, "singleShot"),
    ):
        window.capture_from_poe(auto_hide=True, capture_hotkey="ctrl+d")
        controller.return_value.release.assert_not_called()


def test_interactive_waits_for_physical_alt_before_copying(qtbot):
    window = PoetoreWindow()
    qtbot.addWidget(window)
    scheduled = []
    with (
        patch("src.poetore.ui.get_foreground_window", return_value=42),
        patch("src.poetore.ui.is_path_of_exile_window", return_value=True),
        patch("pynput.keyboard.Controller"),
        patch.object(
            QTimer,
            "singleShot",
            side_effect=lambda _ms, callback: scheduled.append(callback),
        ),
        patch.object(window, "_send_copy") as send_copy,
    ):
        window._physical_capture_extra_modifier_down = Mock(return_value=True)
        window.capture_from_poe(capture_hotkey="alt+d")
        window.capture_hotkey_released()
        send_copy.assert_not_called()
        window._physical_capture_extra_modifier_down.return_value = False
        scheduled[-1]()
        scheduled[0]()
        send_copy.assert_called_once_with(
            (Key.ctrl, "c"), window._capture_item_copy,
        )
