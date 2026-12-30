import json

import pytest

from src.poetore.poe2 import webview2_login_poc
from src.poetore.trade import TradeSearchCancelled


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


def test_webview2_poc_keeps_cookie_value_inside_native_helper_memory():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    assert 'cookie.Name.Equals("POESESSID"' in source
    assert "?.Value" in source
    assert '["containsCookieValues"] = false' in source
    assert 'Headers.Add("Cookie", "POESESSID=" + _sessionCookieValue)' in source
    assert 'TryAddWithoutValidation("Cookie"' not in source
    assert "JsonUnmappedMemberHandling.Disallow" in source
    assert "requireRequestId: true" in source
    server_writer = source.split("private static void WriteServerMessage", 1)[1]
    server_writer = server_writer.split("protected override void Dispose", 1)[0]
    assert "_sessionCookieValue" not in server_writer
    assert '"WebView2TradeProfile"' in source
    assert '"--browser-request"' in source
    assert '"/api/trade2/search/poe2/"' in source
    assert '"/api/trade2/fetch/"' in source
    assert "/api/trade2/whisper" not in source
    assert "hideout_token" not in source
    assert "whisper_token" not in source
    assert "DeleteAllCookies" in source
    assert "IsPasswordAutosaveEnabled = false" in source
    assert "IsGeneralAutofillEnabled = false" in source
    assert 'host.Equals("pathofexile.com"' in source
    assert 'host.EndsWith(".pathofexile.com"' in source
    assert "Opacity = 0" in source


def test_resident_helper_never_activates_its_hidden_window():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    assert "protected override bool ShowWithoutActivation => _serverMode;" in source
    assert "WS_EX_NOACTIVATE" in source
    assert "WS_EX_TOOLWINDOW" in source


def test_native_http_request_is_read_only_strict_and_reveals_browser_for_login():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    assert "ExecuteReadOnlyRequestAsync" in source
    assert "SanitizeRows" in source
    assert "RevealForLogin" in source
    assert "AllowAutoRedirect = false" in source
    assert "UseCookies = false" in source
    assert "IsAllowedTradeUri" in source
    assert 'uri.Host.Equals("www.pathofexile.com"' in source
    assert 'LocalizedTradeOrigin = "https://jp.pathofexile.com"' in source
    assert 'LocalizedTradeOrigin + "/api/trade2/fetch/"' in source
    assert 'uri.Host.Equals("jp.pathofexile.com"' in source
    assert "ExecuteScriptAsync" not in source
    assert "MaxBrowserInitializationAttempts = 3" in source
    assert "WebView2の初期化を再試行しています" in source
    assert "await InitializeWebViewAsync()" in source
    assert "初期化できませんでした" in source
    assert "SendTradeRequestAsync" in source
    assert "catch (HttpRequestException) when (attempt == 0)" in source
    assert "catch (TaskCanceledException)" not in source
    assert 'rateLimits["search"] = RateLimitSnapshot(response)' in source
    assert '["fetch"] = RateLimitSnapshot(response)' in source
    for header in (
        "X-Rate-Limit-Policy", "X-Rate-Limit-Rules",
        "X-Rate-Limit-Account", "X-Rate-Limit-Account-State",
        "X-Rate-Limit-Ip", "X-Rate-Limit-Ip-State",
    ):
        assert header in source


def test_empty_authenticated_fetch_returns_complete_success_envelope():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    empty_result = source.split("if (ids.Length == 0)", 1)[1].split(
        "var uri = new Uri", 1,
    )[0]
    assert '["status"] = "success"' in empty_result
    assert '["rows"] = Array.Empty<object>()' in empty_result
    assert '["rateLimit"] = ""' in empty_result
    assert '["retryAfter"] = ""' in empty_result


def test_authenticated_fetch_sanitizer_keeps_item_display_fields_without_secrets():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")
    sanitizer = source.split("private static object[] SanitizeRows", 1)[1].split(
        "private static string GetString", 1,
    )[0]

    for field in (
        "typeLine", "frameType", "icon", "properties", "requirements",
        "sockets", "enchantMods", "implicitMods", "explicitMods",
        "craftedMods", "fracturedMods", "veiledMods", "runeMods",
        "desecratedMods", "sanctifiedMods", "mutatedMods",
        "corrupted", "mirrored", "split", "identified", "synthesised",
        "foilVariation",
    ):
        assert f'item, "{field}"' in sanitizer
    assert "POESESSID" not in sanitizer
    assert "hideout_token" not in sanitizer
    assert "whisper_token" not in sanitizer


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


def test_login_window_emphasizes_guidance_without_redundant_home_button():
    source = (
        webview2_login_poc.project_root()
        / "tools"
        / "PoENaviWebView2LoginPoc"
        / "Program.cs"
    ).read_text(encoding="utf-8")

    assert 'var loginGuide = new Label' in source
    assert 'ForeColor = Color.RoyalBlue' in source
    assert 'Font = new Font(SystemFonts.MessageBoxFont!.FontFamily, 11F, FontStyle.Bold)' in source
    assert 'Text = "PoE公式へログイン後、「ログイン状態を確認」を押してください。"' in source
    assert 'Text = "PoE公式へ戻る"' not in source


