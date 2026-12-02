using System.Text;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace PoENavi.WebView2LoginPoc;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        Application.Run(new LoginForm(ResultPathFrom(args)));
    }

    private static string ResultPathFrom(string[] args)
    {
        for (var index = 0; index + 1 < args.Length; index++)
        {
            if (args[index] == "--result")
                return Path.GetFullPath(args[index + 1]);
        }

        return Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            "poenavi-webview2-login-result.json"
        );
    }
}

internal sealed class LoginForm : Form
{
    private const string TradeHome = "https://www.pathofexile.com/trade2";

    private readonly string _resultPath;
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

    internal LoginForm(string resultPath)
    {
        _resultPath = resultPath;
        Text = "PoENavi WebView2 ログイン検証";
        MinimumSize = new Size(960, 680);
        Size = new Size(1180, 820);
        StartPosition = FormStartPosition.CenterScreen;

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
            if (_lastStatus == "starting")
                SaveResult("closed_before_check");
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
                    SaveResult("navigation_error", eventArgs.WebErrorStatus.ToString());
                    return;
                }

                if (_currentHost.EndsWith("pathofexile.com", StringComparison.OrdinalIgnoreCase))
                    await CheckLoginAsync(automatic: true);
                else
                {
                    _status.Text = "外部ログイン画面です。ログイン操作を続けてください。";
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
            SaveResult("initialization_error", exception.GetType().Name);
        }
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
        if (_webView.CoreWebView2 is null)
            return;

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
                _status.Text = "PoEログインを確認できました。状況をコピーして共有できます。";
                _status.ForeColor = Color.DarkGreen;
                SaveResult("logged_in");
            }
            else
            {
                _status.ForeColor = SystemColors.ControlText;
                _status.Text = automatic
                    ? "PoE公式サイトでログインしてください。"
                    : "POESESSIDを確認できませんでした。ログイン完了後に再確認してください。";
                SaveResult("not_logged_in");
            }
        }
        catch (Exception exception)
        {
            _status.Text = $"ログイン状態を確認できませんでした: {exception.GetType().Name}";
            SaveResult("cookie_check_error", exception.GetType().Name);
        }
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
            "※ Cookie値は含まれていません",
        });
        Clipboard.SetText(text);
        _status.Text = "診断情報をコピーしました。このまま貼り付けて共有できます。";
    }

    private void SaveResult(string status, string? errorType = null)
    {
        _lastStatus = status;
        try
        {
            var parent = Path.GetDirectoryName(_resultPath);
            if (!string.IsNullOrWhiteSpace(parent))
                Directory.CreateDirectory(parent);
            var json = JsonSerializer.Serialize(new
            {
                schema = 1,
                status,
                currentHost = _currentHost,
                hasPoeSession = _hasPoeSession,
                webView2Runtime = _runtimeVersion,
                errorType,
                checkedAtUtc = DateTimeOffset.UtcNow,
                containsCookieValues = false,
            }, new JsonSerializerOptions { WriteIndented = true });
            File.WriteAllText(_resultPath, json, new UTF8Encoding(false));
        }
        catch
        {
            _status.Text += "（結果ファイルの保存には失敗しました）";
        }
    }
}
