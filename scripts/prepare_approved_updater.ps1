param(
    [Parameter(Mandatory = $true)]
    [string]$OutputPath,
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$manifestPath = Join-Path $PSScriptRoot "approved_updater.json"
& $Python (Join-Path $PSScriptRoot "verify_approved_updater.py") --manifest $manifestPath
if ($LASTEXITCODE -ne 0) {
    throw "Approved updater source verification failed"
}
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$repository = if ([string]::IsNullOrWhiteSpace($env:GITHUB_REPOSITORY)) {
    "buri34/poenavi"
} else {
    $env:GITHUB_REPOSITORY
}

$work = Join-Path (
    [System.IO.Path]::GetTempPath()
) ("poenavi-approved-updater-" + [System.Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $work | Out-Null
$archivePath = Join-Path $work "PoENavi.zip"

try {
    gh release download $manifest.binary_source_tag `
        --repo $repository `
        --pattern "PoENavi.zip" `
        --dir $work
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $archivePath -PathType Leaf)) {
        throw "Failed to download the approved $($manifest.binary_source_tag) release archive"
    }

    $actualArchiveHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLower()
    if ($actualArchiveHash -ne $manifest.archive_sha256) {
        throw "Approved release archive SHA-256 mismatch: expected=$($manifest.archive_sha256) actual=$actualArchiveHash"
    }

    $destination = [System.IO.Path]::GetFullPath($OutputPath)
    $destinationParent = Split-Path -Parent $destination
    New-Item -ItemType Directory -Path $destinationParent -Force | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [System.IO.Compression.ZipFile]::OpenRead($archivePath)
    try {
        $entry = $archive.Entries | Where-Object {
            $_.FullName.Replace("\", "/") -eq "PoENavi/PoENaviUpdater.exe"
        } | Select-Object -First 1
        if ($null -eq $entry) {
            throw "Approved release archive does not contain PoENaviUpdater.exe"
        }
        [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destination, $true)
    }
    finally {
        $archive.Dispose()
    }

    $actualUpdaterHash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLower()
    if ($actualUpdaterHash -ne $manifest.updater_sha256) {
        Remove-Item -LiteralPath $destination -Force -ErrorAction SilentlyContinue
        throw "Approved updater SHA-256 mismatch: expected=$($manifest.updater_sha256) actual=$actualUpdaterHash"
    }

    Write-Output "Prepared verified approved updater: $destination"
}
finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
