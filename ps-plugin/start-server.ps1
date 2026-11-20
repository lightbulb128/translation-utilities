# Starts the local-model sidecar the Photoshop plugin talks to.
# No workspace folder is involved. Ctrl+C stops it.
param(
    [ValidateRange(0, 65535)]
    [int]$Port = 0
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = 'python'
}

Push-Location (Join-Path $root 'backend')
try {
    $defaultsJson = & $python -m app.config --server
    if ($LASTEXITCODE -ne 0) { throw 'Configuration validation failed. Check config.json.' }
    $defaults = ($defaultsJson -join "`n") | ConvertFrom-Json
}
finally { Pop-Location }
if (-not $Port) { $Port = $defaults.port }

$health = $null
try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/patch/health" -TimeoutSec 6 -ErrorAction Stop
}
catch {
    if ($_.Exception.Response) {
        throw "An incompatible server is using port $Port. Stop it before starting the local inpainting sidecar."
    }
}
if ($null -ne $health) {
    if ($health.engine -ne 'local-inpaint' -or $health.protocolVersion -ne 4) {
        throw "An old or incompatible sidecar is using port $Port. Stop that process, then run this script again."
    }
    Write-Host "Photoshop API already running on http://127.0.0.1:$Port (main backend or sidecar)"
    return
}

Write-Host "Starting the local inpainting sidecar on http://127.0.0.1:$Port ..."
Push-Location (Join-Path $root 'backend')
try {
    & $python -m app.patch_api --port $Port
    if ($LASTEXITCODE -ne 0) { throw "Sidecar failed (exit $LASTEXITCODE)." }
}
finally {
    Pop-Location
}
