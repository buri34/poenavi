"""Launch the Windows-only WebView2 login proof of concept."""

from __future__ import annotations

import subprocess
import sys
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
