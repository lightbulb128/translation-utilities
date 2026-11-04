# Starts the sidecar the Photoshop plugin talks to (it only needs ComfyUI;
# no workspace folder is involved). Ctrl+C stops it.
param(
    [int]$Port = 8010
)

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = 'python'
}

$status = & curl.exe -s -o NUL -m 3 -w "%{http_code}" "http://127.0.0.1:$Port/api/patch/health"
if ($status -eq '200') {
    Write-Host "Sidecar already running on http://127.0.0.1:$Port"
    return
}

Write-Host "Starting the ComfyUI text-removal sidecar on http://127.0.0.1:$Port ..."
Push-Location (Join-Path $root 'backend')
try {
    & $python -m app.patch_api --port $Port
}
finally {
    Pop-Location
}
