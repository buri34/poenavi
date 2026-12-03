param(
    [string]$OutputPath = "build\webview2-trade-helper",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$projectRoot = Join-Path $repoRoot "tools\PoENaviWebView2LoginPoc"
$projectFile = Join-Path $projectRoot "PoENaviWebView2LoginPoc.csproj"
$programFile = Join-Path $projectRoot "Program.cs"
$output = [IO.Path]::GetFullPath((Join-Path $repoRoot $OutputPath))
$helper = Join-Path $output "PoENaviWebView2LoginPoc.exe"
$stamp = Join-Path $output "source.sha256"

$sourceStamp = @(
    "Program.cs $((Get-FileHash -Algorithm SHA256 -LiteralPath $programFile).Hash)"
    "PoENaviWebView2LoginPoc.csproj $((Get-FileHash -Algorithm SHA256 -LiteralPath $projectFile).Hash)"
    "build_webview2_trade_helper.ps1 $((Get-FileHash -Algorithm SHA256 -LiteralPath $PSCommandPath).Hash)"
) -join "`n"

if (-not $Force -and
    (Test-Path -LiteralPath $helper -PathType Leaf) -and
    (Test-Path -LiteralPath $stamp -PathType Leaf) -and
    ((Get-Content -LiteralPath $stamp -Raw).Trim() -eq $sourceStamp.Trim())) {
    Write-Host "WebView2 trade helper is up to date: $helper"
    return
}

$dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
if (-not $dotnet) {
    throw ".NET 8 SDK is required to build the WebView2 trade helper"
}
$dotnetPath = $dotnet.Source
if (-not ((& $dotnetPath --list-sdks) -match "^8\.")) {
    throw ".NET 8 SDK is required to build the WebView2 trade helper"
}

$temporaryOutput = "$output.building-$PID"
Remove-Item -LiteralPath $temporaryOutput -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $temporaryOutput -Force | Out-Null
try {
    & $dotnetPath publish $projectFile `
        --configuration Release `
        --runtime win-x64 `
        --self-contained true `
        -p:PublishSingleFile=true `
        -p:IncludeNativeLibrariesForSelfExtract=true `
        -p:DebugType=None `
        -p:DebugSymbols=false `
        --output $temporaryOutput
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to publish the WebView2 trade helper"
    }
    $temporaryHelper = Join-Path $temporaryOutput "PoENaviWebView2LoginPoc.exe"
    if (-not (Test-Path -LiteralPath $temporaryHelper -PathType Leaf)) {
        throw "WebView2 trade helper executable was not published"
    }
    Set-Content `
        -LiteralPath (Join-Path $temporaryOutput "source.sha256") `
        -Value $sourceStamp `
        -Encoding ascii
    Remove-Item -LiteralPath $output -Recurse -Force -ErrorAction SilentlyContinue
    Move-Item -LiteralPath $temporaryOutput -Destination $output
}
finally {
    Remove-Item -LiteralPath $temporaryOutput -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "WebView2 trade helper published: $helper"
