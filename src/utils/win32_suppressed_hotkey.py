"""Win32 low-level keyboard hook for one conditionally suppressed hotkey."""

from __future__ import annotations

import ctypes
import queue
import threading
from time import monotonic
from ctypes import wintypes


WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
WH_KEYBOARD_LL = 13
LLKHF_INJECTED = 0x00000010
HC_ACTION = 0

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C

MODIFIER_GROUPS = {
    "ctrl": {VK_CONTROL, VK_LCONTROL, VK_RCONTROL},
    "alt": {VK_MENU, VK_LMENU, VK_RMENU},
    "shift": {VK_SHIFT, VK_LSHIFT, VK_RSHIFT},
    "win": {VK_LWIN, VK_RWIN},
}

NAMED_VIRTUAL_KEYS = {
    "space": 0x20, "pageup": 0x21, "pagedown": 0x22,
    "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "insert": 0x2D,
}


def _parse_hotkey(
    hotkey: str, *, allow_unmodified: bool = False,
) -> tuple[frozenset[str], int]:
    parts = [
        part.strip().casefold()
        for part in str(hotkey or "").split("+")
        if part.strip()
    ]
    aliases = {"control": "ctrl"}
    parts = [aliases.get(part, part) for part in parts]
    modifiers = parts[:-1]
    key = parts[-1] if parts else ""
    if not modifiers and not allow_unmodified:
        raise ValueError("suppressed hotkey requires Ctrl, Alt, or Shift")
    if (
        any(part not in {"ctrl", "alt", "shift"} for part in modifiers)
        or len(set(modifiers)) != len(modifiers)
        or key in {"ctrl", "alt", "shift", "win", "meta"}
    ):
        raise ValueError(
            "suppressed hotkey must use Ctrl/Alt/Shift and one regular key"
        )
    if len(key) == 1 and key.isascii() and key.isalnum():
        target_vk = ord(key.upper())
    elif key in NAMED_VIRTUAL_KEYS:
        target_vk = NAMED_VIRTUAL_KEYS[key]
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        target_vk = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"unsupported suppressed hotkey key: {key}")
    return frozenset(modifiers), target_vk


class HotkeyEventProcessor:
    """Pure state machine used by the native hook and unit tests."""

    def __init__(
        self, required_modifier_groups, target_vk: int, should_suppress, on_event,
    ):
        if required_modifier_groups is None:
            required_modifier_groups = frozenset()
        elif isinstance(required_modifier_groups, int):
            required_modifier_groups = {
                VK_CONTROL: frozenset({"ctrl"}),
                VK_MENU: frozenset({"alt"}),
                VK_SHIFT: frozenset({"shift"}),
            }.get(required_modifier_groups, frozenset())
        self.required_modifier_groups = frozenset(required_modifier_groups)
        self.target_vk = target_vk
        self.should_suppress = should_suppress
        self.on_event = on_event
        self.pressed_modifier_groups = set()
        self.suppressing_target = False

    def process(self, vk_code: int, is_down: bool, *, injected: bool = False) -> bool:
        modifier_group = next(
            (name for name, virtual_keys in MODIFIER_GROUPS.items()
             if vk_code in virtual_keys),
            None,
        )
        if modifier_group is not None:
            if is_down:
                self.pressed_modifier_groups.add(modifier_group)
            else:
                self.pressed_modifier_groups.discard(modifier_group)
            return False
        if vk_code != self.target_vk:
            return False
        if is_down:
            if self.suppressing_target:
                return True
            modifier_matches = (
                self.pressed_modifier_groups == self.required_modifier_groups
            )
            if modifier_matches and self.should_suppress():
                self.suppressing_target = True
                self.on_event("pressed")
                return True
            return False
        if self.suppressing_target:
            self.suppressing_target = False
            self.on_event("released")
            return True
        return False


