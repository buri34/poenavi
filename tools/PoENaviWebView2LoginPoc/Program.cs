using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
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
        Application.Run(new LoginForm(options.ResultPath, options.Request, options.Server));
    }

    private static AppOptions OptionsFrom(string[] args)
    {
        var server = args.Contains("--server", StringComparer.Ordinal);
        string? resultPath = null;
        string? requestPath = null;
        for (var index = 0; index + 1 < args.Length; index++)
        {
            if (args[index] == "--result") resultPath = Path.GetFullPath(args[index + 1]);
            else if (args[index] == "--browser-request") requestPath = Path.GetFullPath(args[index + 1]);
        }
        if (server) return new AppOptions(null, null, true);
        resultPath ??= Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            "poenavi-webview2-login-result.json"
        );
        BrowserRequest request = new("login", null, null, null, null, 10, null);
        if (!string.IsNullOrWhiteSpace(requestPath))
        {
            request = JsonSerializer.Deserialize<BrowserRequest>(
                File.ReadAllText(requestPath, Encoding.UTF8)
            ) ?? throw new InvalidDataException("Browser request is empty");
        }
        request.Validate(allowShutdown: false);
        return new AppOptions(resultPath, request, false);
    }
}

internal sealed record AppOptions(string? ResultPath, BrowserRequest? Request, bool Server);

internal sealed class TradeTransportException : Exception
{
    internal string Stage { get; }

    internal TradeTransportException(string stage, Exception innerException)
        : base("Trade transport failed", innerException) => Stage = stage;
}

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
internal sealed record BrowserRequest(
    [property: JsonPropertyName("operation")] string Operation,
    [property: JsonPropertyName("league")] string? League,
    [property: JsonPropertyName("payload")] JsonElement? Payload,
    [property: JsonPropertyName("queryId")] string? QueryId,
    [property: JsonPropertyName("resultIds")] string[]? ResultIds,
    [property: JsonPropertyName("limit")] int Limit,
    [property: JsonPropertyName("requestId")] string? RequestId
)
{
    internal void Validate(bool allowShutdown = true, bool requireRequestId = false)
    {
        var allowed = Operation is "login" or "check" or "clear" or "search" or "fetch";
        if (allowShutdown && Operation == "shutdown") allowed = true;
        if (!allowed) throw new InvalidDataException("Unsupported browser request");
        if (Operation == "search" && (
            string.IsNullOrWhiteSpace(League)
            || Payload is null || Payload.Value.ValueKind != JsonValueKind.Object))
            throw new InvalidDataException("Search request is incomplete");
        if (Operation == "fetch" && (
            string.IsNullOrWhiteSpace(QueryId) || ResultIds is null))
            throw new InvalidDataException("Fetch request is incomplete");
        if (Operation != "shutdown" && Limit is < 1 or > 10)
            throw new InvalidDataException("Result limit must be between 1 and 10");
        if (requireRequestId && Operation != "shutdown" && string.IsNullOrWhiteSpace(RequestId))
            throw new InvalidDataException("Request ID is required");
    }
}

internal sealed class LoginForm : Form
{
    private const int WS_EX_TOOLWINDOW = 0x00000080;
    private const int WS_EX_NOACTIVATE = 0x08000000;
    private const string TradeHome = "https://www.pathofexile.com/trade2";
    private const string OfficialOrigin = "https://www.pathofexile.com";
    private const string LocalizedTradeOrigin = "https://jp.pathofexile.com";
    private const string UserAgent = "PoENavi/poetore-poe2-development (github.com/buri34/poenavi)";
    private const int MaxBrowserInitializationAttempts = 3;
    private readonly string? _resultPath;
    private BrowserRequest? _request;
    private readonly bool _serverMode;
    private readonly WebView2 _webView = new() { Dock = DockStyle.Fill };
    private readonly Label _address = new() { AutoEllipsis = true, Dock = DockStyle.Fill };
    private readonly Label _status = new()
    {
        AutoEllipsis = true, Dock = DockStyle.Fill,
        Text = "WebView2を準備しています…",
    };
    private readonly Button _checkButton = new() { AutoSize = true, Text = "ログイン状態を確認" };
    private readonly HttpClient _httpClient;
    private TaskCompletionSource<bool>? _requestCompletion;
    private string _currentHost = "不明";
    private string _runtimeVersion = "不明";
    private string? _sessionCookieValue;
    private bool _hasPoeSession;
    private bool _requestStarted;
    private bool _finalResultSaved;
    private bool _initializingBrowser;
    private bool _allowClose;
    private string? _initializationErrorType;

