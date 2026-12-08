"""Launch the Windows-only WebView2 login proof of concept."""

from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def webview2_helper_path() -> Path:
    configured = os.environ.get("POENAVI_WEBVIEW2_HELPER")
    candidates = []
    if configured:
        candidates.append(Path(configured))
    from .webview2_helper_pack import installed_helper_path

    installed = installed_helper_path()
    if installed is not None:
        candidates.append(installed)
    candidates.append(
        project_root() / "build" / "webview2-trade-helper"
        / "PoENaviWebView2LoginPoc.exe"
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0] if candidates else Path("PoENaviWebView2LoginPoc.exe")


def is_webview2_login_poc_available() -> bool:
    return sys.platform == "win32" and webview2_helper_path().is_file()


def launch_webview2_login_poc():
    """Open the prebuilt WebView2 helper on Windows."""
    if sys.platform != "win32":
        raise OSError("WebView2 login PoC is available only on Windows")
    helper = webview2_helper_path()
    if not helper.is_file():
        raise FileNotFoundError(helper)
    return subprocess.Popen(
        [str(helper)],
        cwd=helper.parent,
        close_fds=True,
    )


@dataclass(frozen=True)
class WebView2BrowserLaunch:
    process: object
    request_path: Path
    result_path: Path


def browser_work_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())
    return base / "PoENavi" / "WebView2TradeRequests"


def _validated_browser_request(operation: str, values: dict) -> dict:
    operation = str(operation).strip().casefold()
    if operation not in {"login", "check", "clear", "search", "fetch"}:
        raise ValueError("unsupported WebView2 browser request")
    allowed_values = {
        "login": {"limit"},
        "check": {"limit"},
        "clear": {"limit"},
        "search": {"league", "payload", "limit"},
        "fetch": {"queryId", "resultIds", "limit"},
    }[operation]
    unknown_values = set(values) - allowed_values
    if unknown_values:
        raise ValueError("unsupported WebView2 browser request field")
    request = {
        "operation": operation,
        "limit": int(values.get("limit", 10)),
        **{key: value for key, value in values.items() if key != "limit"},
    }
    if request["limit"] not in range(1, 11):
        raise ValueError("result limit must be between 1 and 10")
    if operation == "search" and (
        not str(request.get("league", "")).strip()
        or not isinstance(request.get("payload"), dict)
    ):
        raise ValueError("league and payload are required for search")
    if operation == "fetch" and (
        not str(request.get("queryId", "")).strip()
        or not isinstance(request.get("resultIds"), list)
    ):
        raise ValueError("queryId and resultIds are required for fetch")
    return request


