param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

& "$PSScriptRoot\build_webview2_trade_helper.ps1" `
    -OutputPath "build\webview2-helper-pack-source" `
    -Force
if (-not (Test-Path "build\webview2-helper-pack-source\PoENaviWebView2LoginPoc.exe")) {
    throw "WebView2 helper was not published"
}

$packName = "PoENavi-WebView2Helper"
$packZip = "$packName.zip"
$packSha = "$packZip.sha256"
$packRoot = "build\webview2-helper-pack\$packName"
$helperRoot = "$packRoot\PoENaviWebView2LoginPoc"

Remove-Item -Recurse -Force "build\webview2-helper-pack" -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $helperRoot -Force | Out-Null
Copy-Item "build\webview2-helper-pack-source\*" $helperRoot -Recurse

$licenseRoot = "$packRoot\THIRD_PARTY_LICENSES"
New-Item -ItemType Directory -Path "$licenseRoot\.NET-8-runtime" -Force | Out-Null
New-Item -ItemType Directory -Path "$licenseRoot\Microsoft-WebView2-SDK-1.0.4370.26" -Force | Out-Null
Copy-Item "assets\licenses\dotnet-runtime-LICENSE.txt" "$licenseRoot\.NET-8-runtime\LICENSE.txt"
Copy-Item "assets\licenses\webview2-LICENSE.txt" "$licenseRoot\Microsoft-WebView2-SDK-1.0.4370.26\LICENSE.txt"
Copy-Item "assets\licenses\webview2-NOTICE.txt" "$licenseRoot\Microsoft-WebView2-SDK-1.0.4370.26\NOTICE.txt"

@"
# PoENavi WebView2 authenticated-search helper

This is an internal PoENavi component, not the PoENavi application.
It contains the self-contained Windows x64 helper used for authenticated,
read-only Path of Exile price searches. Microsoft Edge WebView2 Runtime is
required separately and is not included in this archive.
"@ | Set-Content -Path "$packRoot\README.md" -Encoding utf8

Remove-Item $packZip, $packSha -ErrorAction SilentlyContinue
$packCode = "import shutil; shutil.make_archive('$packName', 'zip', root_dir='build/webview2-helper-pack', base_dir='$packName')"
& $Python -c $packCode
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $packZip)) {
    throw "WebView2 helper pack was not created"
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path $packZip))
try {
    $entries = @($archive.Entries | ForEach-Object { $_.FullName.Replace("\", "/") })
    foreach ($requiredName in @(
        "PoENaviWebView2LoginPoc.exe",
        "source.sha256",
        "README.md",
        "THIRD_PARTY_LICENSES/.NET-8-runtime/LICENSE.txt",
        "THIRD_PARTY_LICENSES/Microsoft-WebView2-SDK-1.0.4370.26/LICENSE.txt",
        "THIRD_PARTY_LICENSES/Microsoft-WebView2-SDK-1.0.4370.26/NOTICE.txt"
    )) {
        if (-not ($entries | Where-Object { $_ -match "(^|/)$([regex]::Escape($requiredName))$" })) {
            throw "WebView2 helper pack audit failed: missing $requiredName"
        }
    }
    $unsafeEntries = @($entries | Where-Object {
        $_ -match "(^|/)\.\.(/|$)" -or $_ -match "^[A-Za-z]:" -or $_.StartsWith("/")
    })
    if ($unsafeEntries.Count -gt 0) {
        throw "WebView2 helper pack audit failed: unsafe paths: $($unsafeEntries -join ', ')"
    }
    $helperEntry = $archive.Entries | Where-Object {
        $_.FullName.Replace("\", "/") -match "(^|/)PoENaviWebView2LoginPoc\.exe$"
    } | Select-Object -First 1
    if ($null -eq $helperEntry -or $helperEntry.Length -gt 192MB) {
        throw "WebView2 helper pack audit failed: helper exceeds 192 MiB"
    }
}
finally {
    $archive.Dispose()
}

$packHash = (Get-FileHash $packZip -Algorithm SHA256).Hash.ToLower()
Set-Content -Path $packSha -Value "$packHash  $packZip" -Encoding ascii
Write-Output "Built immutable WebView2 helper pack"
Write-Output "  ZIP: $((Resolve-Path $packZip).Path)"
Write-Output "  SHA256: $packHash"
