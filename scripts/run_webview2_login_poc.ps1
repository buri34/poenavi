param(
    [string]$ResultPath = "",
    [string]$BrowserRequestPath = "",
    [switch]$Server
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$projectSource = Join-Path $repoRoot "tools\PoENaviWebView2LoginPoc"
$projectFile = Join-Path $projectSource "PoENaviWebView2LoginPoc.csproj"
$desktop = [Environment]::GetFolderPath("Desktop")
if (-not $ResultPath) {
    $ResultPath = Join-Path $desktop "poenavi-webview2-login-result.json"
}
$ResultPath = [IO.Path]::GetFullPath($ResultPath)
if ($BrowserRequestPath) {
    $BrowserRequestPath = [IO.Path]::GetFullPath($BrowserRequestPath)
    if (-not (Test-Path -LiteralPath $BrowserRequestPath -PathType Leaf)) {
        throw "Browser request file not found: $BrowserRequestPath"
    }
}
$logPath = if ($Server) {
    Join-Path $env:LOCALAPPDATA "PoENavi\WebView2TradeServer.log"
} elseif ($BrowserRequestPath) {
    Join-Path (Split-Path -Parent $ResultPath) "poenavi-webview2-runner.log"
} else {
    Join-Path $desktop "poenavi-webview2-login-poc.log"
}
$logParent = Split-Path -Parent $logPath
if ($logParent -and -not (Test-Path -LiteralPath $logParent)) {
    New-Item -ItemType Directory -Path $logParent -Force | Out-Null
}

function Write-RunLog([string]$Message) {
    $line = "[$(Get-Date -Format o)] $Message"
    Add-Content -LiteralPath $logPath -Value $line -Encoding UTF8
    if (-not $Server) { Write-Host $Message }
}

function Write-FailureResult(
    [string]$Status,
    [string]$Stage,
    [string]$ErrorType,
    [string[]]$Missing = @()
) {
    if ($Server) {
        [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
        [Console]::WriteLine((([ordered]@{
            eventName = "ready"
            ok = $false
            status = $Status
            stage = $Stage
            errorType = $ErrorType
            containsCookieValues = $false
        }) | ConvertTo-Json -Compress))
        return
    }
    if (-not $BrowserRequestPath) { return }
    $result = [ordered]@{
        status = $Status
        stage = $Stage
        errorType = $ErrorType
        containsCookieValues = $false
    }
    if ($Missing.Count -gt 0) { $result["missing"] = @($Missing) }
    $parent = Split-Path -Parent $ResultPath
    if ($parent -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ResultPath -Encoding UTF8
}

Set-Content -LiteralPath $logPath -Value "PoENavi WebView2 Login PoC" -Encoding UTF8
$missing = @()
$dotnetCommand = Get-Command dotnet -ErrorAction SilentlyContinue
$dotnetCandidates = @()
if ($dotnetCommand) { $dotnetCandidates += $dotnetCommand.Source }
if ($env:ProgramFiles) {
    $dotnetCandidates += Join-Path $env:ProgramFiles "dotnet\dotnet.exe"
}
if ($env:LOCALAPPDATA) {
    $dotnetCandidates += Join-Path $env:LOCALAPPDATA "Microsoft\dotnet\dotnet.exe"
}
$dotnetPath = $dotnetCandidates |
    Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } |
    Select-Object -First 1
if (-not $dotnetPath) {
    $missing += ".NET 8 SDK"
} else {
    $sdks = & $dotnetPath --list-sdks
    if (-not ($sdks -match "^8\.")) { $missing += ".NET 8 SDK" }
}

$runtimeGuid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
$runtimeKeys = @(
    "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$runtimeGuid",
    "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$runtimeGuid",
    "HKCU:\Software\Microsoft\EdgeUpdate\Clients\$runtimeGuid"
)
$runtimeVersion = ""
foreach ($key in $runtimeKeys) {
    if (Test-Path -LiteralPath $key) {
        $candidate = (Get-ItemProperty -LiteralPath $key -Name pv -ErrorAction SilentlyContinue).pv
        if ($candidate -and $candidate -ne "0.0.0.0") {
            $runtimeVersion = $candidate
            break
        }
    }
}
if (-not $runtimeVersion) { $missing += "Microsoft Edge WebView2 Runtime" }
if (-not (Test-Path -LiteralPath $projectFile -PathType Leaf)) {
    $missing += "WebView2 PoC source"
}
if ($missing.Count -gt 0) {
    Write-RunLog "不足: $($missing -join ', ')"
    Write-RunLog "tools\PoENaviWebView2LoginPoc\setup_webview2_login_poc.bat を先に実行してください。"
    Write-FailureResult `
        -Status "prerequisite_error" `
        -Stage "prerequisite" `
        -ErrorType "MissingPrerequisite" `
        -Missing $missing
    if (-not $BrowserRequestPath -and -not $Server) { Read-Host "Enterキーで閉じます" }
    exit 2
}

Write-RunLog ".NET SDK: $((& $dotnetPath --version).Trim())"
Write-RunLog "WebView2 Runtime: $runtimeVersion"
$localRoot = Join-Path $env:TEMP ("PoENavi-WebView2LoginPoc-" + [Guid]::NewGuid().ToString("N"))
$localProject = Join-Path $localRoot "source"
$output = Join-Path $localRoot "publish"
$runStage = "source_copy"
New-Item -ItemType Directory -Path $localProject -Force | Out-Null

try {
    Copy-Item -LiteralPath (Join-Path $projectSource "Program.cs") -Destination $localProject
    Copy-Item -LiteralPath $projectFile -Destination $localProject
    $sourceFiles = @("Program.cs", "PoENaviWebView2LoginPoc.csproj")
    foreach ($file in $sourceFiles) {
        $sourceHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $projectSource $file)).Hash
        $localHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $localProject $file)).Hash
        if ($sourceHash -ne $localHash) { throw "Source copy hash mismatch: $file" }
        Write-RunLog "SOURCE_SHA256 $sourceHash $file"
    }

    $runStage = "publish"
    if ($Server) {
        & $dotnetPath publish (Join-Path $localProject "PoENaviWebView2LoginPoc.csproj") `
            --configuration Release `
            --runtime win-x64 `
            --self-contained false `
            --output $output 2>&1 | Add-Content -LiteralPath $logPath -Encoding UTF8
    } else {
        & $dotnetPath publish (Join-Path $localProject "PoENaviWebView2LoginPoc.csproj") `
            --configuration Release `
            --runtime win-x64 `
            --self-contained false `
            --output $output 2>&1 | Tee-Object -FilePath $logPath -Append
    }
    if ($LASTEXITCODE -ne 0) { throw "WebView2 PoC build failed" }

    $helper = Join-Path $output "PoENaviWebView2LoginPoc.exe"
    $helperDll = Join-Path $output "PoENaviWebView2LoginPoc.dll"
    if (-not (Test-Path -LiteralPath $helper -PathType Leaf)) {
        throw "WebView2 PoC executable was not built"
    }
    if (-not (Test-Path -LiteralPath $helperDll -PathType Leaf)) {
        throw "WebView2 PoC assembly was not built"
    }
    $helperHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $helper).Hash
    Write-RunLog "HELPER_SHA256 $helperHash PoENaviWebView2LoginPoc.exe"
    Write-RunLog "Result: $ResultPath"
    if (Test-Path -LiteralPath $ResultPath -PathType Leaf) {
        Remove-Item -LiteralPath $ResultPath -Force
    }
    if ($Server) {
        $runStage = "helper_server"
        [Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
        [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
        $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
        & $dotnetPath $helperDll --server
        $helperExitCode = $LASTEXITCODE
    } else {
        $helperArguments = @("--result", "`"$ResultPath`"")
        if ($BrowserRequestPath) {
            $helperArguments += @("--browser-request", "`"$BrowserRequestPath`"")
        }
        $runStage = "helper"
        $helperProcess = Start-Process `
            -FilePath $helper `
            -ArgumentList $helperArguments `
            -Wait `
            -PassThru
        $helperExitCode = $helperProcess.ExitCode
    }
    if ($helperExitCode -ne 0) {
        throw "WebView2 PoC exited with code $helperExitCode"
    }
    if ($Server) {
        Write-RunLog "WebView2 resident server finished."
    } elseif ($BrowserRequestPath -and (Test-Path -LiteralPath $ResultPath -PathType Leaf)) {
        Write-RunLog "WebView2 browser request result was created."
    } elseif (Test-Path -LiteralPath $ResultPath -PathType Leaf) {
        Write-RunLog "WebView2 PoC result:"
        Get-Content -LiteralPath $ResultPath -Raw | Tee-Object -FilePath $logPath -Append
    } else {
        Write-RunLog "WARNING: WebView2 PoC result file was not created."
    }
    Write-RunLog "WebView2 PoC finished. Result: $ResultPath"
}
catch {
    Write-RunLog "ERROR: $($_.Exception.Message)"
    Write-FailureResult `
        -Status "launcher_error" `
        -Stage $runStage `
        -ErrorType ($_.Exception.GetType().Name)
    if (-not $BrowserRequestPath -and -not $Server) { Read-Host "Enterキーで閉じます" }
    exit 1
}
finally {
    if (Test-Path -LiteralPath $localRoot) {
        $removed = $false
        for ($attempt = 1; $attempt -le 5; $attempt++) {
            try {
                Remove-Item -LiteralPath $localRoot -Recurse -Force -ErrorAction Stop
                $removed = $true
                break
            }
            catch {
                if ($attempt -lt 5) { Start-Sleep -Milliseconds 300 }
            }
        }
        if (-not $removed) {
            Write-RunLog "WARNING: Temporary build folder remains: $localRoot"
        }
    }
}

if (-not $BrowserRequestPath -and -not $Server) { Read-Host "Enterキーで閉じます" }