def launch_webview2_browser_request(
    operation: str, **values,
) -> WebView2BrowserLaunch:
    """Run one allowlisted read-only/auth-management WebView2 request."""
    if sys.platform != "win32":
        raise OSError("WebView2 authenticated search is available only on Windows")
    request = _validated_browser_request(operation, values)
    helper = webview2_helper_path()
    if not helper.is_file():
        raise FileNotFoundError(helper)
    close_webview2_resident()

    work_dir = browser_work_dir()
    work_dir.mkdir(parents=True, exist_ok=True)
    action_id = uuid.uuid4().hex
    request_path = work_dir / f"{action_id}.request.json"
    result_path = work_dir / f"{action_id}.result.json"
    request_path.write_text(
        json.dumps(request, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        process = subprocess.Popen(
            [
                str(helper),
                "--result",
                str(result_path),
                "--browser-request",
                str(request_path),
            ],
            cwd=helper.parent,
            creationflags=creation_flags,
            close_fds=True,
        )
    except OSError:
        request_path.unlink(missing_ok=True)
        raise
    return WebView2BrowserLaunch(process, request_path, result_path)


class WebView2ResidentClient:
    """Reuse one C# WebView2/native HTTP process without exposing cookie values."""

    def __init__(self, *, process_factory=subprocess.Popen, startup_timeout: float = 180):
        self._process_factory = process_factory
        self._startup_timeout = float(startup_timeout)
        self._operation_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._process = None
        self._responses = queue.Queue()
        self._stderr_tail = deque(maxlen=20)

    @property
    def is_ready(self) -> bool:
        with self._state_lock:
            return self._process is not None and self._process.poll() is None

    @staticmethod
    def _read_stdout(process, responses) -> None:
        try:
            while True:
                line = process.stdout.readline()
                if not line:
                    break
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(message, dict):
                    responses.put(message)
        finally:
            responses.put(None)

    @staticmethod
    def _read_stderr(process, stderr_tail) -> None:
        try:
            while True:
                line = process.stderr.readline()
                if not line:
                    break
                stderr_tail.append(line.strip())
        except Exception:  # noqa: BLE001 - diagnostic stream only
            return

    def _next_message(self, timeout: float):
        try:
            message = self._responses.get(timeout=timeout)
        except queue.Empty:
            return None
        if message is None:
            details = "\n".join(self._stderr_tail).strip()
            raise RuntimeError(details or "認証済み価格検索ヘルパーが終了しました。")
        return message

    def _start_if_needed(self) -> None:
        if self.is_ready:
            return
        self.close()
        if sys.platform != "win32":
            raise OSError("WebView2 authenticated search is available only on Windows")
        helper = webview2_helper_path()
        if not helper.is_file():
            raise FileNotFoundError(helper)
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = self._process_factory(
            [str(helper), "--server"],
            cwd=helper.parent,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creation_flags,
            close_fds=True,
        )
        responses = queue.Queue()
        stderr_tail = deque(maxlen=20)
        with self._state_lock:
            self._process = process
            self._responses = responses
            self._stderr_tail = stderr_tail
        threading.Thread(
            target=self._read_stdout,
            args=(process, responses),
            name="webview2-trade-stdout",
            daemon=True,
        ).start()
        threading.Thread(
            target=self._read_stderr,
            args=(process, stderr_tail),
            name="webview2-trade-stderr",
            daemon=True,
        ).start()
        deadline = time.monotonic() + self._startup_timeout
        try:
            while time.monotonic() < deadline:
                message = self._next_message(0.05)
                if message is None:
                    continue
                if message.get("eventName") != "ready" or not message.get("ok"):
                    error_type = str(message.get("errorType") or "StartupError")
                    raise RuntimeError(f"認証済み価格検索ヘルパーを起動できません: {error_type}")
                return
            raise TimeoutError("認証済み価格検索ヘルパーの起動がタイムアウトしました。")
        except Exception:
            self.close()
            raise

    def request(
        self,
        operation: str,
        *,
        cancelled: Callable[[], bool] | None = None,
        timeout_seconds: float = 600,
        **values,
    ) -> dict:
        request = _validated_browser_request(operation, values)
        with self._operation_lock:
            self._start_if_needed()
            with self._state_lock:
                process = self._process
            if process is None or process.stdin is None:
                raise RuntimeError("認証済み価格検索ヘルパーが起動していません。")
            request_id = uuid.uuid4().hex
            request["requestId"] = request_id
            process.stdin.write(
                json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
            process.stdin.flush()
            deadline = time.monotonic() + max(1.0, float(timeout_seconds))
            while time.monotonic() < deadline:
                if cancelled is not None and cancelled():
                    self.close(force=True)
                    from src.poetore.trade import TradeSearchCancelled
                    raise TradeSearchCancelled
                message = self._next_message(0.05)
                if message is None:
                    continue
                if message.get("requestId") == request_id and message.get("status"):
                    return message
            self.close(force=True)
            raise TimeoutError("認証済み価格検索がタイムアウトしました。")

    def close(self, *, force: bool = False) -> None:
        with self._state_lock:
            process = self._process
            self._process = None
        if process is None:
            return
        try:
            if force:
                self._terminate_process_tree(process)
            elif process.poll() is None and process.stdin is not None:
                process.stdin.write(json.dumps({
                    "operation": "shutdown", "limit": 10,
                }) + "\n")
                process.stdin.flush()
                process.wait(timeout=3)
        except Exception:  # noqa: BLE001 - forced local process cleanup
            self._terminate_process_tree(process)
        finally:
            for stream_name in ("stdin", "stdout", "stderr"):
                stream = getattr(process, stream_name, None)
                try:
                    if stream is not None:
                        stream.close()
                except (AttributeError, OSError, ValueError):
                    pass

    @staticmethod
    def _terminate_process_tree(process) -> None:
        if sys.platform == "win32" and isinstance(getattr(process, "pid", None), int):
            try:
                completed = subprocess.run(
                    ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                    check=False,
                    capture_output=True,
                    timeout=5,
                )
                if completed.returncode == 0 or process.poll() is not None:
                    return
            except (OSError, subprocess.SubprocessError):
                pass
        try:
            process.terminate()
            process.wait(timeout=2)
        except Exception:  # noqa: BLE001 - final best-effort cleanup
            try:
                process.kill()
            except Exception:  # noqa: BLE001, S110 - final best-effort cleanup
                pass


_resident_client = WebView2ResidentClient()
_resident_prewarm_lock = threading.Lock()
_resident_prewarm_in_progress = False


def run_resident_browser_request(operation: str, **values) -> dict:
    return _resident_client.request(operation, **values)


def close_webview2_resident() -> None:
    _resident_client.close()


def start_webview2_resident_prewarm() -> bool:
    """Start the opted-in Windows helper unless it is ready or already starting."""
    global _resident_prewarm_in_progress
    if not is_webview2_login_poc_available():
        return False
    with _resident_prewarm_lock:
        if _resident_client.is_ready or _resident_prewarm_in_progress:
            return False
        _resident_prewarm_in_progress = True

    def prewarm() -> None:
        global _resident_prewarm_in_progress
        try:
            _resident_client.request("check", timeout_seconds=180)
        except Exception:  # noqa: BLE001 - foreground request reports actionable errors
            close_webview2_resident()
        finally:
            with _resident_prewarm_lock:
                _resident_prewarm_in_progress = False

    thread = threading.Thread(
        target=prewarm,
        name="webview2-trade-prewarm",
        daemon=True,
    )
    try:
        thread.start()
    except RuntimeError:
        with _resident_prewarm_lock:
            _resident_prewarm_in_progress = False
        return False
    return True


atexit.register(close_webview2_resident)
