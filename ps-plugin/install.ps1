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

function Disable-PluginCache {
    if (Test-Path $infoFile -PathType Container) { return }
    if (-not (Test-Path $infoDir)) { New-Item -ItemType Directory -Path $infoDir -Force | Out-Null }
    if (Test-Path $infoFile) { Remove-Item $infoFile -Force }
    New-Item -ItemType Directory -Path $infoFile | Out-Null
    @(
        'This is intentionally a directory, not a file.',
        '',
        'Photoshop otherwise keeps its UXP plugin cache here (written by Adobe''s',
        'Universal Plugin Installer). When that cache exists it lists only',
        'Creative-Cloud-installed plugins, and Photoshop then stops scanning',
        '%APPDATA%\Adobe\UXP\Plugins\External - which is where the unpacked',
        'ComfyUI Text Removal panel lives.',
        '',
        'Run ps-plugin\install.ps1 -Uninstall to remove this and restore a normal',
        'cache file.'
    ) | Set-Content -Path (Join-Path $infoFile 'README.txt') -Encoding UTF8
}

function Restore-PluginCache {
    if (-not (Test-Path $infoFile -PathType Container)) { return }
    Remove-Item $infoFile -Recurse -Force
    Set-Content -Path $infoFile -Value '{"plugins":[]}' -Encoding UTF8 -NoNewline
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

if (Test-Path $target) { Remove-Item $target -Recurse -Force }
New-Item -ItemType Directory -Path $target | Out-Null

foreach ($item in @('manifest.json', 'index.html', 'main.js', 'styles.css', 'lib', 'icons')) {
    $from = Join-Path $source $item
    if (-not (Test-Path $from)) { throw "missing $from" }
    Copy-Item -Path $from -Destination $target -Recurse -Force
}

Disable-PluginCache

$count = (Get-ChildItem $target -Recurse -File).Count
Write-Host "Installed $pluginId -> $target ($count files)"
Write-Host "Plugin cache disabled at $infoFile (kept as a directory so Photoshop scans the folder each launch)"
Write-Host 'Restart Photoshop, then use Plugins -> ComfyUI Text Removal.'
Write-Host 'Remember to start the sidecar: ps-plugin\start-server.ps1'
Write-Host 'After editing the plugin, re-run this script and restart Photoshop.'
