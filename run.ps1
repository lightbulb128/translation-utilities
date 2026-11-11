# Repository launcher: run, dev, or download_models. Both --port and -Port work.
$ErrorActionPreference = 'Stop'

$command = 'run'
$port = 0
$apiPort = 0
$arguments = @($args)
if ($arguments.Count -gt 0 -and -not ([string]$arguments[0]).StartsWith('-')) {
    $command = [string]$arguments[0]
    $arguments = @($arguments | Select-Object -Skip 1)
}
for ($i = 0; $i -lt $arguments.Count; $i++) {
    $option = [string]$arguments[$i]
    if ($option -in '--help', '-h', '-?') {
        Write-Host @'
Usage:
  .\run.ps1 run [--port 8030]
  .\run.ps1 dev [--port 5173] [--api-port 8000]
  .\run.ps1 download_models

No command defaults to run. Development --port is the browser UI port.
PowerShell-style -Port and -ApiPort are also supported.
'@
        return
    }
    if ($option -notin '--port', '-Port', '--api-port', '-ApiPort') {
        throw "Unknown option '$option'. Use .\run.ps1 --help."
    }
    $i++
    $value = 0
    if ($i -ge $arguments.Count -or
        -not [int]::TryParse([string]$arguments[$i], [ref]$value) -or
        $value -lt 1 -or $value -gt 65535) {
        throw "$option requires a port between 1 and 65535."
    }
    if ($option -in '--port', '-Port') { $port = $value }
    else { $apiPort = $value }
}
if ($command -notin 'run', 'dev', 'download_models') {
    throw "Unknown command '$command'. Use .\run.ps1 --help."
}
if ($command -eq 'download_models' -and ($port -or $apiPort)) {
    throw 'download_models does not accept port options.'
}
if ($command -ne 'dev' -and $apiPort) {
    throw '--api-port is only supported by dev.'
}
if (-not $port) {
    if ($command -eq 'dev') { $port = 5173 }
    else { $port = 8030 }
}
if (-not $apiPort) {
    if ($port -eq 8000) { $apiPort = 8001 }
    else { $apiPort = 8000 }
}
if ($command -eq 'dev' -and $port -eq $apiPort) {
    throw 'The UI and API ports must be different. Set --api-port to another port.'
}

$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "Python environment missing. Run: python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt"
}

if ($command -eq 'download_models') {
    Push-Location (Join-Path $root 'backend')
    try {
        & $python -m app.vision.download
        if ($LASTEXITCODE -ne 0) { throw "Model download failed (exit $LASTEXITCODE)." }
    }
    finally { Pop-Location }
    return
}

$frontend = Join-Path $root 'frontend'
if ($command -eq 'dev' -or -not (Test-Path (Join-Path $frontend 'dist\index.html'))) {
    Push-Location $frontend
    try {
        if (-not (Test-Path 'node_modules')) {
            npm ci
            if ($LASTEXITCODE -ne 0) { throw "Frontend dependency install failed (exit $LASTEXITCODE)." }
        }
        if ($command -eq 'run') {
            Write-Host 'Building frontend (first run only)...'
            npm run build
            if ($LASTEXITCODE -ne 0) { throw "Frontend build failed (exit $LASTEXITCODE)." }
        }
    }
    finally { Pop-Location }
}

if ($command -eq 'run') {
    Write-Host "Serving http://127.0.0.1:$port  (Ctrl+C to stop)"
    Push-Location (Join-Path $root 'backend')
    try {
        & $python -m uvicorn app.main:app --host 127.0.0.1 --port $port
        if ($LASTEXITCODE -ne 0) { throw "Server failed (exit $LASTEXITCODE)." }
    }
    finally { Pop-Location }
    return
}

# Refuse an occupied API port rather than accidentally proxying another service.
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $apiPort)
try { $listener.Start() }
finally { $listener.Stop() }

$api = $null
$previousApiTarget = $env:VITE_API_TARGET
function Stop-DevelopmentProcess([int]$ProcessId) {
    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $ProcessId")
    $process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if ($null -ne $process) { Stop-Process -Id $ProcessId -Force }
    foreach ($child in $children) {
        Stop-DevelopmentProcess -ProcessId $child.ProcessId
    }
}
try {
    $api = Start-Process -FilePath $python `
        -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$apiPort", '--reload' `
        -WorkingDirectory (Join-Path $root 'backend') -PassThru -NoNewWindow

    Add-Type -AssemblyName System.Net.Http
    $client = [System.Net.Http.HttpClient]::new()
    $client.Timeout = [TimeSpan]::FromSeconds(1)
    try {
        $ready = $false
        $deadline = [DateTime]::UtcNow.AddSeconds(30)
        while ([DateTime]::UtcNow -lt $deadline) {
            if ($api.HasExited) { throw "Development API exited (exit $($api.ExitCode))." }
            try {
                $response = $client.GetAsync("http://127.0.0.1:$apiPort/api/health").GetAwaiter().GetResult()
                try { $ready = $response.IsSuccessStatusCode }
                finally { $response.Dispose() }
            }
            catch [System.Net.Http.HttpRequestException] { $ready = $false }
            catch [System.Threading.Tasks.TaskCanceledException] { $ready = $false }
            if ($ready) { break }
            Start-Sleep -Milliseconds 200
        }
        if (-not $ready) { throw "Development API did not become ready on port $apiPort within 30 seconds." }
    }
    finally { $client.Dispose() }

    $env:VITE_API_TARGET = "http://127.0.0.1:$apiPort"
    Write-Host "UI: http://127.0.0.1:$port  API: $env:VITE_API_TARGET  (Ctrl+C to stop)"
    Push-Location $frontend
    try {
        npm run dev -- --host 127.0.0.1 --port $port --strictPort
        if ($LASTEXITCODE -ne 0) { throw "Development UI failed (exit $LASTEXITCODE)." }
    }
    finally { Pop-Location }
}
finally {
    $env:VITE_API_TARGET = $previousApiTarget
    if ($null -ne $api -and -not $api.HasExited) {
        # Uvicorn --reload owns worker processes; stop only this launcher's tree.
        Stop-DevelopmentProcess -ProcessId $api.Id
    }
}
