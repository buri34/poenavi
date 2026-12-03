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
        Application.Run(new LoginForm(options.ResultPath, options.Request));
    }

    private static AppOptions OptionsFrom(string[] args)
    {
        string? resultPath = null;
        string? requestPath = null;
        for (var index = 0; index + 1 < args.Length; index++)
        {
            if (args[index] == "--result") resultPath = Path.GetFullPath(args[index + 1]);
            else if (args[index] == "--browser-request") requestPath = Path.GetFullPath(args[index + 1]);
        }
        resultPath ??= Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            "poenavi-webview2-login-result.json"
        );
        BrowserRequest request = new("login", null, null, null, null, 10);
        if (!string.IsNullOrWhiteSpace(requestPath))
        {
            request = JsonSerializer.Deserialize<BrowserRequest>(
                File.ReadAllText(requestPath, Encoding.UTF8)
            ) ?? throw new InvalidDataException("Browser request is empty");
        }
        request.Validate();
        return new AppOptions(resultPath, request);
    }
}

internal sealed record AppOptions(string ResultPath, BrowserRequest Request);

internal sealed record BrowserRequest(
    [property: JsonPropertyName("operation")] string Operation,
    [property: JsonPropertyName("league")] string? League,
    [property: JsonPropertyName("payload")] JsonElement? Payload,
    [property: JsonPropertyName("queryId")] string? QueryId,
    [property: JsonPropertyName("resultIds")] string[]? ResultIds,
    [property: JsonPropertyName("limit")] int Limit
)
{
    internal void Validate()
    {
        if (Operation is not ("login" or "check" or "clear" or "search" or "fetch"))
            throw new InvalidDataException("Unsupported browser request");
        if (Operation == "search" && (
            string.IsNullOrWhiteSpace(League)
            || Payload is null || Payload.Value.ValueKind != JsonValueKind.Object))
            throw new InvalidDataException("Search request is incomplete");
        if (Operation == "fetch" && (
            string.IsNullOrWhiteSpace(QueryId) || ResultIds is null))
            throw new InvalidDataException("Fetch request is incomplete");
        if (Limit is < 1 or > 10)
            throw new InvalidDataException("Result limit must be between 1 and 10");
    }
}

internal sealed class LoginForm : Form
{
    private const string TradeHome = "https://www.pathofexile.com/trade2";
    private const int MaxBrowserInitializationAttempts = 3;
    private readonly string _resultPath;
    private readonly BrowserRequest _request;
    private readonly WebView2 _webView = new() { Dock = DockStyle.Fill };
    private readonly Label _address = new() { AutoEllipsis = true, Dock = DockStyle.Fill };
    private readonly Label _status = new()
    {
        AutoEllipsis = true, Dock = DockStyle.Fill,
        Text = "WebView2を準備しています…",
    };
    private readonly Button _checkButton = new() { AutoSize = true, Text = "ログイン状態を確認" };
    private string _currentHost = "不明";
    private string _runtimeVersion = "不明";
    private bool _hasPoeSession;
    private bool _requestStarted;
    private bool _finalResultSaved;
    private bool _initializingBrowser;
    private string? _initializationErrorType;

