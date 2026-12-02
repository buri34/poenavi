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
class WebView2ActionLaunch:
    process: object
    request_path: Path
    result_path: Path


def action_work_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())
    return base / "PoENavi" / "WebView2TradeActions"


def launch_webview2_trade_action(
    listing_id: str, league: str, payload: dict,
) -> WebView2ActionLaunch:
    """Start one user-requested action in the persistent WebView2 profile."""
    if sys.platform != "win32":
        raise OSError("WebView2 trade action is available only on Windows")
    script = poc_script_path()
    if not script.is_file():
        raise FileNotFoundError(script)
    listing_id = str(listing_id).strip()
    league = str(league).strip()
    if not listing_id or not league or not isinstance(payload, dict):
        raise ValueError("listing_id, league and payload are required")

    work_dir = action_work_dir()
    work_dir.mkdir(parents=True, exist_ok=True)
    action_id = uuid.uuid4().hex
    request_path = work_dir / f"{action_id}.request.json"
    result_path = work_dir / f"{action_id}.result.json"
    request_path.write_text(json.dumps({
        "listingId": listing_id,
        "league": league,
        "payload": payload,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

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
                "-ActionRequestPath",
                str(request_path),
            ],
            cwd=project_root(),
            creationflags=creation_flags,
            close_fds=True,
        )
    except OSError:
        request_path.unlink(missing_ok=True)
        raise
    return WebView2ActionLaunch(process, request_path, result_path)
