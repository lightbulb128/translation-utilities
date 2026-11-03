# Runs the whole app as a single local service on http://127.0.0.1:8000
$ErrorActionPreference = 'Stop'

$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "Python environment missing. Run: python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt"
}

$index = Join-Path $root 'frontend\dist\index.html'
if (-not (Test-Path $index)) {
    Write-Host 'Building frontend (first run only)...'
    Push-Location (Join-Path $root 'frontend')
    try {
        npm install
        npm run build
    }
    finally { Pop-Location }
}

Write-Host 'Serving http://127.0.0.1:8000  (Ctrl+C to stop)'
Push-Location (Join-Path $root 'backend')
try {
    & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
}
finally { Pop-Location }