    internal LoginForm(string resultPath, BrowserRequest request)
    {
        _resultPath = resultPath;
        _request = request;
        Text = request.Operation == "login"
            ? "PoENavi 公式トレードサイトへログイン"
            : "PoENavi 認証済み価格検索";
        MinimumSize = new Size(960, 680);
        Size = new Size(1180, 820);
        StartPosition = FormStartPosition.CenterScreen;
        if (request.Operation != "login")
        {
            Opacity = 0;
            ShowInTaskbar = false;
        }
        var root = new TableLayoutPanel { ColumnCount = 1, Dock = DockStyle.Fill, RowCount = 4 };
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 36));
        var controls = new FlowLayoutPanel
        {
            AutoSize = true, Dock = DockStyle.Fill,
            FlowDirection = FlowDirection.LeftToRight,
            Padding = new Padding(8, 6, 8, 4), WrapContents = false,
        };
        controls.Controls.Add(new Label
        {
            AutoSize = true, Margin = new Padding(0, 7, 12, 0),
            Text = "PoE公式へログイン後、「ログイン状態を確認」を押してください。",
        });
        var reloadButton = new Button { AutoSize = true, Text = "ページ更新" };
        var homeButton = new Button { AutoSize = true, Text = "PoE公式へ戻る" };
        var closeButton = new Button { AutoSize = true, Text = "閉じる" };
        reloadButton.Click += async (_, _) =>
        {
            if (_webView.CoreWebView2 is null)
                await InitializeWebViewAsync();
            else
                _webView.Reload();
        };
        homeButton.Click += (_, _) => NavigateTradeHome();
        closeButton.Click += (_, _) => Close();
        _checkButton.Click += async (_, _) => await CheckLoginAsync();
        controls.Controls.Add(reloadButton);
        controls.Controls.Add(homeButton);
        controls.Controls.Add(_checkButton);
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
            if (_finalResultSaved) return;
            if (!string.IsNullOrWhiteSpace(_initializationErrorType))
                SaveResult(new
                {
                    status = "network_error", stage = "browser",
                    errorType = _initializationErrorType,
                });
            else
                SaveResult(new { status = "closed_before_request" });
        };
    }

    private async Task InitializeWebViewAsync()
    {
        if (_initializingBrowser || _webView.CoreWebView2 is not null) return;
        _initializingBrowser = true;
        try
        {
            var userDataFolder = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "PoENavi", "WebView2TradeProfile"
            );
            Directory.CreateDirectory(userDataFolder);
            CoreWebView2Environment? environment = null;
            for (var attempt = 1; attempt <= MaxBrowserInitializationAttempts; attempt++)
            {
                try
                {
                    environment = await CoreWebView2Environment.CreateAsync(
                        userDataFolder: userDataFolder
                    );
                    _runtimeVersion = environment.BrowserVersionString;
                    await _webView.EnsureCoreWebView2Async(environment);
                    break;
                }
                catch (Exception exception) when (attempt < MaxBrowserInitializationAttempts)
                {
                    _initializationErrorType = exception.GetType().Name;
                    _status.Text = $"WebView2の初期化を再試行しています… ({attempt}/{MaxBrowserInitializationAttempts})";
                    await Task.Delay(400 * attempt);
                }
            }
            if (environment is null)
                throw new InvalidOperationException("WebView2 environment was not created");
            _initializationErrorType = null;
            var core = _webView.CoreWebView2
                ?? throw new InvalidOperationException("WebView2 core was not initialized");
            core.Settings.AreDefaultContextMenusEnabled = true;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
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
                    RevealForLogin();
                    _status.Text = $"ページ読込失敗: {eventArgs.WebErrorStatus}。ページ更新をお試しください。";
                    return;
                }
                if (IsOfficialPoeHost(_currentHost))
                    await CheckLoginAsync(automatic: true);
                else
                {
                    RevealForLogin();
                    _status.Text = "外部ログイン画面です。ログイン操作を続けてください。";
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
            _initializationErrorType = exception.GetType().Name;
            RevealForLogin();
            _status.Text =
                $"WebView2を初期化できませんでした: {_initializationErrorType}。"
                + "「ページ更新」で再試行できます。";
        }
        finally
        {
            _initializingBrowser = false;
        }
    }

    private void NavigateTradeHome() => _webView.CoreWebView2?.Navigate(TradeHome);

    private static bool IsOfficialPoeHost(string host) =>
        host.Equals("pathofexile.com", StringComparison.OrdinalIgnoreCase)
        || host.EndsWith(".pathofexile.com", StringComparison.OrdinalIgnoreCase);

    private void UpdateCurrentHost(string? address)
    {
        _currentHost = Uri.TryCreate(address, UriKind.Absolute, out var uri)
            ? uri.Host : "不明";
    }

    private async Task CheckLoginAsync(bool automatic = false)
    {
        if (_webView.CoreWebView2 is null || _requestStarted) return;
        try
        {
            var cookies = await _webView.CoreWebView2.CookieManager.GetCookiesAsync(
                "https://www.pathofexile.com/"
            );
            _hasPoeSession = cookies.Any(cookie =>
                cookie.Name.Equals("POESESSID", StringComparison.Ordinal)
            );
            if (_request.Operation == "clear")
            {
                _webView.CoreWebView2.CookieManager.DeleteAllCookies();
                _hasPoeSession = false;
                SaveResult(new { status = "cleared" });
                Close();
                return;
            }
            if (!_hasPoeSession)
            {
                if (_request.Operation == "check")
                {
                    SaveResult(new { status = "not_logged_in" });
                    Close();
                    return;
                }
                RevealForLogin();
                _status.Text = automatic
                    ? "PoE公式サイトでログインしてください。"
                    : "ログインを確認できませんでした。ログイン完了後に再確認してください。";
                return;
            }
            if (_request.Operation == "login" && automatic)
            {
                RevealForLogin();
                _status.Text =
                    "ログイン済みです。ログインし直す場合は公式サイトで操作し、"
                    + "完了後に「ログイン状態を確認」を押してください。";
                return;
            }
            if (_request.Operation is "login" or "check")
            {
                SaveResult(new { status = "logged_in" });
                Close();
                return;
            }
            await ExecuteReadOnlyRequestAsync();
        }
        catch (Exception exception)
        {
            if (_request.Operation is "search" or "fetch") RevealForLogin();
            _status.Text = $"ログイン状態を確認できませんでした: {exception.GetType().Name}";
        }
    }

    private async Task ExecuteReadOnlyRequestAsync()
    {
        if (_requestStarted || _webView.CoreWebView2 is null) return;
        _requestStarted = true;
        _status.Text = "認証済み価格検索を実行しています…";
        try
        {
            await _webView.CoreWebView2.ExecuteScriptAsync(BuildReadOnlyScript());
            for (var attempt = 0; attempt < 300; attempt++)
            {
                await Task.Delay(100);
                var encoded = await _webView.CoreWebView2.ExecuteScriptAsync(
                    "JSON.stringify(window.__poenaviReadOnlyResult || null)"
                );
                var resultJson = JsonSerializer.Deserialize<string>(encoded);
                if (string.IsNullOrWhiteSpace(resultJson) || resultJson == "null") continue;
                using var document = JsonDocument.Parse(resultJson);
                var result = document.RootElement.Clone();
                var status = result.TryGetProperty("status", out var statusElement)
                    ? statusElement.GetString() ?? "network_error" : "network_error";
                if (status == "login_required")
                {
                    _requestStarted = false;
                    _hasPoeSession = false;
                    await ClearPoeSessionAsync();
                    RevealForLogin();
                    _status.Text = "ログインの有効期限が切れています。再ログインしてください。";
                    NavigateTradeHome();
                    return;
                }
                SaveResult(result);
                Close();
                return;
            }
            SaveResult(new { status = "network_error", stage = "request" });
            Close();
        }
        catch (Exception exception)
        {
            SaveResult(new
            {
                status = "network_error", stage = "request",
                errorType = exception.GetType().Name,
            });
            Close();
        }
    }

    private async Task ClearPoeSessionAsync()
    {
        if (_webView.CoreWebView2 is null) return;
        var cookies = await _webView.CoreWebView2.CookieManager.GetCookiesAsync(
            "https://www.pathofexile.com/"
        );
        foreach (var cookie in cookies.Where(cookie =>
            cookie.Name.Equals("POESESSID", StringComparison.Ordinal)))
            _webView.CoreWebView2.CookieManager.DeleteCookie(cookie);
    }

    private string BuildReadOnlyScript()
    {
        var operation = JsonSerializer.Serialize(_request.Operation);
        var league = JsonSerializer.Serialize(_request.League ?? "");
        var payload = _request.Payload?.GetRawText() ?? "null";
        var queryId = JsonSerializer.Serialize(_request.QueryId ?? "");
        var resultIds = JsonSerializer.Serialize(_request.ResultIds ?? Array.Empty<string>());
        var limit = Math.Clamp(_request.Limit, 1, 10);
        return $$"""
window.__poenaviReadOnlyResult = null;
(async () => {
  const operation = {{operation}};
  const league = {{league}};
  const payload = {{payload}};
  const requestedQueryId = {{queryId}};
  const requestedIds = {{resultIds}};
  const limit = {{limit}};
  const finish = (status, extra = {}) => Object.assign({status}, extra);
  const headersOf = (response) => ({
    rateLimit: response.headers.get('X-Rate-Limit-Account-State')
      || response.headers.get('X-Rate-Limit-Ip-State') || '',
    retryAfter: response.headers.get('Retry-After') || ''
  });
  const cleanRows = (data) => ((data && data.result) || []).map((row) => {
    const listing = row.listing || {};
    const item = row.item || {};
    return {
      listing: {
        account: {name: String((listing.account || {}).name || '')},
        price: listing.price ? {
          amount: listing.price.amount, currency: listing.price.currency
        } : null,
        indexed: String(listing.indexed || ''),
        instant: listing.fee != null
      },
      item: {
        name: String(item.name || ''), baseType: String(item.baseType || ''),
        ilvl: item.ilvl == null ? null : item.ilvl,
        properties: Array.isArray(item.properties) ? item.properties : [],
        stackSize: item.stackSize == null ? null : item.stackSize,
        note: item.note == null ? null : String(item.note)
      }
    };
  });
  const fetchRows = async (query, ids) => {
    if (!ids.length) return finish('success', {rows: []});
    const response = await fetch(
      '/api/trade2/fetch/' + ids.map(encodeURIComponent).join(',')
        + '?query=' + encodeURIComponent(query) + '&realm=poe2',
      {credentials: 'include', referrer: 'https://www.pathofexile.com/trade2',
       headers: {'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest'} }
    );
    if (response.status === 401 || response.status === 403) return finish('login_required');
    if (response.status === 429) return finish('rate_limited', headersOf(response));
    if (!response.ok) return finish('fetch_error', {httpStatus: response.status});
    const data = await response.json();
    return finish('success', Object.assign(headersOf(response), {rows: cleanRows(data)}));
  };
  try {
    if (operation === 'fetch') {
      window.__poenaviReadOnlyResult = await fetchRows(
        requestedQueryId, requestedIds.slice(0, limit)
      );
      return;
    }
    const response = await fetch(
      '/api/trade2/search/poe2/' + encodeURIComponent(league),
      {method: 'POST', credentials: 'include',
       referrer: 'https://www.pathofexile.com/trade2',
       headers: {'Accept': 'application/json', 'Content-Type': 'application/json',
                 'X-Requested-With': 'XMLHttpRequest'},
       body: JSON.stringify(payload)}
    );
    if (response.status === 401 || response.status === 403) {
      window.__poenaviReadOnlyResult = finish('login_required'); return;
    }
    if (response.status === 429) {
      window.__poenaviReadOnlyResult = finish('rate_limited', headersOf(response)); return;
    }
    if (!response.ok) {
      window.__poenaviReadOnlyResult = finish('search_error', {httpStatus: response.status}); return;
    }
    const search = await response.json();
    const ids = Array.isArray(search.result) ? search.result.map(String) : [];
    if (!search.id) {
      window.__poenaviReadOnlyResult = finish('search_error'); return;
    }
    const fetched = await fetchRows(String(search.id), ids.slice(0, limit));
    if (fetched.status !== 'success') {
      window.__poenaviReadOnlyResult = fetched; return;
    }
    window.__poenaviReadOnlyResult = finish('success', {
      queryId: String(search.id), total: Number(search.total || ids.length),
      resultIds: ids, rows: fetched.rows,
      rateLimit: fetched.rateLimit || headersOf(response).rateLimit,
      retryAfter: fetched.retryAfter || headersOf(response).retryAfter
    });
  } catch (error) {
    window.__poenaviReadOnlyResult = finish('network_error', {stage: 'request'});
  }
})();
""";
    }

    private void RevealForLogin()
    {
        Opacity = 1;
        ShowInTaskbar = true;
        WindowState = FormWindowState.Normal;
        Activate();
    }

    private void SaveResult(object value)
    {
        if (_finalResultSaved) return;
        _finalResultSaved = true;
        var envelope = new Dictionary<string, object?>
        {
            ["currentHost"] = _currentHost,
            ["hasPoeSession"] = _hasPoeSession,
            ["webView2Runtime"] = _runtimeVersion,
            ["containsCookieValues"] = false,
        };
        var element = JsonSerializer.SerializeToElement(value);
        foreach (var property in element.EnumerateObject())
            envelope[property.Name] = property.Value.Clone();
        try
        {
            var parent = Path.GetDirectoryName(_resultPath);
            if (!string.IsNullOrWhiteSpace(parent)) Directory.CreateDirectory(parent);
            File.WriteAllText(
                _resultPath,
                JsonSerializer.Serialize(envelope, new JsonSerializerOptions { WriteIndented = true }),
                new UTF8Encoding(false)
            );
        }
        catch
        {
            _status.Text += "（結果ファイルの保存には失敗しました）";
        }
    }
}
