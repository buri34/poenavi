import json
from pathlib import Path

import pytest

from src.poetore.poe2 import webview2_login_poc


def test_webview2_poc_project_pins_windows_runtime_and_sdk():
    root = webview2_login_poc.project_root()
    project = (
        root
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "PoENaviWebView2LoginPoc.csproj"
    ).read_text(encoding="utf-8")

    assert "<TargetFramework>net8.0-windows</TargetFramework>" in project
    assert "<UseWindowsForms>true</UseWindowsForms>" in project
    assert 'Include="Microsoft.Web.WebView2" Version="1.0.4370.26"' in project


def test_webview2_poc_never_reads_or_serializes_cookie_values():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    assert 'cookie.Name.Equals("POESESSID"' in source
    assert "cookie.Value" not in source
    assert '["containsCookieValues"] = false' in source
    assert '"WebView2TradeProfile"' in source
    assert '"--browser-request"' in source
    assert "'/api/trade2/search/poe2/'" in source
    assert "'/api/trade2/fetch/'" in source
    assert "/api/trade2/whisper" not in source
    assert "hideout_token" not in source
    assert "whisper_token" not in source
    assert "DeleteAllCookies" in source
    assert "IsPasswordAutosaveEnabled = false" in source
    assert "IsGeneralAutofillEnabled = false" in source
    assert 'host.Equals("pathofexile.com"' in source
    assert 'host.EndsWith(".pathofexile.com"' in source
    assert "Opacity = 0" in source


def test_webview2_request_is_read_only_and_reveals_browser_for_login():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    assert "ExecuteReadOnlyRequestAsync" in source
    assert "cleanRows" in source
    assert "listing.fee != null" in source
    assert "RevealForLogin" in source
    assert "credentials: 'include'" in source
    assert "'X-Requested-With': 'XMLHttpRequest'} }" in source
    assert "MaxBrowserInitializationAttempts = 3" in source
    assert "WebView2の初期化を再試行しています" in source
    assert "await InitializeWebViewAsync()" in source
    assert "初期化できませんでした" in source


def test_login_operation_waits_for_explicit_confirmation_before_closing():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    keep_open = 'if (_request.Operation == "login" && automatic)'
    completion = 'if (_request.Operation is "login" or "check")'
    assert keep_open in source
    assert source.index(keep_open) < source.index(completion)
    assert "ログイン状態を確認」を押してください" in source


def test_webview2_poc_runner_builds_local_copy_and_hash_checks_source():
    runner = (
        webview2_login_poc.project_root()
        / "scripts"
        / "run_webview2_login_poc.ps1"
    ).read_text(encoding="utf-8")

    assert "$env:TEMP" in runner
    assert "Copy-Item" in runner
    assert "Get-FileHash -Algorithm SHA256" in runner
    assert "$dotnetPath publish" in runner
    assert "--self-contained false" in runner
    assert "poenavi-webview2-login-result.json" in runner


def test_webview2_poc_runner_finds_dotnet_outside_inherited_path_and_reports_failures():
    runner = (
        webview2_login_poc.project_root()
        / "scripts"
        / "run_webview2_login_poc.ps1"
    ).read_text(encoding="utf-8-sig")

    assert 'Join-Path $env:ProgramFiles "dotnet\\dotnet.exe"' in runner
    assert 'Join-Path $env:LOCALAPPDATA "Microsoft\\dotnet\\dotnet.exe"' in runner
    assert '"HKLM:\\SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\$runtimeGuid"' in runner
    assert "function Write-FailureResult" in runner
    assert '-Status "prerequisite_error"' in runner
    assert '-Status "launcher_error"' in runner
    assert 'containsCookieValues = $false' in runner


def test_webview2_poc_runner_waits_for_gui_and_reports_result():
    runner = (
        webview2_login_poc.project_root()
        / "scripts"
        / "run_webview2_login_poc.ps1"
    ).read_text(encoding="utf-8")

    assert "Start-Process" in runner
    assert "-Wait" in runner
    assert "-PassThru" in runner
    assert "& $helper --result" not in runner
    assert "Get-Content -LiteralPath $ResultPath -Raw" in runner
    assert "BrowserRequestPath" in runner


def test_webview2_poc_launcher_rejects_non_windows(monkeypatch):
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "darwin")

    assert not webview2_login_poc.is_webview2_login_poc_available()
    with pytest.raises(OSError, match="only on Windows"):
        webview2_login_poc.launch_webview2_login_poc()


def test_webview2_poc_launcher_uses_powershell_on_windows(monkeypatch, tmp_path):
    script = tmp_path / "run.ps1"
    script.write_text("Write-Host ok", encoding="utf-8")
    calls = []
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "win32")
    monkeypatch.setattr(webview2_login_poc, "poc_script_path", lambda: script)
    monkeypatch.setattr(webview2_login_poc, "project_root", lambda: Path(tmp_path))
    monkeypatch.setattr(
        webview2_login_poc.subprocess,
        "Popen",
        lambda *args, **kwargs: calls.append((args, kwargs)) or object(),
    )

    webview2_login_poc.launch_webview2_login_poc()

    command = calls[0][0][0]
    assert command[:4] == [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
    ]
    assert command[-1] == str(script)
    assert calls[0][1]["cwd"] == Path(tmp_path)


def test_webview2_browser_request_writes_allowlisted_search_and_launches_hidden(
    monkeypatch, tmp_path,
):
    script = tmp_path / "run.ps1"
    script.write_text("Write-Host ok", encoding="utf-8")
    calls = []
    process = object()
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "win32")
    monkeypatch.setattr(webview2_login_poc, "poc_script_path", lambda: script)
    monkeypatch.setattr(webview2_login_poc, "project_root", lambda: Path(tmp_path))
    monkeypatch.setattr(webview2_login_poc, "browser_work_dir", lambda: tmp_path)
    monkeypatch.setattr(
        webview2_login_poc.subprocess,
        "Popen",
        lambda *args, **kwargs: calls.append((args, kwargs)) or process,
    )

    launch = webview2_login_poc.launch_webview2_browser_request(
        "search", league="Standard",
        payload={"query": {"status": {"option": "securable"}}},
    )

    request = json.loads(launch.request_path.read_text(encoding="utf-8"))
    assert request == {
        "operation": "search",
        "limit": 10,
        "league": "Standard",
        "payload": {"query": {"status": {"option": "securable"}}},
    }
    command = calls[0][0][0]
    assert "-BrowserRequestPath" in command
    assert str(launch.request_path) in command
    assert str(launch.result_path) in command
    assert launch.process is process


def test_webview2_browser_request_rejects_state_changing_operation(monkeypatch):
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "win32")

    with pytest.raises(ValueError, match="unsupported"):
        webview2_login_poc.launch_webview2_browser_request("whisper")
