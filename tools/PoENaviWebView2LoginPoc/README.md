# PoENavi WebView2 login proof of concept

This Windows-only helper keeps the official Path of Exile login inside a
dedicated Microsoft Edge WebView2 profile. PoENavi can use that same browser
session for authenticated, read-only Trade2 search and fetch requests.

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

When launched by PoENavi for price search, the helper stays hidden while a
valid session exists. If login has expired, it reveals the same WebView2 login
window and resumes the pending read-only request after login. The request/result
handoff files contain the search query and sanitized listing data, but no cookie,
whisper, or hideout-travel token values.

The helper allowlist contains only login-state management plus Trade2
`search`/`fetch`. It never calls the Trade2 whisper endpoint or changes game
state.

## Fixed inputs

- Target framework: `.NET 8` Windows Forms
- WebView2 SDK: `Microsoft.Web.WebView2 1.0.4370.26`
- Browser runtime: installed Evergreen WebView2 Runtime

`run_dev.bat` publishes the helper before PoENavi starts and reuses it while the
source SHA-256 values are unchanged. Release builds publish a self-contained
single-file Windows helper and bundle it with PoENavi. Authenticated requests
launch that prebuilt executable directly; they do not invoke PowerShell or
`dotnet publish`.

## Upstream references

- WebView2 user data folders:
  <https://learn.microsoft.com/microsoft-edge/webview2/concepts/user-data-folder>
- WebView2 Runtime distribution and detection:
  <https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution>
- CookieManager.GetCookiesAsync:
  <https://learn.microsoft.com/dotnet/api/microsoft.web.webview2.core.corewebview2cookiemanager.getcookiesasync>
- Package versions:
  <https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/index.json>