def test_webview2_trade_helper_is_prebuilt_once_and_reused_by_source_hash():
    builder = (
        webview2_login_poc.project_root()
        / "scripts"
        / "build_webview2_trade_helper.ps1"
    ).read_text(encoding="utf-8")

    assert "Get-FileHash -Algorithm SHA256" in builder
    assert "build_webview2_trade_helper.ps1" in builder
    assert 'Join-Path $output "source.sha256"' in builder
    assert "dotnetPath publish" in builder
    assert "--self-contained true" in builder
    assert "-p:PublishSingleFile=true" in builder
    assert "-p:IncludeNativeLibrariesForSelfExtract=true" in builder
    assert "-p:DebugType=None" in builder
    assert "-p:DebugSymbols=false" in builder
    assert "WebView2 trade helper is up to date" in builder


def test_authenticated_runtime_never_builds_or_launches_through_powershell():
    bridge = (
        webview2_login_poc.project_root()
        / "src"
        / "poetore"
        / "poe2"
        / "webview2_login_poc.py"
    ).read_text(encoding="utf-8")

    assert "dotnet" not in bridge.casefold()
    assert "powershell.exe" not in bridge.casefold()
    assert 'str(helper), "--server"' in bridge
    assert '"--browser-request"' in bridge


def test_dev_run_prebuilds_helper_before_python_and_reuses_explicit_path():
    batch = (
        webview2_login_poc.project_root() / "run_dev.bat"
    ).read_text(encoding="utf-8")

    build = "build_webview2_trade_helper.ps1"
    launch = '"%POENAVI_DEV_PYTHON%" -B main.py'
    assert build in batch
    assert batch.index(build) < batch.index(launch)
    assert "POENAVI_WEBVIEW2_HELPER" in batch


def test_packaged_webview2_helper_path_uses_installed_helper_pack(
    monkeypatch, tmp_path,
):
    helper = (
        tmp_path / "tools" / "PoENaviWebView2LoginPoc"
        / "PoENaviWebView2LoginPoc.exe"
    )
    helper.parent.mkdir(parents=True)
    helper.write_bytes(b"helper")
    monkeypatch.delenv("POENAVI_WEBVIEW2_HELPER", raising=False)
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.installed_helper_path",
        lambda: helper,
    )

    assert webview2_login_poc.webview2_helper_path() == helper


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
    assert "[switch]$Server" in runner
    assert '$helperDll = Join-Path $output "PoENaviWebView2LoginPoc.dll"' in runner
    assert "& $dotnetPath $helperDll --server" in runner
    assert "& $helper --server" not in runner
    assert "-and -not $Server" in runner


class _ResidentInput:
    def __init__(self, process, responses):
        self.process = process
        self.responses = responses
        self.requests = []

    def write(self, value):
        request = json.loads(value)
        self.requests.append(request)
        if request.get("operation") != "shutdown":
            self.responses.put({
                "requestId": request["requestId"],
                "status": "success",
                "containsCookieValues": False,
            })

    def flush(self):
        return None


class _ResidentProcess:
    def __init__(self, responses):
        self.stdin = _ResidentInput(self, responses)
        self.terminated = False

    def poll(self):
        return None if not self.terminated else 0

    def wait(self, timeout=None):
        self.terminated = True
        return 0

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.terminated = True


def test_resident_client_reuses_one_process_and_never_sends_cookie(monkeypatch):
    responses = webview2_login_poc.queue.Queue()
    process = _ResidentProcess(responses)
    client = webview2_login_poc.WebView2ResidentClient()
    client._process = process
    client._responses = responses

    first = client.request(
        "search", league="Standard", payload={"query": {}},
    )
    second = client.request(
        "fetch", queryId="query-id", resultIds=["listing-id"],
    )

    assert first["status"] == second["status"] == "success"
    assert [request["operation"] for request in process.stdin.requests] == [
        "search", "fetch",
    ]
    assert all("cookie" not in json.dumps(request).casefold()
               for request in process.stdin.requests)
    assert client._process is process
    client.close()


def test_resident_client_cancellation_stops_process_and_clears_reference():
    responses = webview2_login_poc.queue.Queue()
    process = _ResidentProcess(responses)
    client = webview2_login_poc.WebView2ResidentClient()
    client._process = process
    client._responses = responses

    with pytest.raises(TradeSearchCancelled):
        client.request(
            "search", league="Standard", payload={"query": {}},
            cancelled=lambda: True,
        )

    assert process.terminated
    assert client._process is None


