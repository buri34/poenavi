# PoENavi WebView2 login proof of concept

This Windows-only helper verifies whether Path of Exile's Epic Games login can
complete inside Microsoft Edge WebView2. It does not perform a hideout travel
request yet.

## Run from a Windows mirror

1. Double-click `tools\PoENaviWebView2LoginPoc\run_webview2_login_poc.bat`.
2. If prerequisites are reported missing, run
   `tools\PoENaviWebView2LoginPoc\setup_webview2_login_poc.bat` once, then run
   the first file again.
3. Sign in through the official Path of Exile page in the WebView2 window.
4. Click `ログイン状態を確認`.
5. Click `状況をコピー` and paste the diagnostic into the Discord thread.

The helper stores its persistent browser profile under
`%LOCALAPPDATA%\PoENavi\WebView2TradeProfile`. The result JSON and build log are
written to the Windows desktop. Cookie values are never written to either file
or copied to the clipboard.

## Fixed inputs

- Target framework: `.NET 8` Windows Forms
- WebView2 SDK: `Microsoft.Web.WebView2 1.0.4370.26`
- Browser runtime: installed Evergreen WebView2 Runtime

The runner copies the two source files to a unique local temporary directory,
verifies their SHA-256 hashes, builds there, runs the helper, and removes only
that temporary directory after exit.

## Upstream references

- WebView2 user data folders:
  <https://learn.microsoft.com/microsoft-edge/webview2/concepts/user-data-folder>
- WebView2 Runtime distribution and detection:
  <https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution>
- CookieManager.GetCookiesAsync:
  <https://learn.microsoft.com/dotnet/api/microsoft.web.webview2.core.corewebview2cookiemanager.getcookiesasync>
- Package versions:
  <https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/index.json>
