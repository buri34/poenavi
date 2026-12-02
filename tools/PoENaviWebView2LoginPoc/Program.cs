using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace PoENavi.WebView2LoginPoc;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        var options = OptionsFrom(args);
        Application.Run(new LoginForm(options.ResultPath, options.ActionRequest));
    }

    private static AppOptions OptionsFrom(string[] args)
    {
        string? resultPath = null;
        string? actionRequestPath = null;
        for (var index = 0; index + 1 < args.Length; index++)
        {
            if (args[index] == "--result")
                resultPath = Path.GetFullPath(args[index + 1]);
            else if (args[index] == "--action-request")
                actionRequestPath = Path.GetFullPath(args[index + 1]);
        }

        resultPath ??= Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            "poenavi-webview2-login-result.json"
        );
        ActionRequest? actionRequest = null;
        if (!string.IsNullOrWhiteSpace(actionRequestPath))
        {
            var json = File.ReadAllText(actionRequestPath, Encoding.UTF8);
            actionRequest = JsonSerializer.Deserialize<ActionRequest>(json)
                ?? throw new InvalidDataException("Action request is empty");
            actionRequest.Validate();
        }
        return new AppOptions(resultPath, actionRequest);
    }
}

internal sealed record AppOptions(string ResultPath, ActionRequest? ActionRequest);

