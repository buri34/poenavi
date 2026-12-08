import sys

import pytest

from src.utils.win32_suppressed_hotkey import (
    HotkeyEventProcessor,
    VK_CONTROL,
    VK_LMENU,
    VK_MENU,
    VK_SHIFT,
    _parse_hotkey,
    Win32SuppressedHotkeyHook,
)


def test_parse_hotkey_accepts_required_modifier_and_regular_key():
    assert _parse_hotkey("Alt+D") == (frozenset({"alt"}), ord("D"))
    assert _parse_hotkey("ctrl+1") == (frozenset({"ctrl"}), ord("1"))
    assert _parse_hotkey("ctrl+F5") == (frozenset({"ctrl"}), 0x74)
    assert _parse_hotkey("alt+Space") == (frozenset({"alt"}), 0x20)
    assert _parse_hotkey("Shift+Ctrl+Alt+R") == (
        frozenset({"ctrl", "alt", "shift"}), ord("R")
    )


def test_parse_hotkey_accepts_single_key_only_when_explicitly_enabled():
    assert _parse_hotkey("D", allow_unmodified=True) == (frozenset(), ord("D"))
    assert _parse_hotkey("F5", allow_unmodified=True) == (frozenset(), 0x74)
    with pytest.raises(ValueError):
        _parse_hotkey("D")


@pytest.mark.parametrize("hotkey", ["d", "win+d", "alt+escape", "ctrl+", "ctrl+ctrl+d"])
def test_parse_hotkey_rejects_unsupported_bindings(hotkey):
    with pytest.raises(ValueError):
        _parse_hotkey(hotkey)


def test_processor_suppresses_target_only_in_allowed_context():
    allowed = {"value": False}
    events = []
    processor = HotkeyEventProcessor(
        VK_MENU, ord("D"), lambda: allowed["value"], events.append,
    )

    assert processor.process(VK_LMENU, True) is False
    assert processor.process(ord("D"), True) is False
    assert processor.process(ord("D"), False) is False

    allowed["value"] = True
    assert processor.process(ord("D"), True) is True
    assert processor.process(ord("D"), True) is True  # auto-repeat
    assert processor.process(ord("D"), False) is True
    assert processor.process(VK_LMENU, False) is False
    assert events == ["pressed", "released"]


def test_processor_suppresses_unmodified_target_without_modifier():
    events = []
    processor = HotkeyEventProcessor(
        None, ord("D"), lambda: True, events.append,
    )
    assert processor.process(ord("D"), True) is True
    assert processor.process(ord("D"), True) is True
    assert processor.process(ord("D"), False) is True
    assert events == ["pressed", "released"]


def test_processor_does_not_treat_modified_key_as_unmodified_hotkey():
    events = []
    processor = HotkeyEventProcessor(
        None, ord("D"), lambda: True, events.append,
    )
    assert processor.process(VK_CONTROL, True) is False
    assert processor.process(ord("D"), True) is False
    assert processor.process(ord("D"), False) is False
    assert processor.process(VK_CONTROL, False) is False
    assert events == []


def test_processor_requires_exact_modifier_set_for_multi_modifier_hotkey():
    events = []
    processor = HotkeyEventProcessor(
        frozenset({"ctrl", "alt", "shift"}), ord("R"),
        lambda: True, events.append,
    )
    for modifier in (VK_CONTROL, VK_MENU, VK_SHIFT):
        assert processor.process(modifier, True) is False
    assert processor.process(ord("R"), True) is True
    assert processor.process(ord("R"), False) is True
    assert events == ["pressed", "released"]


def test_processor_rejects_extra_modifier():
    events = []
    processor = HotkeyEventProcessor(
        frozenset({"ctrl", "alt"}), ord("R"), lambda: True, events.append,
    )
    for modifier in (VK_CONTROL, VK_MENU, VK_SHIFT):
        processor.process(modifier, True)
    assert processor.process(ord("R"), True) is False
    assert processor.process(ord("R"), False) is False
    assert events == []


def test_processor_recognizes_injected_modifier_from_external_software():
    events = []
    processor = HotkeyEventProcessor(
        VK_MENU, ord("D"), lambda: True, events.append,
    )
    assert processor.process(VK_MENU, True, injected=True) is False
    assert processor.process(ord("D"), True) is True
    assert processor.process(ord("D"), False) is True
    assert processor.process(VK_MENU, False, injected=True) is False
    assert events == ["pressed", "released"]


def test_processor_recognizes_fully_injected_hotkey_from_external_software():
    events = []
    processor = HotkeyEventProcessor(
        VK_MENU, ord("D"), lambda: True, events.append,
    )
    assert processor.process(VK_MENU, True, injected=True) is False
    assert processor.process(ord("D"), True, injected=True) is True
    assert processor.process(ord("D"), False, injected=True) is True
    assert processor.process(VK_MENU, False, injected=True) is False
    assert events == ["pressed", "released"]


