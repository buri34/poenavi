param(
    [Parameter(Mandatory = $true)]
    [string]$OutputPath
)

$ErrorActionPreference = "Stop"
$sourceTag = "v5.1.3"
$archiveSha256 = "82a9158a9a1ead1ef4f6d6099679501b142b202abd12bf12f017347d78d75e3d"
$updaterSha256 = "bb36610c284994c8fff43031c6aea96b459d841a7915584bc16c1315401c0515"
$repository = if ([string]::IsNullOrWhiteSpace($env:GITHUB_REPOSITORY)) {
    "buri34/poenavi"
} else {
    $env:GITHUB_REPOSITORY
}

$work = Join-Path (
    [System.IO.Path]::GetTempPath()
) ("poenavi-emergency-updater-" + [System.Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $work | Out-Null
$archivePath = Join-Path $work "PoENavi.zip"

gh release download $sourceTag `
    --repo $repository `
    --pattern "PoENavi.zip" `
    --dir $work
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $archivePath -PathType Leaf)) {
    throw "Failed to download the pinned $sourceTag release archive"
}

$actualArchiveHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLower()
if ($actualArchiveHash -ne $archiveSha256) {
    throw "Pinned release archive SHA-256 mismatch: expected=$archiveSha256 actual=$actualArchiveHash"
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
        throw "Pinned release archive does not contain PoENaviUpdater.exe"
    }
    [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destination, $true)
}
finally {
    $archive.Dispose()
}

$actualUpdaterHash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLower()
if ($actualUpdaterHash -ne $updaterSha256) {
    Remove-Item -LiteralPath $destination -Force -ErrorAction SilentlyContinue
    throw "Pinned updater SHA-256 mismatch: expected=$updaterSha256 actual=$actualUpdaterHash"
}

Write-Output "Prepared verified emergency updater: $destination"