internal sealed record ActionRequest(
    [property: JsonPropertyName("listingId")] string ListingId,
    [property: JsonPropertyName("league")] string League,
    [property: JsonPropertyName("payload")] JsonElement Payload
)
{
    internal void Validate()
    {
        if (string.IsNullOrWhiteSpace(ListingId) || string.IsNullOrWhiteSpace(League))
            throw new InvalidDataException("Action request identity is missing");
        if (Payload.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("Action request payload must be an object");
    }
}

internal sealed class LoginForm : Form
{
    private const string TradeHome = "https://www.pathofexile.com/trade2";
    private const int MaxBrowserRecoveryAttempts = 2;

    private readonly string _resultPath;
    private readonly ActionRequest? _actionRequest;
    private readonly WebView2 _webView = new() { Dock = DockStyle.Fill };
    private readonly Label _address = new()
    {
        AutoEllipsis = true,
        Dock = DockStyle.Fill,
        TextAlign = ContentAlignment.MiddleLeft,
    };
    private readonly Label _status = new()
    {
        AutoEllipsis = true,
        Dock = DockStyle.Fill,
        Text = "WebView2を準備しています…",
        TextAlign = ContentAlignment.MiddleLeft,
    };
    private readonly Button _checkButton = new()
    {
        AutoSize = true,
        Text = "ログイン状態を確認",
    };
    private readonly Button _copyButton = new()
    {
        AutoSize = true,
        Text = "状況をコピー",
    };

    private string _currentHost = "不明";
    private string _runtimeVersion = "不明";
    private string _lastStatus = "starting";
    private bool _hasPoeSession;
    private bool _actionStarted;
    private bool _finalResultSaved;
    private bool _navigationRecoveryPending;
    private bool _cookieCheckInProgress;
    private bool _finalHiddenRecoveryNavigationAttempted;
    private int _navigationRecoveryAttempts;
    private int _cookieRecoveryAttempts;
    private string _browserFailureKind = "unknown";
    private string _browserErrorType = "Unknown";

    internal LoginForm(string resultPath, ActionRequest? actionRequest = null)
    {
        _resultPath = resultPath;
        _actionRequest = actionRequest;
        Text = actionRequest is null
            ? "PoENavi WebView2 ログイン検証"
            : "PoENavi 隠れ家へ移動";
        MinimumSize = new Size(960, 680);
        Size = new Size(1180, 820);
        StartPosition = FormStartPosition.CenterScreen;
        if (actionRequest is not null)
        {
            Opacity = 0;
            ShowInTaskbar = false;
        }

        var root = new TableLayoutPanel
        {
            ColumnCount = 1,
            Dock = DockStyle.Fill,
            RowCount = 4,
        };
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 36));

        var controls = new FlowLayoutPanel
        {
            AutoSize = true,
            Dock = DockStyle.Fill,
            FlowDirection = FlowDirection.LeftToRight,
            Padding = new Padding(8, 6, 8, 4),
            WrapContents = false,
        };
        var explanation = new Label
        {
            AutoSize = true,
            Margin = new Padding(0, 7, 12, 0),
            Text = "PoE公式へログイン後、「ログイン状態を確認」を押してください。",
        };
        var reloadButton = new Button { AutoSize = true, Text = "ページ更新" };
        var homeButton = new Button { AutoSize = true, Text = "PoE公式へ戻る" };
        var closeButton = new Button { AutoSize = true, Text = "閉じる" };
        reloadButton.Click += (_, _) => _webView.Reload();
        homeButton.Click += (_, _) => NavigateTradeHome();
        closeButton.Click += (_, _) => Close();
        _checkButton.Click += async (_, _) => await CheckLoginAsync();
        _copyButton.Click += (_, _) => CopyDiagnostic();
        controls.Controls.Add(explanation);
        controls.Controls.Add(reloadButton);
        controls.Controls.Add(homeButton);
        controls.Controls.Add(_checkButton);
        controls.Controls.Add(_copyButton);
        controls.Controls.Add(closeButton);

        _address.Padding = new Padding(8, 0, 8, 0);
        _status.Padding = new Padding(8, 0, 8, 0);
        root.Controls.Add(controls, 0, 0);
        root.Controls.Add(_address, 0, 1);
        root.Controls.Add(_webView, 0, 2);
        root.Controls.Add(_status, 0, 3);
        Controls.Add(root);

        Shown += async (_, _) => await InitializeWebViewAsync();
        FormClosing += (_, _) =>
        {
            if (_finalResultSaved)
                return;
            if (_actionRequest is not null && _lastStatus == "browser_recovery")
            {
                SaveActionResult(JsonSerializer.SerializeToElement(new
                {
                    status = "network_error",
                    stage = "browser",
                    browserFailureKind = _browserFailureKind,
                    browserErrorType = _browserErrorType,
                }));
                return;
            }
            SaveResult(_actionRequest is null ? "closed_before_check" : "closed_before_action");
        };
    }

    private async Task InitializeWebViewAsync()
    {
        try
        {
            var userDataFolder = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "PoENavi",
                "WebView2TradeProfile"
            );
            Directory.CreateDirectory(userDataFolder);
            var environment = await CoreWebView2Environment.CreateAsync(
                userDataFolder: userDataFolder
            );
            _runtimeVersion = environment.BrowserVersionString;
            await _webView.EnsureCoreWebView2Async(environment);

            var core = _webView.CoreWebView2;
            core.Settings.AreDefaultContextMenusEnabled = true;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsStatusBarEnabled = true;
            core.NavigationStarting += (_, eventArgs) =>
            {
                _address.Text = eventArgs.Uri;
                UpdateCurrentHost(eventArgs.Uri);
                _status.Text = "ページを読み込んでいます…";
            };
            core.NavigationCompleted += async (_, eventArgs) =>
            {
                _address.Text = core.Source;
                UpdateCurrentHost(core.Source);
                if (!eventArgs.IsSuccess)
                {
                    _status.Text = $"ページ読込失敗: {eventArgs.WebErrorStatus}";
                    if (_actionRequest is null)
                        SaveResult("navigation_error", eventArgs.WebErrorStatus.ToString());
                    else if (!await RecoverNavigationAsync())
                        await RecoverHiddenOrRevealBrowserAsync(
                            "navigation", eventArgs.WebErrorStatus.ToString()
                        );
                    return;
                }

                if (_currentHost.EndsWith("pathofexile.com", StringComparison.OrdinalIgnoreCase))
                    await CheckLoginAsync(automatic: true);
                else
                {
                    RevealForLogin();
                    _status.Text = "外部ログイン画面です。ログイン操作を続けてください。";
                    if (_actionRequest is null)
                        SaveResult("external_login");
                }
            };
            core.NewWindowRequested += (_, eventArgs) =>
            {
                eventArgs.Handled = true;
                core.Navigate(eventArgs.Uri);
            };
            NavigateTradeHome();
        }
        catch (Exception exception)
        {
            _status.Text = $"WebView2を起動できませんでした: {exception.GetType().Name}";
            if (_actionRequest is null)
                SaveResult("initialization_error", exception.GetType().Name);
            else
            {
                FinishBrowserError("initialization", exception.GetType().Name);
            }
        }
    }

    private async Task<bool> RecoverNavigationAsync()
    {
        if (_actionRequest is null)
            return false;
        if (_navigationRecoveryPending)
            return true;
        if (_navigationRecoveryAttempts >= MaxBrowserRecoveryAttempts)
            return false;

        _navigationRecoveryPending = true;
        _navigationRecoveryAttempts++;
        _status.Text = $"ページ読込を再試行しています… ({_navigationRecoveryAttempts}/{MaxBrowserRecoveryAttempts})";
        await Task.Delay(500 * _navigationRecoveryAttempts);
        _navigationRecoveryPending = false;
        if (_finalResultSaved || IsDisposed)
            return true;
        NavigateTradeHome();
        return true;
    }

    private void NavigateTradeHome()
    {
        if (_webView.CoreWebView2 is null)
            return;
        _webView.CoreWebView2.Navigate(TradeHome);
    }

    private void UpdateCurrentHost(string? address)
    {
        _currentHost = Uri.TryCreate(address, UriKind.Absolute, out var uri)
            ? uri.Host
            : "不明";
    }

    private async Task CheckLoginAsync(bool automatic = false)
    {
        if (_webView.CoreWebView2 is null || _cookieCheckInProgress)
            return;

        _cookieCheckInProgress = true;
        try
        {
            var cookies = await _webView.CoreWebView2.CookieManager.GetCookiesAsync(
                "https://www.pathofexile.com/"
            );
            _hasPoeSession = cookies.Any(cookie =>
                cookie.Name.Equals("POESESSID", StringComparison.Ordinal)
            );
            if (_hasPoeSession)
            {
                _status.Text = _actionRequest is null
                    ? "PoEログインを確認できました。状況をコピーして共有できます。"
                    : "ログインを確認しました。隠れ家への移動情報を取得しています…";
                _status.ForeColor = Color.DarkGreen;
                if (_actionRequest is null)
                    SaveResult("logged_in");
                else if (!_actionStarted)
                    await ExecuteHideoutActionAsync();
            }
            else
            {
                RevealForLogin();
                _status.ForeColor = SystemColors.ControlText;
                _status.Text = automatic
                    ? "PoE公式サイトでログインしてください。"
                    : "POESESSIDを確認できませんでした。ログイン完了後に再確認してください。";
                if (_actionRequest is null)
                    SaveResult("not_logged_in");
            }
        }
        catch (Exception exception)
        {
            _status.Text = $"ログイン状態を確認できませんでした: {exception.GetType().Name}";
            if (_actionRequest is null)
                SaveResult("cookie_check_error", exception.GetType().Name);
            else if (_cookieRecoveryAttempts < MaxBrowserRecoveryAttempts)
            {
                _cookieRecoveryAttempts++;
                _status.Text = $"ログイン状態の確認を再試行しています… ({_cookieRecoveryAttempts}/{MaxBrowserRecoveryAttempts})";
                await Task.Delay(500 * _cookieRecoveryAttempts);
                _cookieCheckInProgress = false;
                await CheckLoginAsync(automatic: true);
                return;
            }
            else
                await RecoverHiddenOrRevealBrowserAsync(
                    "cookie_check", exception.GetType().Name
                );
        }
        finally
        {
            _cookieCheckInProgress = false;
        }
    }

    private void FinishBrowserError(string failureKind, string errorType)
    {
        if (_finalResultSaved)
            return;
        SaveActionResult(JsonSerializer.SerializeToElement(new
        {
            status = "network_error",
            stage = "browser",
            browserFailureKind = failureKind,
            browserErrorType = errorType,
        }));
        Close();
    }

    private async Task RecoverHiddenOrRevealBrowserAsync(
        string failureKind, string errorType
    )
    {
        if (_finalResultSaved || _actionRequest is null)
            return;
        _browserFailureKind = failureKind;
        _browserErrorType = errorType;
        _lastStatus = "browser_recovery";
        if (!_finalHiddenRecoveryNavigationAttempted)
        {
            _finalHiddenRecoveryNavigationAttempted = true;
            _status.Text = "ページ読込を非表示で最終再試行しています…";
            await Task.Delay(300);
            if (!_finalResultSaved && !IsDisposed)
                NavigateTradeHome();
            return;
        }
        RevealForLogin();
        _status.ForeColor = Color.DarkRed;
        _status.Text = $"ページを読み込めませんでした ({errorType})。画面が更新されない場合は「ページ更新」を押してください。";
    }

    private void RevealForLogin()
    {
        if (_actionRequest is null)
            return;
        Opacity = 1;
        ShowInTaskbar = true;
        WindowState = FormWindowState.Normal;
        Activate();
    }

    private async Task ExecuteHideoutActionAsync()
    {
        if (_actionRequest is null || _actionStarted || _webView.CoreWebView2 is null)
            return;
        _actionStarted = true;
        _lastStatus = "running";
        try
        {
            await _webView.CoreWebView2.ExecuteScriptAsync(BuildHideoutActionScript());
            for (var attempt = 0; attempt < 300; attempt++)
            {
                await Task.Delay(100);
                var encoded = await _webView.CoreWebView2.ExecuteScriptAsync(
                    "JSON.stringify(window.__poenaviHideoutResult || null)"
                );
                var resultJson = JsonSerializer.Deserialize<string>(encoded);
                if (string.IsNullOrWhiteSpace(resultJson) || resultJson == "null")
                    continue;
                using var document = JsonDocument.Parse(resultJson);
                var result = document.RootElement;
                var status = result.TryGetProperty("status", out var statusElement)
                    ? statusElement.GetString() ?? "network_error"
                    : "network_error";
                if (status == "login_required")
                {
                    _actionStarted = false;
                    _hasPoeSession = false;
                    RevealForLogin();
                    _status.ForeColor = SystemColors.ControlText;
                    _status.Text = "ログインの有効期限が切れています。再ログインしてください。";
                    await ClearPoeSessionAsync();
                    NavigateTradeHome();
                    return;
                }
                SaveActionResult(result);
                Close();
                return;
            }
            SaveActionResult(JsonSerializer.SerializeToElement(new
            {
                status = "network_error",
                stage = "action",
            }));
            Close();
        }
        catch (Exception exception)
        {
            SaveActionResult(JsonSerializer.SerializeToElement(new
            {
                status = "network_error",
                stage = "action",
                message = exception.GetType().Name,
            }));
            Close();
        }
    }

    private async Task ClearPoeSessionAsync()
    {
        if (_webView.CoreWebView2 is null)
            return;
        var cookies = await _webView.CoreWebView2.CookieManager.GetCookiesAsync(
            "https://www.pathofexile.com/"
        );
        foreach (var cookie in cookies.Where(cookie =>
            cookie.Name.Equals("POESESSID", StringComparison.Ordinal)))
        {
            _webView.CoreWebView2.CookieManager.DeleteCookie(cookie);
        }
    }

    private string BuildHideoutActionScript()
    {
        if (_actionRequest is null)
            throw new InvalidOperationException("Action request is unavailable");
        const string template = """
window.__poenaviHideoutResult = null;
(async () => {
  const listingId = __LISTING_ID__;
  const league = __LEAGUE__;
  const searchPayload = __PAYLOAD__;
  const diagnostic = {stage: 'search'};
  const finish = (status, extra = {}) => Object.assign({status}, diagnostic, extra);
  try {
    const searchResponse = await fetch(
      '/api/trade2/search/poe2/' + encodeURIComponent(league),
      {
        method: 'POST', credentials: 'include',
        referrer: 'https://www.pathofexile.com/trade2',
        headers: {
          'Accept': 'application/json', 'Content-Type': 'application/json',
          'X-Requested-With': 'XMLHttpRequest'
        },
        body: JSON.stringify(searchPayload)
      }
    );
    diagnostic.httpStatus = searchResponse.status;
    if (searchResponse.status === 401 || searchResponse.status === 403)
      return finish('login_required');
    if (searchResponse.status === 429) return finish('rate_limited');
    if (!searchResponse.ok) return finish('search_error');
    const searchData = await searchResponse.json();
    const queryId = searchData && searchData.id;
    const searchResults = searchData && Array.isArray(searchData.result)
      ? searchData.result : [];
    diagnostic.searchResultCount = searchResults.length;
    diagnostic.listingInSearch = searchResults.includes(listingId);
    if (!queryId) return finish('search_error');

    diagnostic.stage = 'fetch';
    const listingResponse = await fetch(
      '/api/trade2/fetch/' + encodeURIComponent(listingId)
        + '?query=' + encodeURIComponent(queryId) + '&realm=poe2',
      {
        credentials: 'include', referrer: 'https://www.pathofexile.com/trade2',
        headers: {'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest'}
      }
    );
    diagnostic.httpStatus = listingResponse.status;
    if (listingResponse.status === 401 || listingResponse.status === 403)
      return finish('login_required');
    if (listingResponse.status === 429) return finish('rate_limited');
    if (!listingResponse.ok) return finish('fetch_error');
    const listingData = await listingResponse.json();
    const fetchResults = listingData && Array.isArray(listingData.result)
      ? listingData.result : [];
    const row = fetchResults[0];
    diagnostic.fetchResultCount = fetchResults.length;
    diagnostic.listingFound = Boolean(row && row.listing);
    diagnostic.tokenSource = row && row.listing && row.listing.hideout_token
      ? 'hideout_token'
      : row && row.listing && row.listing.whisper_token
        ? 'whisper_token' : 'none';
    const token = row && row.listing
      && (row.listing.hideout_token || row.listing.whisper_token);
    if (!token) return finish('token_missing');

    diagnostic.stage = 'action';
    const actionResponse = await fetch('/api/trade2/whisper', {
      method: 'POST', credentials: 'include',
      referrer: 'https://www.pathofexile.com/trade2',
      headers: {
        'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest'
      },
      body: JSON.stringify({token})
    });
    diagnostic.httpStatus = actionResponse.status;
    if (actionResponse.status === 401 || actionResponse.status === 403)
      return finish('login_required');
    if (actionResponse.status === 429) return finish('rate_limited');
    let actionData = {};
    try { actionData = await actionResponse.json(); } catch (_error) {}
    if (!actionResponse.ok)
      return finish('action_error', {message: actionData.message || actionData.error || ''});
    if (actionData.success) return finish('success');
    return finish('rejected', {message: actionData.message || actionData.error || ''});
  } catch (error) {
    return finish('network_error', {message: String(error)});
  }
})().then((result) => { window.__poenaviHideoutResult = result; })
  .catch((error) => {
    window.__poenaviHideoutResult = {status: 'network_error', message: String(error)};
  });
true;
""";
        return template
            .Replace("__LISTING_ID__", JsonSerializer.Serialize(_actionRequest.ListingId))
            .Replace("__LEAGUE__", JsonSerializer.Serialize(_actionRequest.League))
            .Replace("__PAYLOAD__", _actionRequest.Payload.GetRawText());
    }

    private void SaveActionResult(JsonElement result)
    {
        var output = new Dictionary<string, object?>
        {
            ["schema"] = 1,
            ["kind"] = "hideout_action",
            ["hasPoeSession"] = _hasPoeSession,
            ["currentHost"] = _currentHost,
            ["webView2Runtime"] = _runtimeVersion,
            ["containsCookieValues"] = false,
            ["checkedAtUtc"] = DateTimeOffset.UtcNow,
        };
        foreach (var name in new[]
        {
            "status", "stage", "httpStatus", "searchResultCount",
            "listingInSearch", "fetchResultCount", "listingFound",
            "tokenSource", "message", "browserFailureKind", "browserErrorType",
        })
        {
            if (result.TryGetProperty(name, out var value))
                output[name] = value.Clone();
        }
        var status = result.TryGetProperty("status", out var statusElement)
            ? statusElement.GetString() ?? "network_error"
            : "network_error";
        _lastStatus = status;
        _finalResultSaved = true;
        WriteResultJson(output);
    }

    private void CopyDiagnostic()
    {
        var text = string.Join(Environment.NewLine, new[]
        {
            "PoENavi WebView2 ログイン検証",
            $"状態: {_lastStatus}",
            $"現在ホスト: {_currentHost}",
            $"POESESSID: {(_hasPoeSession ? "検出あり" : "検出なし")}",
            $"WebView2 Runtime: {_runtimeVersion}",
            $"ブラウザ失敗箇所: {_browserFailureKind}",
            $"ブラウザエラー種別: {_browserErrorType}",
            "※ Cookie値は含まれていません",
        });
        Clipboard.SetText(text);
        _status.Text = "診断情報をコピーしました。このまま貼り付けて共有できます。";
    }

    private void SaveResult(string status, string? errorType = null)
    {
        _lastStatus = status;
        WriteResultJson(new
        {
            schema = 1,
            status,
            currentHost = _currentHost,
            hasPoeSession = _hasPoeSession,
            webView2Runtime = _runtimeVersion,
            errorType,
            checkedAtUtc = DateTimeOffset.UtcNow,
            containsCookieValues = false,
        });
    }

    private void WriteResultJson(object value)
    {
        try
        {
            var parent = Path.GetDirectoryName(_resultPath);
            if (!string.IsNullOrWhiteSpace(parent))
                Directory.CreateDirectory(parent);
            var json = JsonSerializer.Serialize(
                value, new JsonSerializerOptions { WriteIndented = true }
            );
            File.WriteAllText(_resultPath, json, new UTF8Encoding(false));
        }
        catch
        {
            _status.Text += "（結果ファイルの保存には失敗しました）";
        }
    }
}