    protected override bool ShowWithoutActivation => _serverMode;

    protected override CreateParams CreateParams
    {
        get
        {
            var parameters = base.CreateParams;
            if (_serverMode)
                parameters.ExStyle |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
            return parameters;
        }
    }

    internal LoginForm(string? resultPath, BrowserRequest? request, bool serverMode)
    {
        _resultPath = resultPath;
        _request = request;
        _serverMode = serverMode;
        _httpClient = new HttpClient(new SocketsHttpHandler
        {
            AllowAutoRedirect = false,
            UseCookies = false,
            AutomaticDecompression = DecompressionMethods.All,
        })
        {
            Timeout = TimeSpan.FromSeconds(30),
        };
        Text = request?.Operation == "login"
            ? "PoENavi 公式トレードサイトへログイン"
            : "PoENavi 認証済み価格検索";
        MinimumSize = new Size(960, 680);
        Size = new Size(1180, 820);
        StartPosition = FormStartPosition.CenterScreen;
        if (serverMode || request?.Operation != "login") HideForResident();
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
        var loginGuide = new Label
        {
            AutoSize = true, Margin = new Padding(0, 7, 12, 0),
            ForeColor = Color.RoyalBlue,
            Font = new Font(SystemFonts.MessageBoxFont!.FontFamily, 11F, FontStyle.Bold),
            Text = "PoE公式へログイン後、「ログイン状態を確認」を押してください。",
        };
        controls.Controls.Add(loginGuide);
        var reloadButton = new Button { AutoSize = true, Text = "ページ更新" };
        var closeButton = new Button { AutoSize = true, Text = "閉じる" };
        reloadButton.Click += async (_, _) =>
        {
            if (_webView.CoreWebView2 is null)
                await InitializeWebViewAsync();
            else
                _webView.Reload();
        };
        closeButton.Click += (_, _) => CloseFromUser();
        _checkButton.Click += async (_, _) => await CheckLoginAsync();
        controls.Controls.Add(reloadButton);
        controls.Controls.Add(_checkButton);
        controls.Controls.Add(closeButton);
        _address.Padding = new Padding(8, 0, 8, 0);
        _status.Padding = new Padding(8, 0, 8, 0);
        root.Controls.Add(controls, 0, 0);
        root.Controls.Add(_address, 0, 1);
        root.Controls.Add(_webView, 0, 2);
        root.Controls.Add(_status, 0, 3);
        Controls.Add(root);
        Shown += async (_, _) =>
        {
            await InitializeWebViewAsync();
            if (_serverMode)
            {
                WriteServerMessage(new
                {
                    eventName = "ready",
                    ok = _webView.CoreWebView2 is not null,
                    errorType = _initializationErrorType,
                });
                _ = RunServerAsync();
            }
        };
        FormClosing += (_, eventArgs) =>
        {
            if (_serverMode && !_allowClose)
            {
                if (!_finalResultSaved && _request is not null)
                    SaveResult(new { status = "closed_before_request" });
                eventArgs.Cancel = true;
                HideForResident();
                return;
            }
            if (_finalResultSaved || _request is null) return;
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

    private async Task RunServerAsync()
    {
        // Python writes UTF-8 JSON over this pipe, regardless of the Windows code page.
        using var input = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8);
        while (await input.ReadLineAsync() is { } line)
        {
            BrowserRequest? request = null;
            try
            {
                request = JsonSerializer.Deserialize<BrowserRequest>(line);
                if (request is null) throw new InvalidDataException("Browser request is empty");
                request.Validate(requireRequestId: true);
                if (request.Operation == "shutdown")
                {
                    _allowClose = true;
                    Close();
                    return;
                }
                _request = request;
                _requestStarted = false;
                _finalResultSaved = false;
                _requestCompletion = new TaskCompletionSource<bool>(
                    TaskCreationOptions.RunContinuationsAsynchronously
                );
                await CheckLoginAsync();
                await _requestCompletion.Task;
            }
            catch (Exception exception)
            {
                _request = request;
                _finalResultSaved = false;
                SaveResult(new
                {
                    status = "launcher_error", stage = "protocol",
                    errorType = exception.GetType().Name,
                });
            }
            finally
            {
                _request = null;
                _requestCompletion = null;
                _requestStarted = false;
                HideForResident();
            }
        }
        _allowClose = true;
        Close();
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
                    if (_request is not null) RevealForLogin();
                    _status.Text = $"ページ読込失敗: {eventArgs.WebErrorStatus}。ページ更新をお試しください。";
                    return;
                }
                if (_request is null)
                {
                    _status.Text = "認証済み価格検索を待機しています。";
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
            if (_request is not null || !_serverMode) RevealForLogin();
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

    private static bool IsAllowedTradeUri(Uri uri, HttpMethod method)
    {
        if (!uri.Scheme.Equals(Uri.UriSchemeHttps, StringComparison.OrdinalIgnoreCase)
            || !uri.IsDefaultPort)
            return false;
        if (method == HttpMethod.Post)
            return uri.Host.Equals("www.pathofexile.com", StringComparison.OrdinalIgnoreCase)
                && uri.AbsolutePath.StartsWith(
                "/api/trade2/search/poe2/", StringComparison.Ordinal
            );
        if (method == HttpMethod.Get)
            return (
                uri.Host.Equals("www.pathofexile.com", StringComparison.OrdinalIgnoreCase)
                || uri.Host.Equals("jp.pathofexile.com", StringComparison.OrdinalIgnoreCase)
            ) && uri.AbsolutePath.StartsWith(
                "/api/trade2/fetch/", StringComparison.Ordinal
            );
        return false;
    }

    private void UpdateCurrentHost(string? address)
    {
        _currentHost = Uri.TryCreate(address, UriKind.Absolute, out var uri)
            ? uri.Host : "不明";
    }

    private async Task CheckLoginAsync(bool automatic = false)
    {
        if (_request is null || _requestStarted) return;
        if (_webView.CoreWebView2 is null)
        {
            await InitializeWebViewAsync();
            if (_webView.CoreWebView2 is null)
            {
                SaveResult(new
                {
                    status = "network_error", stage = "browser",
                    errorType = _initializationErrorType ?? "WebView2Unavailable",
                });
                return;
            }
        }
        try
        {
            var forceCookieRefresh = _request.Operation is "login" or "check" or "clear";
            if (forceCookieRefresh || string.IsNullOrWhiteSpace(_sessionCookieValue))
            {
                var cookies = await _webView.CoreWebView2.CookieManager.GetCookiesAsync(
                    OfficialOrigin + "/"
                );
                _sessionCookieValue = cookies.FirstOrDefault(cookie =>
                    cookie.Name.Equals("POESESSID", StringComparison.Ordinal)
                )?.Value;
            }
            _hasPoeSession = !string.IsNullOrWhiteSpace(_sessionCookieValue);
            if (_request.Operation == "clear")
            {
                _webView.CoreWebView2.CookieManager.DeleteAllCookies();
                _sessionCookieValue = null;
                _hasPoeSession = false;
                SaveResult(new { status = "cleared" });
                CloseOrHideAfterResult();
                return;
            }
            if (!_hasPoeSession)
            {
                if (_request.Operation == "check")
                {
                    SaveResult(new { status = "not_logged_in" });
                    CloseOrHideAfterResult();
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
                CloseOrHideAfterResult();
                return;
            }
            await ExecuteReadOnlyRequestAsync();
        }
        catch (TradeTransportException exception)
        {
            SaveResult(new
            {
                status = "network_error", stage = exception.Stage,
                errorType = exception.InnerException?.GetType().Name
                    ?? exception.GetType().Name,
            });
            CloseOrHideAfterResult();
        }
        catch (Exception exception)
        {
            SaveResult(new
            {
                status = "network_error", stage = "cookie",
                errorType = exception.GetType().Name,
            });
            CloseOrHideAfterResult();
        }
    }

    private async Task ExecuteReadOnlyRequestAsync()
    {
        if (_requestStarted || _request is null || string.IsNullOrWhiteSpace(_sessionCookieValue))
            return;
        _requestStarted = true;
        _status.Text = "認証済み価格検索を実行しています…";
        try
        {
            Dictionary<string, object?> result = _request.Operation == "search"
                ? await ExecuteSearchAsync(_request)
                : await ExecuteFetchAsync(_request.QueryId!, _request.ResultIds!, _request.Limit);
            var status = Convert.ToString(result["status"]) ?? "network_error";
            if (status == "login_required")
            {
                _requestStarted = false;
                _sessionCookieValue = null;
                _hasPoeSession = false;
                await ClearPoeSessionAsync();
                RevealForLogin();
                _status.Text = "ログインの有効期限が切れています。再ログインしてください。";
                NavigateTradeHome();
                return;
            }
            SaveResult(result);
            CloseOrHideAfterResult();
        }
        catch (Exception exception)
        {
            SaveResult(new
            {
                status = "network_error", stage = "request",
                errorType = exception.GetType().Name,
            });
            CloseOrHideAfterResult();
        }
    }

    private async Task<Dictionary<string, object?>> ExecuteSearchAsync(BrowserRequest request)
    {
        var uri = new Uri(
            OfficialOrigin + "/api/trade2/search/poe2/"
            + Uri.EscapeDataString(request.League!)
        );
        var payload = request.Payload!.Value.GetRawText();
        using var response = await SendTradeRequestAsync("search", () =>
        {
            var message = CreateTradeRequest(HttpMethod.Post, uri);
            message.Content = new StringContent(
                payload, Encoding.UTF8, "application/json"
            );
            return message;
        });
        var early = ErrorResult(response, "search_error");
        if (early is not null)
        {
            if (Equals(early["status"], "search_error"))
            {
                early["stage"] = "search";
                await AddSearchErrorDiagnosticsAsync(response, early);
            }
            return early;
        }
        using var document = await ReadJsonAsync(response);
        var root = document.RootElement;
        var queryId = root.TryGetProperty("id", out var idElement)
            ? idElement.GetString() ?? "" : "";
        var ids = root.TryGetProperty("result", out var resultElement)
            && resultElement.ValueKind == JsonValueKind.Array
            ? resultElement.EnumerateArray().Select(value => value.ToString()).ToArray()
            : Array.Empty<string>();
        if (string.IsNullOrWhiteSpace(queryId))
            return new()
            {
                ["status"] = "search_error", ["stage"] = "search",
                ["httpStatus"] = (int)response.StatusCode,
                ["apiErrorReason"] = "missing_query_id",
            };
        var fetched = await ExecuteFetchAsync(queryId, ids, request.Limit);
        if (!Equals(fetched["status"], "success")) return fetched;
        var total = root.TryGetProperty("total", out var totalElement)
            && totalElement.TryGetInt32(out var parsedTotal) ? parsedTotal : ids.Length;
        fetched["queryId"] = queryId;
        fetched["total"] = total;
        fetched["resultIds"] = ids;
        var rateLimits = fetched.TryGetValue("rateLimits", out var rateLimitValue)
            && rateLimitValue is Dictionary<string, object?> existingRateLimits
            ? existingRateLimits : new Dictionary<string, object?>();
        rateLimits["search"] = RateLimitSnapshot(response);
        fetched["rateLimits"] = rateLimits;
        if (string.IsNullOrWhiteSpace(Convert.ToString(fetched["rateLimit"])))
            fetched["rateLimit"] = Header(response, "X-Rate-Limit-Account-State")
                ?? Header(response, "X-Rate-Limit-Ip-State") ?? "";
        return fetched;
    }

    private async Task<Dictionary<string, object?>> ExecuteFetchAsync(
        string queryId, IReadOnlyCollection<string> resultIds, int limit
    )
    {
        var ids = resultIds.Take(Math.Clamp(limit, 1, 10)).ToArray();
        if (ids.Length == 0)
            return new()
            {
                ["status"] = "success",
                ["rows"] = Array.Empty<object>(),
                ["rateLimit"] = "",
                ["retryAfter"] = "",
            };
        var uri = new Uri(
            LocalizedTradeOrigin + "/api/trade2/fetch/"
            + string.Join(",", ids.Select(Uri.EscapeDataString))
            + "?query=" + Uri.EscapeDataString(queryId) + "&realm=poe2"
        );
        using var response = await SendTradeRequestAsync(
            "fetch", () => CreateTradeRequest(HttpMethod.Get, uri)
        );
        var early = ErrorResult(response, "fetch_error");
        if (early is not null) return early;
        using var document = await ReadJsonAsync(response);
        return new()
        {
            ["status"] = "success",
            ["rows"] = SanitizeRows(document.RootElement),
            ["rateLimit"] = Header(response, "X-Rate-Limit-Account-State")
                ?? Header(response, "X-Rate-Limit-Ip-State") ?? "",
            ["retryAfter"] = Header(response, "Retry-After") ?? "",
            ["rateLimits"] = new Dictionary<string, object?>
            {
                ["fetch"] = RateLimitSnapshot(response),
            },
        };
    }

    private HttpRequestMessage CreateTradeRequest(HttpMethod method, Uri uri)
    {
        if (!IsAllowedTradeUri(uri, method))
            throw new InvalidOperationException("Trade request target is not allowlisted");
        var message = new HttpRequestMessage(method, uri);
        message.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        message.Headers.Referrer = new Uri(TradeHome);
        message.Headers.UserAgent.ParseAdd(UserAgent);
        message.Headers.TryAddWithoutValidation("X-Requested-With", "XMLHttpRequest");
        message.Headers.Add("Cookie", "POESESSID=" + _sessionCookieValue);
        return message;
    }

    private async Task<HttpResponseMessage> SendTradeRequestAsync(
        string stage, Func<HttpRequestMessage> createRequest
    )
    {
        for (var attempt = 0; ; attempt++)
        {
            using var message = createRequest();
            try
            {
                return await _httpClient.SendAsync(
                    message, HttpCompletionOption.ResponseHeadersRead
                );
            }
            catch (HttpRequestException) when (attempt == 0)
            {
                await Task.Delay(100);
            }
            catch (HttpRequestException exception)
            {
                throw new TradeTransportException(stage, exception);
            }
        }
    }

    // Only fixed public Trade vocabulary survives; arbitrary upstream text
    // may contain account data or echo the request. Mask whole quoted values,
    // URLs, and unknown tokens before returning anything over IPC.
    private static readonly HashSet<string> TradeErrorWords = new(
        ("a an the this that your of to for from on at in with without and or is are was be been "
        + "not no can cannot could may must will has have allowed unable please try again reduce "
        + "increase limit too much many complex complexity excessive maximum minimum min max "
        + "only more less than between expected actual required missing invalid unknown unsupported "
        + "unrecognised unrecognized malformed unexpected duplicate empty bad failed "
        + "query queries search request filter filters filtering stat stats modifier modifiers "
        + "option options value values string number numeric integer decimal boolean array object "
        + "syntax json sort field fields parameter parameters format type item items base rarity "
        + "category league realm online offline status indexed corrupted sanctified mirrored "
        + "equipment equipment_filters type_filters misc_filters trade_filters pdps edps dps "
        + "quality physical damage attack speed weapon unique range count id list size "
        + "logging log login logged account access denied permission forbidden server error "
        + "internal service unavailable temporarily expired disabled rate limited").Split(' '),
        StringComparer.OrdinalIgnoreCase
    );

    private static string MaskTradeErrorMessage(string text)
    {
        if (text.Length > 1024)
            return "[redacted]";
        var safe = new List<string>();
        foreach (Match token in Regex.Matches(
            text, """"(?:"[^"]*"|'[^']*'|`[^`]*`)|[^\s]+""""
        ))
        {
            string value = token.Value.TrimEnd('.', ',', ':', ';', '!', '?');
            safe.Add(TradeErrorWords.Contains(value) ? token.Value : "[redacted]");
        }
        return string.Join(" ", safe);
    }

    private static async Task AddSearchErrorDiagnosticsAsync(
        HttpResponseMessage response, Dictionary<string, object?> result
    )
    {
        // Never return a raw response or message: upstream may echo user data.
        try
        {
            using var document = await ReadJsonAsync(response);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object
                || !root.TryGetProperty("error", out var error)
                || error.ValueKind != JsonValueKind.Object)
                return;
            if (error.TryGetProperty("code", out var code)
                && code.ValueKind == JsonValueKind.Number && code.TryGetInt32(out var number))
                result["apiErrorCode"] = number;
            if (error.TryGetProperty("message", out var message)
                && message.ValueKind == JsonValueKind.String)
            {
                var text = message.GetString() ?? "";
                var safeMessage = MaskTradeErrorMessage(text);
                if (safeMessage.Length > 0)
                    result["apiErrorMessage"] = safeMessage;
                result["apiErrorReason"] = text.StartsWith(
                    "Query is too complex.", StringComparison.OrdinalIgnoreCase
                ) ? "query_too_complex" : "unclassified_api_error";
            }
        }
        catch (Exception e) when (e is JsonException or IOException or HttpRequestException or OperationCanceledException)
        {
            // Keep the original HTTP failure when no structured reason is available.
        }
    }

    private static Dictionary<string, object?>? ErrorResult(
        HttpResponseMessage response, string fallbackStatus
    )
    {
        if (response.StatusCode is HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden)
            return new() { ["status"] = "login_required" };
        if ((int)response.StatusCode == 429)
            return new()
            {
                ["status"] = "rate_limited",
                ["rateLimit"] = Header(response, "X-Rate-Limit-Account-State")
                    ?? Header(response, "X-Rate-Limit-Ip-State") ?? "",
                ["retryAfter"] = Header(response, "Retry-After") ?? "",
            };
        if (!response.IsSuccessStatusCode)
            return new()
            {
                ["status"] = fallbackStatus,
                ["httpStatus"] = (int)response.StatusCode,
            };
        return null;
    }

    private static string? Header(HttpResponseMessage response, string name) =>
        response.Headers.TryGetValues(name, out var values) ? values.FirstOrDefault() : null;

    private static Dictionary<string, string> RateLimitSnapshot(
        HttpResponseMessage response
    ) => new()
    {
        ["policy"] = Header(response, "X-Rate-Limit-Policy") ?? "",
        ["rules"] = Header(response, "X-Rate-Limit-Rules") ?? "",
        ["account"] = Header(response, "X-Rate-Limit-Account") ?? "",
        ["accountState"] = Header(response, "X-Rate-Limit-Account-State") ?? "",
        ["ip"] = Header(response, "X-Rate-Limit-Ip") ?? "",
        ["ipState"] = Header(response, "X-Rate-Limit-Ip-State") ?? "",
    };

    private static async Task<JsonDocument> ReadJsonAsync(HttpResponseMessage response)
    {
        await using var stream = await response.Content.ReadAsStreamAsync();
        return await JsonDocument.ParseAsync(stream);
    }

    private static object[] SanitizeRows(JsonElement root)
    {
        if (!root.TryGetProperty("result", out var result)
            || result.ValueKind != JsonValueKind.Array)
            return Array.Empty<object>();
        var rows = new List<object>();
        foreach (var row in result.EnumerateArray())
        {
            var listing = row.TryGetProperty("listing", out var listingValue)
                ? listingValue : default;
            var item = row.TryGetProperty("item", out var itemValue)
                ? itemValue : default;
            object? price = null;
            if (listing.ValueKind == JsonValueKind.Object
                && listing.TryGetProperty("price", out var priceValue)
                && priceValue.ValueKind == JsonValueKind.Object)
            {
                price = new
                {
                    amount = priceValue.TryGetProperty("amount", out var amount)
                        ? amount.Clone() : default(JsonElement?),
                    currency = priceValue.TryGetProperty("currency", out var currency)
                        ? currency.GetString() : null,
                };
            }
            var accountName = "";
            if (listing.ValueKind == JsonValueKind.Object
                && listing.TryGetProperty("account", out var account)
                && account.ValueKind == JsonValueKind.Object
                && account.TryGetProperty("name", out var name))
                accountName = name.GetString() ?? "";
            rows.Add(new
            {
                listing = new
                {
                    account = new { name = accountName },
                    price,
                    indexed = GetString(listing, "indexed"),
                    instant = listing.ValueKind == JsonValueKind.Object
                        && listing.TryGetProperty("fee", out var fee)
                        && fee.ValueKind != JsonValueKind.Null,
                },
                item = new
                {
                    name = GetString(item, "name"),
                    baseType = GetString(item, "baseType"),
                    typeLine = GetString(item, "typeLine"),
                    frameType = GetOptionalElement(item, "frameType"),
                    icon = GetString(item, "icon"),
                    ilvl = GetOptionalElement(item, "ilvl"),
                    properties = GetArrayElement(item, "properties"),
                    requirements = GetArrayElement(item, "requirements"),
                    sockets = GetArrayElement(item, "sockets"),
                    enchantMods = GetArrayElement(item, "enchantMods"),
                    implicitMods = GetArrayElement(item, "implicitMods"),
                    explicitMods = GetArrayElement(item, "explicitMods"),
                    craftedMods = GetArrayElement(item, "craftedMods"),
                    fracturedMods = GetArrayElement(item, "fracturedMods"),
                    veiledMods = GetArrayElement(item, "veiledMods"),
                    runeMods = GetArrayElement(item, "runeMods"),
                    desecratedMods = GetArrayElement(item, "desecratedMods"),
                    sanctifiedMods = GetArrayElement(item, "sanctifiedMods"),
                    mutatedMods = GetArrayElement(item, "mutatedMods"),
                    corrupted = GetOptionalElement(item, "corrupted"),
                    mirrored = GetOptionalElement(item, "mirrored"),
                    split = GetOptionalElement(item, "split"),
                    identified = GetOptionalElement(item, "identified"),
                    synthesised = GetOptionalElement(item, "synthesised"),
                    foilVariation = GetOptionalElement(item, "foilVariation"),
                    stackSize = GetOptionalElement(item, "stackSize"),
                    note = GetOptionalString(item, "note"),
                },
            });
        }
        return rows.ToArray();
    }

    private static string GetString(JsonElement element, string name) =>
        element.ValueKind == JsonValueKind.Object
        && element.TryGetProperty(name, out var value)
        && value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : "";

    private static string? GetOptionalString(JsonElement element, string name) =>
        element.ValueKind == JsonValueKind.Object
        && element.TryGetProperty(name, out var value)
        && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static JsonElement? GetOptionalElement(JsonElement element, string name) =>
        element.ValueKind == JsonValueKind.Object
        && element.TryGetProperty(name, out var value)
        && value.ValueKind != JsonValueKind.Null ? value.Clone() : null;

    private static JsonElement GetArrayElement(JsonElement element, string name) =>
        element.ValueKind == JsonValueKind.Object
        && element.TryGetProperty(name, out var value)
        && value.ValueKind == JsonValueKind.Array
            ? value.Clone() : JsonSerializer.SerializeToElement(Array.Empty<object>());

    private async Task ClearPoeSessionAsync()
    {
        if (_webView.CoreWebView2 is null) return;
        var cookies = await _webView.CoreWebView2.CookieManager.GetCookiesAsync(
            OfficialOrigin + "/"
        );
        foreach (var cookie in cookies.Where(cookie =>
            cookie.Name.Equals("POESESSID", StringComparison.Ordinal)))
            _webView.CoreWebView2.CookieManager.DeleteCookie(cookie);
    }

    private void RevealForLogin()
    {
        Opacity = 1;
        ShowInTaskbar = true;
        WindowState = FormWindowState.Normal;
        Activate();
    }

    private void HideForResident()
    {
        Opacity = 0;
        ShowInTaskbar = false;
    }

    private void CloseFromUser()
    {
        if (_serverMode)
        {
            if (_request is not null && !_finalResultSaved)
                SaveResult(new { status = "closed_before_request" });
            HideForResident();
            return;
        }
        Close();
    }

    private void CloseOrHideAfterResult()
    {
        if (_serverMode) HideForResident();
        else Close();
    }

    private void SaveResult(object value)
    {
        if (_finalResultSaved) return;
        _finalResultSaved = true;
        var envelope = new Dictionary<string, object?>
        {
            ["requestId"] = _request?.RequestId,
            ["currentHost"] = _currentHost,
            ["hasPoeSession"] = _hasPoeSession,
            ["webView2Runtime"] = _runtimeVersion,
            ["containsCookieValues"] = false,
        };
        var element = JsonSerializer.SerializeToElement(value);
        foreach (var property in element.EnumerateObject())
            envelope[property.Name] = property.Value.Clone();
        if (_serverMode)
        {
            WriteServerMessage(envelope);
            _requestCompletion?.TrySetResult(true);
            return;
        }
        try
        {
            var parent = Path.GetDirectoryName(_resultPath!);
            if (!string.IsNullOrWhiteSpace(parent)) Directory.CreateDirectory(parent);
            File.WriteAllText(
                _resultPath!,
                JsonSerializer.Serialize(envelope, new JsonSerializerOptions { WriteIndented = true }),
                new UTF8Encoding(false)
            );
        }
        catch
        {
            _status.Text += "（結果ファイルの保存には失敗しました）";
        }
    }

    private static void WriteServerMessage(object value)
    {
        Console.WriteLine(JsonSerializer.Serialize(value));
        Console.Out.Flush();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            _sessionCookieValue = null;
            _httpClient.Dispose();
        }
        base.Dispose(disposing);
    }
}
