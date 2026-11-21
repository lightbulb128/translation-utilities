# Installs the panel into Photoshop's per-user UXP plugin folder, so it loads at
# startup with no UXP Developer Tool and no Creative Cloud round-trip.
#
# Two things have to be true for Photoshop to pick it up (both come from its own
# UXP log, %APPDATA%\Adobe\Adobe Photoshop <ver>\Logs\UXPLogs_*.log):
#
#  1. the panel lives in the folder it calls the "user fallback plugins folder":
#       %APPDATA%\Adobe\UXP\Plugins\External\<plugin-id>\
#  2. the plugin cache at %APPDATA%\Adobe\UXP\PluginsInfo\v1\PS.json must not be
#     readable. That file is written by Adobe's Universal Plugin Installer and
#     lists only Creative-Cloud-installed plugins; when it is readable Photoshop
#     trusts it ("Zero plugins found in user's PluginsInfo file") and never scans
#     the fallback folder. When it is unreadable Photoshop rebuilds the list from
#     the fallback folders every launch.
#
# So this script keeps PS.json as a *directory* (with an explanation inside). A
# directory can never be written or read as that cache file, which keeps the
# fallback scan switched on across reboots.
param(
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$pluginId = 'com.local.translation-utilities.comfypatch'
$source = $PSScriptRoot
$target = Join-Path $env:APPDATA "Adobe\UXP\Plugins\External\$pluginId"
$infoDir = Join-Path $env:APPDATA 'Adobe\UXP\PluginsInfo\v1'
$infoFile = Join-Path $infoDir 'PS.json'

# UXP parses manifest.json and the panel scripts as raw UTF-8 and chokes on a
# leading byte-order mark ("Manifest has invalid JSON" in the UXP log). Windows
# PowerShell's `Set-Content -Encoding UTF8` writes one, PowerShell 7's does not,
# so the text has to go through .NET to stay BOM-free on both.
function Write-Utf8NoBom([string]$Path, [string]$Text) {
    [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

function Disable-PluginCache {
    if (Test-Path $infoFile -PathType Container) { return }
    if (-not (Test-Path $infoDir)) { New-Item -ItemType Directory -Path $infoDir -Force | Out-Null }
    if (Test-Path $infoFile) { Remove-Item $infoFile -Force }
    New-Item -ItemType Directory -Path $infoFile | Out-Null
    $readme = @(
        'This is intentionally a directory, not a file.',
        '',
        'Photoshop otherwise keeps its UXP plugin cache here (written by Adobe''s',
        'Universal Plugin Installer). When that cache exists it lists only',
        'Creative-Cloud-installed plugins, and Photoshop then stops scanning',
        '%APPDATA%\Adobe\UXP\Plugins\External - which is where the unpacked',
        'Local Text Removal panel lives.',
        '',
        'Run ps-plugin\install.ps1 -Uninstall to remove this and restore a normal',
        'cache file.'
    ) -join "`r`n"
    Write-Utf8NoBom (Join-Path $infoFile 'README.txt') $readme
}

function Restore-PluginCache {
    if (-not (Test-Path $infoFile -PathType Container)) { return }
    Remove-Item $infoFile -Recurse -Force
    Write-Utf8NoBom $infoFile '{"plugins":[]}'
}

if ($Uninstall) {
    if (Test-Path $target) {
        Remove-Item $target -Recurse -Force
        Write-Host "Removed $target"
    }
    else {
        Write-Host "Nothing to remove at $target"
    }
    Restore-PluginCache
    Write-Host 'Restart Photoshop to unload it.'
    return
}

$root = Split-Path -Parent $source
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
Push-Location (Join-Path $root 'backend')
try {
    $defaultsJson = & $python -m app.config --server
    if ($LASTEXITCODE -ne 0) { throw 'Configuration validation failed. Check config.json.' }
    $defaults = ($defaultsJson -join "`n") | ConvertFrom-Json
}
finally { Pop-Location }

if (Test-Path $target) { Remove-Item $target -Recurse -Force }
New-Item -ItemType Directory -Path $target | Out-Null

foreach ($item in @('manifest.json', 'index.html', 'main.js', 'styles.css', 'lib', 'icons')) {
    $from = Join-Path $source $item
    if (-not (Test-Path $from)) { throw "missing $from" }
    Copy-Item -Path $from -Destination $target -Recurse -Force
}

$server = "http://127.0.0.1:$($defaults.port)" | ConvertTo-Json -Compress
Write-Utf8NoBom (Join-Path $target 'lib\connection.js') "window.LocalPatchDefaultServer = $server;"
$manifestPath = Join-Path $target 'manifest.json'
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$manifest.requiredPermissions.network.domains = @(
    $manifest.requiredPermissions.network.domains
    foreach ($hostName in @('localhost', '127.0.0.1')) {
        "${hostName}:$($defaults.port)"
        "http://${hostName}:$($defaults.port)"
        "http://${hostName}:$($defaults.port)/api/"
    }
) | Select-Object -Unique
Write-Utf8NoBom $manifestPath ($manifest | ConvertTo-Json -Depth 20)

# A manifest Photoshop cannot parse silently vanishes from the Plugins menu, so
# fail loudly here instead of leaving a broken install behind.
$written = [System.IO.File]::ReadAllBytes($manifestPath)
if ($written.Length -eq 0 -or $written[0] -ne 0x7B) {
    throw "Wrote an unreadable manifest.json (BOM or empty) to $manifestPath"
}
try { [void]((Get-Content -LiteralPath $manifestPath -Raw) | ConvertFrom-Json) }
catch { throw "Wrote an invalid manifest.json to $manifestPath" }

Disable-PluginCache

$count = (Get-ChildItem $target -Recurse -File).Count
Write-Host "Installed $pluginId -> $target ($count files)"
Write-Host "Plugin cache disabled at $infoFile (kept as a directory so Photoshop scans the folder each launch)"
Write-Host 'Restart Photoshop, then use Plugins -> Local Text Removal.'
Write-Host 'Remember to start the sidecar: ps-plugin\start-server.ps1'
Write-Host 'After editing the plugin, re-run this script and restart Photoshop.'
