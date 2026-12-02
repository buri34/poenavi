from pathlib import Path
import json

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
    assert "containsCookieValues = false" in source
    assert '"※ Cookie値は含まれていません"' in source
    assert '"WebView2TradeProfile"' in source
    assert '"--action-request"' in source
    assert "'/api/trade2/search/poe2/'" in source
    assert "'/api/trade2/fetch/'" in source
    assert "fetch('/api/trade2/whisper'" in source
    assert "Opacity = 0" in source


def test_webview2_action_keeps_final_recovery_hidden_before_revealing_browser():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    assert "MaxBrowserRecoveryAttempts = 2" in source
    assert "RecoverNavigationAsync()" in source
    assert "_cookieRecoveryAttempts < MaxBrowserRecoveryAttempts" in source
    assert '"navigation", eventArgs.WebErrorStatus.ToString()' in source
    assert "RecoverHiddenOrRevealBrowserAsync(" in source
    recovery_method = source.split(
        "private async Task RecoverHiddenOrRevealBrowserAsync", 1
    )[1].split("private void RevealForLogin", 1)[0]
    assert "_finalHiddenRecoveryNavigationAttempted" in recovery_method
    assert recovery_method.index("NavigateTradeHome();") < recovery_method.index(
        "RevealForLogin();"
    )
    assert "return;" in recovery_method[
        recovery_method.index("NavigateTradeHome();") : recovery_method.index(
            "RevealForLogin();"
        )
    ]
    assert "画面が更新されない場合は「ページ更新」を押してください" in source
    assert 'FinishBrowserError("cookie_check"' not in source
    assert "browserFailureKind" in source
    assert "browserErrorType" in source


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
    assert "ActionRequestPath" in runner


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


def test_webview2_trade_action_writes_request_and_launches_hidden(
    monkeypatch, tmp_path,
):
    script = tmp_path / "run.ps1"
    script.write_text("Write-Host ok", encoding="utf-8")
    calls = []
    process = object()
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "win32")
    monkeypatch.setattr(webview2_login_poc, "poc_script_path", lambda: script)
    monkeypatch.setattr(webview2_login_poc, "project_root", lambda: Path(tmp_path))
    monkeypatch.setattr(webview2_login_poc, "action_work_dir", lambda: tmp_path)
    monkeypatch.setattr(
        webview2_login_poc.subprocess,
        "Popen",
        lambda *args, **kwargs: calls.append((args, kwargs)) or process,
    )

    launch = webview2_login_poc.launch_webview2_trade_action(
        "listing-id", "Standard", {"query": {"status": {"option": "securable"}}},
    )

    request = json.loads(launch.request_path.read_text(encoding="utf-8"))
    assert request == {
        "listingId": "listing-id",
        "league": "Standard",
        "payload": {"query": {"status": {"option": "securable"}}},
    }
    command = calls[0][0][0]
    assert "-ActionRequestPath" in command
    assert str(launch.request_path) in command
    assert str(launch.result_path) in command
    assert launch.process is process
