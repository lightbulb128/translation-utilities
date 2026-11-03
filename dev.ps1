# Development mode: API with auto-reload on :8000, Vite dev server on :5173
$ErrorActionPreference = 'Stop'

$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'

$api = Start-Process -FilePath $python `
    -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000', '--reload' `
    -WorkingDirectory (Join-Path $root 'backend') -PassThru -NoNewWindow

Write-Host "API started (pid $($api.Id)) - opening http://127.0.0.1:5173"
Push-Location (Join-Path $root 'frontend')
try {
    npm run dev
}
finally {
    Pop-Location
    if (-not $api.HasExited) { Stop-Process -Id $api.Id }
}
