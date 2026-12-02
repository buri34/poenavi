"""Launch the Windows-only WebView2 login proof of concept."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def poc_script_path() -> Path:
    return project_root() / "scripts" / "run_webview2_login_poc.ps1"


def is_webview2_login_poc_available() -> bool:
    return sys.platform == "win32" and poc_script_path().is_file()


def launch_webview2_login_poc():
    """Open the source-built PoC in a new PowerShell console on Windows."""
    if sys.platform != "win32":
        raise OSError("WebView2 login PoC is available only on Windows")
    script = poc_script_path()
    if not script.is_file():
        raise FileNotFoundError(script)
    creation_flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    return subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
        ],
        cwd=project_root(),
        creationflags=creation_flags,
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


def launch_webview2_browser_request(
    operation: str, **values,
) -> WebView2BrowserLaunch:
    """Run one allowlisted read-only/auth-management WebView2 request."""
    if sys.platform != "win32":
        raise OSError("WebView2 authenticated search is available only on Windows")
    script = poc_script_path()
    if not script.is_file():
        raise FileNotFoundError(script)
    operation = str(operation).strip().casefold()
    if operation not in {"login", "check", "clear", "search", "fetch"}:
        raise ValueError("unsupported WebView2 browser request")
    request = {"operation": operation, "limit": int(values.pop("limit", 10)), **values}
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
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-ResultPath",
                str(result_path),
                "-BrowserRequestPath",
                str(request_path),
            ],
            cwd=project_root(),
            creationflags=creation_flags,
            close_fds=True,
        )
    except OSError:
        request_path.unlink(missing_ok=True)
        raise
    return WebView2BrowserLaunch(process, request_path, result_path)
