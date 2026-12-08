import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from src.utils.config_manager import ConfigManager
from src.utils.window_focus import (
    get_foreground_window,
    get_next_visible_window_after,
    is_path_of_exile_window,
)


TOPMOST_POE_ONLY = "poe_only"
TOPMOST_ALWAYS = "always"
TOPMOST_NEVER = "never"
TOPMOST_MODES = frozenset({
    TOPMOST_POE_ONLY,
    TOPMOST_ALWAYS,
    TOPMOST_NEVER,
})

# みにナビ用の既存名は互換性のため維持する。
MINI_TOPMOST_POE_ONLY = TOPMOST_POE_ONLY
MINI_TOPMOST_ALWAYS = TOPMOST_ALWAYS
MINI_TOPMOST_NEVER = TOPMOST_NEVER
MINI_TOPMOST_MODES = TOPMOST_MODES


def topmost_mode_from_config(config) -> str:
    """設定dictから、互換性を保って本体の前面表示モードを返す。"""
    if isinstance(config, dict):
        mode = config.get("topmost_mode")
        if mode in TOPMOST_MODES:
            return mode
        if config.get("always_on_top") is False:
            return TOPMOST_NEVER
    return TOPMOST_ALWAYS


def _topmost_mode(parent=None):
    if parent is not None and hasattr(parent, "config"):
        config = parent.config
    else:
        config = ConfigManager.load_config()
    return topmost_mode_from_config(config)


def _is_always_on_top_enabled(parent=None):
    """互換用。常時最前面モードの場合だけTrueを返す。"""
    return _topmost_mode(parent) == TOPMOST_ALWAYS


def _with_optional_always_on_top(flags, parent=None):
    if _is_always_on_top_enabled(parent):
        return flags | Qt.WindowStaysOnTopHint
    return flags & ~Qt.WindowStaysOnTopHint


def mini_topmost_mode_from_config(config) -> str:
    """設定dictから、互換性を保ってみになびの前面表示モードを返す。"""
    mini_config = config.get("mini_guide_overlay", {}) if isinstance(config, dict) else {}
    if isinstance(mini_config, dict):
        mode = mini_config.get("topmost_mode")
        if mode in MINI_TOPMOST_MODES:
            return mode
        if mini_config.get("always_on_top") is False:
            return MINI_TOPMOST_NEVER
    return MINI_TOPMOST_POE_ONLY


def _mini_topmost_mode(parent=None):
    """みになびの前面表示モード。旧設定は新しい標準仕様へ読み替える。"""
    if parent is not None and hasattr(parent, "config"):
        config = parent.config
    else:
        config = ConfigManager.load_config()
    return mini_topmost_mode_from_config(config)


def _is_mini_always_on_top_enabled(parent=None):
    """互換用。常時最前面モードの場合だけTrueを返す。"""
    return _mini_topmost_mode(parent) == MINI_TOPMOST_ALWAYS


def _with_optional_mini_always_on_top(flags, parent=None):
    if _is_mini_always_on_top_enabled(parent):
        return flags | Qt.WindowStaysOnTopHint
    return flags & ~Qt.WindowStaysOnTopHint


def set_native_window_topmost(
    widget,
    enabled: bool,
    *,
    place_at_bottom: bool = True,
) -> bool:
    """Windowsでフォーカスを奪わず、既存ウィンドウの前面属性だけを切り替える。"""
    if sys.platform != "win32" or widget is None:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        # HWND_NOTOPMOST (-2) leaves the window above every regular window.
        # When PoE loses focus the app must move behind the newly active app,
        # so use HWND_BOTTOM while also dropping the topmost status.
        if enabled:
            insert_after = wintypes.HWND(-1)  # HWND_TOPMOST
        elif place_at_bottom:
            insert_after = wintypes.HWND(1)  # HWND_BOTTOM
        else:
            insert_after = wintypes.HWND(-2)  # HWND_NOTOPMOST
        flags = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(int(widget.winId())),
                insert_after,
                0,
                0,
                0,
                0,
                flags,
            )
        )
    except Exception as exc:
        print(f"[WINDOW] topmost update failed: {exc}")
        return False


class TopmostModeController:
    """PoEの前面状態に連動し、フォーカスを奪わず本体のZ-orderを切り替える。"""

    POLL_INTERVAL_MS = 350

    def __init__(self, widget):
        self.widget = widget
        self._last_state = None
        self._foreground_is_own = False
        self._timer = QTimer(widget)
        self._timer.setInterval(self.POLL_INTERVAL_MS)
        self._timer.timeout.connect(self.refresh)

    def configure(self):
        mode = _topmost_mode(self.widget)
        if sys.platform == "win32" and mode == TOPMOST_POE_ONLY:
            self._timer.start()
        else:
            self._timer.stop()
        self._last_state = None
        if mode != TOPMOST_POE_ONLY:
            return
        self.refresh()

    def stop(self):
        self._timer.stop()

    def _own_window_handles(self) -> set[int]:
        handles = {int(self.widget.winId())}
        app = QApplication.instance()
        if app is None:
            return handles
        for window in app.topLevelWidgets():
            if window is not self.widget and not window.isVisible():
                continue
            try:
                handles.add(int(window.winId()))
            except (RuntimeError, TypeError, ValueError):
                continue
        return handles

    def _poe_is_active_context(self) -> bool:
        foreground = get_foreground_window()
        self._foreground_is_own = False
        if not foreground:
            return False
        if int(foreground) in self._own_window_handles():
            self._foreground_is_own = True
            foreground = get_next_visible_window_after(
                foreground,
                skip_current_process=True,
            )
        return bool(foreground and is_path_of_exile_window(foreground))

    def refresh(self):
        mode = _topmost_mode(self.widget)
        if mode != TOPMOST_POE_ONLY:
            return
        desired = self._poe_is_active_context()
        if desired == self._last_state:
            return
        updated = set_native_window_topmost(
            self.widget,
            desired,
            place_at_bottom=not self._foreground_is_own,
        )
        if updated or sys.platform != "win32":
            self._last_state = desired


def native_window_z_order_state(widget, foreground_hwnd=None) -> dict:
    """Return privacy-safe topmost and relative Z-order state for diagnostics."""
    unknown = {"topmost": None, "foreground_above": None}
    if sys.platform != "win32" or widget is None:
        return unknown
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = int(widget.winId())
        if not hwnd:
            return unknown

        GWL_EXSTYLE = -20
        WS_EX_TOPMOST = 0x00000008
        GW_HWNDNEXT = 2
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.GetTopWindow.argtypes = [wintypes.HWND]
        user32.GetTopWindow.restype = wintypes.HWND
        user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetWindow.restype = wintypes.HWND

        ex_style = int(user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE))
        foreground_above = None
        foreground = int(foreground_hwnd or 0)
        if foreground:
            widget_index = None
            foreground_index = None
            current = user32.GetTopWindow(None)
            for index in range(4096):
                current_value = int(current or 0)
                if not current_value:
                    break
                if current_value == hwnd:
                    widget_index = index
                if current_value == foreground:
                    foreground_index = index
                if widget_index is not None and foreground_index is not None:
                    break
                current = user32.GetWindow(current, GW_HWNDNEXT)
            if widget_index is not None and foreground_index is not None:
                foreground_above = foreground_index < widget_index

        return {
            "topmost": bool(ex_style & WS_EX_TOPMOST),
            "foreground_above": foreground_above,
        }
    except Exception as exc:
        print(f"[MINI NAVI] Z-order diagnostic failed: {exc}")
        return unknown