def test_authenticated_resident_prewarm_reuses_ready_helper_and_restarts_after_close(
    monkeypatch,
):
    class _Client:
        def __init__(self):
            self.is_ready = False
            self.requests = []

        def request(self, operation, **values):
            self.requests.append((operation, values))
            self.is_ready = True
            return {"status": "logged_in"}

        def close(self):
            self.is_ready = False

    client = _Client()

    class _ImmediateThread:
        def __init__(self, *, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(webview2_login_poc, "is_webview2_login_poc_available", lambda: True)
    monkeypatch.setattr(webview2_login_poc, "_resident_prewarm_in_progress", False)
    monkeypatch.setattr(webview2_login_poc, "_resident_client", client)
    monkeypatch.setattr(webview2_login_poc.threading, "Thread", _ImmediateThread)

    assert webview2_login_poc.start_webview2_resident_prewarm()
    assert not webview2_login_poc.start_webview2_resident_prewarm()
    client.close()
    assert webview2_login_poc.start_webview2_resident_prewarm()
    assert client.requests == [
        ("check", {"timeout_seconds": 180}),
        ("check", {"timeout_seconds": 180}),
    ]


def test_authenticated_resident_prewarm_does_not_start_twice_concurrently(
    monkeypatch,
):
    threads = []

    class _Client:
        is_ready = False

        def request(self, *_args, **_kwargs):
            raise AssertionError("deferred prewarm must not run during this test")

    class _DeferredThread:
        def __init__(self, *, target, **_kwargs):
            self.target = target

        def start(self):
            threads.append(self)

    monkeypatch.setattr(webview2_login_poc, "is_webview2_login_poc_available", lambda: True)
    monkeypatch.setattr(webview2_login_poc, "_resident_prewarm_in_progress", False)
    monkeypatch.setattr(webview2_login_poc, "_resident_client", _Client())
    monkeypatch.setattr(webview2_login_poc.threading, "Thread", _DeferredThread)

    assert webview2_login_poc.start_webview2_resident_prewarm()
    assert not webview2_login_poc.start_webview2_resident_prewarm()
    assert len(threads) == 1


@pytest.mark.parametrize("operation", ["login", "check", "clear"])
def test_resident_request_rejects_unknown_fields_before_ipc(operation):
    with pytest.raises(ValueError, match="field"):
        webview2_login_poc._validated_browser_request(
            operation, {"cookie": "must-not-cross-ipc"},
        )


@pytest.mark.parametrize("limit", [0, 11])
def test_resident_request_rejects_out_of_range_limit(limit):
    with pytest.raises(ValueError, match="between 1 and 10"):
        webview2_login_poc._validated_browser_request(
            "search", {"league": "Standard", "payload": {}, "limit": limit},
        )


def test_webview2_poc_launcher_rejects_non_windows(monkeypatch):
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "darwin")

    assert not webview2_login_poc.is_webview2_login_poc_available()
    with pytest.raises(OSError, match="only on Windows"):
        webview2_login_poc.launch_webview2_login_poc()


def test_webview2_poc_launcher_uses_prebuilt_helper_on_windows(monkeypatch, tmp_path):
    helper = tmp_path / "PoENaviWebView2LoginPoc.exe"
    helper.write_bytes(b"helper")
    calls = []
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "win32")
    monkeypatch.setattr(webview2_login_poc, "webview2_helper_path", lambda: helper)
    monkeypatch.setattr(
        webview2_login_poc.subprocess,
        "Popen",
        lambda *args, **kwargs: calls.append((args, kwargs)) or object(),
    )

    webview2_login_poc.launch_webview2_login_poc()

    command = calls[0][0][0]
    assert command == [str(helper)]
    assert calls[0][1]["cwd"] == helper.parent


def test_webview2_browser_request_writes_allowlisted_search_and_launches_hidden(
    monkeypatch, tmp_path,
):
    helper = tmp_path / "PoENaviWebView2LoginPoc.exe"
    helper.write_bytes(b"helper")
    calls = []
    process = object()
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "win32")
    monkeypatch.setattr(webview2_login_poc, "webview2_helper_path", lambda: helper)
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
    assert command[0] == str(helper)
    assert "--browser-request" in command
    assert "powershell.exe" not in command
    assert str(launch.request_path) in command
    assert str(launch.result_path) in command
    assert launch.process is process


def test_webview2_browser_request_rejects_state_changing_operation(monkeypatch):
    monkeypatch.setattr(webview2_login_poc.sys, "platform", "win32")

    with pytest.raises(ValueError, match="unsupported"):
        webview2_login_poc.launch_webview2_browser_request("whisper")


def test_resident_search_preserves_non_ascii_item_names():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1]
        / "tools" / "PoENaviWebView2LoginPoc" / "Program.cs"
    ).read_text(encoding="utf-8")
    assert "new StreamReader(Console.OpenStandardInput(), Encoding.UTF8)" in source
    assert "await input.ReadLineAsync()" in source

    responses = webview2_login_poc.queue.Queue()
    process = _ResidentProcess(responses)
    written = []
    original_write = process.stdin.write

    def record_write(line):
        written.append(line.encode("utf-8"))
        return original_write(line)

    process.stdin.write = record_write
    client = webview2_login_poc.WebView2ResidentClient()
    client._process = process
    client._responses = responses
    payload = {"query": {"name": "Mjölner", "type": "Torment Club"}}
    try:
        result = client.request("search", league="Standard", payload=payload)
        assert result["status"] == "success"
        wire = written[0]
        assert b"Mj\xc3\xb6lner" in wire
        assert json.loads(wire.decode("utf-8"))["payload"] == payload
    finally:
        client.close()
