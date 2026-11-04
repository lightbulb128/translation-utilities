# Installs the panel into Photoshop's per-user UXP plugin folder, so it loads at
# startup with no UXP Developer Tool and no Creative Cloud round-trip.
#
# Photoshop's own log names this folder on every launch:
#   upic::Loading plugins from user fallback plugins folder:
#     %APPDATA%\Adobe\UXP\Plugins\External
param(
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$pluginId = 'com.local.translation-utilities.comfypatch'
$source = $PSScriptRoot
$target = Join-Path $env:APPDATA "Adobe\UXP\Plugins\External\$pluginId"

if ($Uninstall) {
    if (Test-Path $target) {
        Remove-Item $target -Recurse -Force
        Write-Host "Removed $target"
        Write-Host 'Restart Photoshop to unload it.'
    }
    else {
        Write-Host "Nothing to remove at $target"
    }
    return
}

if (Test-Path $target) { Remove-Item $target -Recurse -Force }
New-Item -ItemType Directory -Path $target | Out-Null

foreach ($item in @('manifest.json', 'index.html', 'main.js', 'styles.css', 'lib', 'icons')) {
    $from = Join-Path $source $item
    if (-not (Test-Path $from)) { throw "missing $from" }
    Copy-Item -Path $from -Destination $target -Recurse -Force
}

$count = (Get-ChildItem $target -Recurse -File).Count
Write-Host "Installed $pluginId -> $target ($count files)"
Write-Host 'Restart Photoshop, then use Plugins -> ComfyUI Text Removal.'
Write-Host 'Remember to start the sidecar: ps-plugin\start-server.ps1'
Write-Host 'After editing the plugin, re-run this script and restart Photoshop.'