def test_processor_leaves_internal_input_unsuppressed_when_callback_rejects_it():
    events = []
    processor = HotkeyEventProcessor(
        VK_CONTROL, ord("C"), lambda: False, events.append,
    )
    assert processor.process(VK_CONTROL, True, injected=True) is False
    assert processor.process(ord("C"), True, injected=True) is False
    assert processor.process(ord("C"), False, injected=True) is False
    assert processor.process(VK_CONTROL, False, injected=True) is False
    assert events == []


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 hook smoke test")
def test_native_hook_can_start_and_stop_on_windows():
    hook = Win32SuppressedHotkeyHook(
        "alt+f24", should_suppress=lambda: False, on_event=lambda _event: None,
    )
    hook.start()
    assert hook.is_running
    hook.stop()
    assert not hook.is_running


def test_native_hook_start_timeout_cancels_thread_without_orphaning_hook():
    import threading

    entered = threading.Event()
    release_worker = threading.Event()
    installed_hooks = []
    unhooked_hooks = []

    class FakeUser32:
        def SetWindowsHookExW(self, *_args):
            handle = 0x1234
            installed_hooks.append(handle)
            return handle

        def UnhookWindowsHookEx(self, handle):
            unhooked_hooks.append(handle)
            return 1

        def PostThreadMessageW(self, *_args):
            return 1

        def GetMessageW(self, *_args):
            return 0

        def TranslateMessage(self, *_args):
            return 0

        def DispatchMessageW(self, *_args):
            return 0

        def CallNextHookEx(self, *_args):
            return 0

    class FakeKernel32:
        def GetCurrentThreadId(self):
            return 4242

        def GetModuleHandleW(self, _name):
            return 0x5678

    hook = Win32SuppressedHotkeyHook(
        "alt+d", should_suppress=lambda: True, on_event=lambda _event: None,
    )

    def delayed_run(stop_event, startup):
        entered.set()
        release_worker.wait(timeout=2.0)
        # Once unblocked after timeout, hook must notice cancellation and never stay installed.
        if stop_event.is_set():
            return
        installed_hooks.append(0x9999)
        startup.put(True)

    hook._run = delayed_run

    with pytest.raises(TimeoutError):
        hook.start(timeout=0.05)

    assert entered.is_set()
    assert hook._stop_event.is_set()
    release_worker.set()
    hook.stop(timeout=1.0)
    assert not hook.is_running
    assert not hook.has_live_thread
    assert installed_hooks == []
    assert unhooked_hooks == []


def test_native_hook_unhooks_immediately_if_cancelled_during_set_windows_hook(monkeypatch):
    import ctypes
    import threading

    monkeypatch.setattr(
        ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False,
    )

    hook_installing = threading.Event()
    finish_install = threading.Event()
    unhooked = []
    get_message_called = []

    class FakeAttr:
        def __init__(self, fn):
            self._fn = fn
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self._fn(*args)

    class FakeUser32:
        def __init__(self):
            self.SetWindowsHookExW = FakeAttr(self._set_hook)
            self.CallNextHookEx = FakeAttr(lambda *_args: 0)
            self.UnhookWindowsHookEx = FakeAttr(lambda h: unhooked.append(h) or 1)
            self.PostThreadMessageW = FakeAttr(lambda *_args: 1)
            self.GetMessageW = FakeAttr(lambda *_args: get_message_called.append(True) or 0)
            self.TranslateMessage = FakeAttr(lambda *_args: 0)
            self.DispatchMessageW = FakeAttr(lambda *_args: 0)

        def _set_hook(self, *_args):
            hook_installing.set()
            finish_install.wait(timeout=2.0)
            return 0xABCD

    class FakeKernel32:
        def __init__(self):
            self.GetModuleHandleW = FakeAttr(lambda _name: 0x1111)
            self.GetCurrentThreadId = FakeAttr(lambda: 7777)

    fake_windll = type("FakeWinDLL", (), {"user32": FakeUser32(), "kernel32": FakeKernel32()})()
    monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)

    hook = Win32SuppressedHotkeyHook(
        "alt+d", should_suppress=lambda: True, on_event=lambda _event: None,
    )
    with pytest.raises(TimeoutError):
        hook.start(timeout=0.05)

    assert hook_installing.is_set()
    finish_install.set()
    hook.stop(timeout=1.0)
    assert not hook.is_running
    assert not hook.has_live_thread
    assert unhooked == [0xABCD]
    assert get_message_called == []