class Win32SuppressedHotkeyHook:
    """Own and run a WH_KEYBOARD_LL hook on a dedicated message-loop thread."""

    def __init__(
        self, hotkey: str, *, should_suppress, on_event,
        allow_unmodified: bool = False,
    ):
        modifier_groups, target_vk = _parse_hotkey(
            hotkey, allow_unmodified=allow_unmodified,
        )
        self._processor = HotkeyEventProcessor(
            modifier_groups, target_vk, should_suppress, on_event,
        )
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._thread_id = 0
        self._hook = None
        self._callback = None
        self._startup = queue.Queue(maxsize=1)

    @property
    def is_running(self) -> bool:
        return bool(
            self._thread
            and self._thread.is_alive()
            and self._hook
            and not self._stop_event.is_set()
        )

    @property
    def has_live_thread(self) -> bool:
        thread = self._thread
        return bool(thread and thread.is_alive())

    def start(self, timeout: float = 3.0) -> None:
        if self.is_running:
            return
        if self.has_live_thread:
            self.stop(timeout=min(timeout, 1.0))
            if self.has_live_thread:
                raise RuntimeError("previous Win32 hotkey hook thread is still shutting down")
        stop_event = threading.Event()
        startup: queue.Queue = queue.Queue(maxsize=1)
        with self._lock:
            self._stop_event = stop_event
            self._startup = startup
            self._thread_id = 0
            self._hook = None
            self._callback = None
            self._thread = threading.Thread(
                target=self._run,
                args=(stop_event, startup),
                name="PoENaviWin32Hotkey",
                daemon=True,
            )
            thread = self._thread
        thread.start()
        try:
            result = startup.get(timeout=timeout)
        except queue.Empty as exc:
            stop_event.set()
            self.stop(timeout=min(timeout, 1.0))
            raise TimeoutError("Win32 hotkey hook startup timed out") from exc
        except BaseException:
            stop_event.set()
            self.stop(timeout=min(timeout, 1.0))
            raise
        if isinstance(result, BaseException):
            stop_event.set()
            self.stop(timeout=min(timeout, 1.0))
            raise result

    def stop(self, timeout: float = 3.0) -> None:
        with self._lock:
            self._stop_event.set()
            thread = self._thread
        if not thread:
            return
        deadline = monotonic() + max(0.0, float(timeout))
        while thread.is_alive():
            tid = self._thread_id
            if tid:
                try:
                    ctypes.windll.user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
                except Exception:
                    pass
            remaining = deadline - monotonic()
            if remaining <= 0:
                thread.join(0)
                break
            thread.join(min(0.02, remaining))
        with self._lock:
            if self._thread is thread and not thread.is_alive():
                self._thread = None
                self._thread_id = 0
                self._hook = None
                self._callback = None

    def _run(self, stop_event: threading.Event, startup: queue.Queue) -> None:
        installed_hook = None
        try:
            if stop_event.is_set():
                return
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32

            user32.SetWindowsHookExW.restype = ctypes.c_void_p
            user32.SetWindowsHookExW.argtypes = [
                ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
            ]
            user32.CallNextHookEx.restype = ctypes.c_ssize_t
            user32.CallNextHookEx.argtypes = [
                ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM,
            ]
            user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
            kernel32.GetModuleHandleW.restype = ctypes.c_void_p
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

            class KBDLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [
                    ("vkCode", wintypes.DWORD),
                    ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_void_p),
                ]

            callback_type = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM,
            )

            def hook_proc(code, message, data_ptr):
                if code == HC_ACTION and not stop_event.is_set():
                    data = ctypes.cast(
                        data_ptr, ctypes.POINTER(KBDLLHOOKSTRUCT),
                    ).contents
                    is_down = message in (WM_KEYDOWN, WM_SYSKEYDOWN)
                    is_up = message in (WM_KEYUP, WM_SYSKEYUP)
                    if (is_down or is_up) and self._processor.process(
                        int(data.vkCode), is_down,
                        injected=bool(data.flags & LLKHF_INJECTED),
                    ):
                        return 1
                return user32.CallNextHookEx(installed_hook, code, message, data_ptr)

            callback = callback_type(hook_proc)
            with self._lock:
                if stop_event.is_set():
                    return
                self._callback = callback
                self._thread_id = int(kernel32.GetCurrentThreadId())
            installed_hook = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, callback, kernel32.GetModuleHandleW(None), 0,
            )
            if not installed_hook:
                raise ctypes.WinError()
            with self._lock:
                if stop_event.is_set():
                    return
                self._hook = installed_hook
            startup.put(True)
            message = wintypes.MSG()
            while not stop_event.is_set() and user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
        except BaseException as exc:
            if startup.empty():
                startup.put(exc)
        finally:
            if installed_hook:
                try:
                    ctypes.windll.user32.UnhookWindowsHookEx(installed_hook)
                except Exception:
                    pass
            with self._lock:
                if self._hook == installed_hook:
                    self._hook = None
                self._thread_id = 0
