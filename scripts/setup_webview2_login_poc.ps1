$ErrorActionPreference = "Stop"

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Host "winget が見つかりません。以下を公式サイトから導入してください。"
    Write-Host ".NET 8 SDK: https://dotnet.microsoft.com/download/dotnet/8.0"
    Write-Host "WebView2 Runtime: https://developer.microsoft.com/microsoft-edge/webview2/consumer/"
    Read-Host "Enterキーで閉じます"
    exit 2
}

$needsDotnet = $true
$dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
if ($dotnet) {
    $dotnetPath = $dotnet.Source
    $needsDotnet = -not ((& $dotnetPath --list-sdks) -match "^8\.")
}
if ($needsDotnet) {
    winget install --id Microsoft.DotNet.SDK.8 --exact --source winget `
        --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw ".NET 8 SDK setup failed" }
}

$runtimeGuid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
$runtimeKeys = @(
    "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$runtimeGuid",
    "HKCU:\Software\Microsoft\EdgeUpdate\Clients\$runtimeGuid"
)
$hasRuntime = $false
foreach ($key in $runtimeKeys) {
    if (Test-Path -LiteralPath $key) {
        $version = (Get-ItemProperty -LiteralPath $key -Name pv -ErrorAction SilentlyContinue).pv
        if ($version -and $version -ne "0.0.0.0") { $hasRuntime = $true }
    }
}
if (-not $hasRuntime) {
    winget install --id Microsoft.EdgeWebView2Runtime --exact --source winget `
        --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw "WebView2 Runtime setup failed" }
}

Write-Host "前提の導入が完了しました。run_webview2_login_poc.bat を実行してください。"
Read-Host "Enterキーで閉じます"
