# Repository launcher: install, build, run, dev, download_models, or ps-plugin. Both --port and -Port work.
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
  .\run.ps1 install
  .\run.ps1 build
  .\run.ps1 run [--port 8030]
  .\run.ps1 buildrun [--port 8030]
  .\run.ps1 dev [--port 5173] [--api-port 8030]
  .\run.ps1 download_models
  .\run.ps1 ps-plugin [--port 8030]

No command defaults to run. Development --port is the browser UI port.
Port defaults come from config.json (server.port and server.devPort).
PowerShell-style -Port and -ApiPort are also supported.
install sets up backend, frontend and local AI dependencies (auto CUDA/CPU).
build produces the release frontend bundle in frontend\dist for run to serve.
buildrun rebuilds that bundle and then serves it, like build followed by run.
Model weights are downloaded separately with download_models.
ps-plugin starts the Photoshop patch API sidecar (ps-plugin\start-server.ps1).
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
if ($command -notin 'install', 'build', 'run', 'buildrun', 'dev', 'download_models', 'ps-plugin') {
    throw "Unknown command '$command'. Use .\run.ps1 --help."
}
if ($command -in 'install', 'build', 'download_models' -and ($port -or $apiPort)) {
    throw "$command does not accept port options."
}
if ($command -ne 'dev' -and $apiPort) {
    throw '--api-port is only supported by dev.'
}
if ($command -eq 'dev' -and $port -and $port -eq $apiPort) {
    throw 'The UI and API ports must be different. Set --api-port to another port.'
}

$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$frontend = Join-Path $root 'frontend'
if ($command -eq 'install') {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw 'npm is missing. Install Node.js 20+ and reopen PowerShell.'
    }
    if (-not (Test-Path $python)) {
        if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
            throw 'Python is missing. Install Python 3.11+ and reopen PowerShell.'
        }
        Write-Host 'Creating .venv...'
        & python -m venv (Join-Path $root '.venv')
        if ($LASTEXITCODE -ne 0) { throw "Python environment creation failed (exit $LASTEXITCODE)." }
        if (-not (Test-Path $python)) { throw "Python environment creation did not produce $python." }
    }

    $torchVariant = 'cpu'
    if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        $gpuInfo = (& nvidia-smi 2>$null) -join "`n"
        if ($LASTEXITCODE -ne 0) {
            Write-Warning 'nvidia-smi failed; using CPU PyTorch wheels.'
        }
        elseif ($gpuInfo -match 'CUDA Version:\s*(\d+)\.(\d+)') {
            $cudaVersion = [version]"$($Matches[1]).$($Matches[2])"
            if ($cudaVersion -ge [version]'12.8') { $torchVariant = 'cu128' }
            else { Write-Warning "Driver supports CUDA $cudaVersion, below 12.8; using CPU PyTorch wheels." }
        }
        else { Write-Warning 'Could not determine driver CUDA support; using CPU PyTorch wheels.' }
    }
    Write-Host "Installing PyTorch ($torchVariant)..."
    $installedTorch = & $python -c "import importlib.metadata, importlib.util; print(importlib.metadata.version('torch') if importlib.util.find_spec('torch') else '')"
    if ($LASTEXITCODE -ne 0) { throw "PyTorch installation check failed (exit $LASTEXITCODE)." }
    $torchArguments = @('-m', 'pip', 'install', '--upgrade')
    if ($installedTorch -and -not ([string]$installedTorch).Trim().EndsWith("+$torchVariant")) {
        $torchArguments += '--force-reinstall'
    }
    & $python @torchArguments --index-url "https://download.pytorch.org/whl/$torchVariant" 'torch>=2.10' torchvision
    if ($LASTEXITCODE -ne 0) { throw "PyTorch dependency install failed (exit $LASTEXITCODE)." }
    & $python -m pip install -r (Join-Path $root 'backend\requirements.txt') -r (Join-Path $root 'backend\requirements-vision.txt')
    if ($LASTEXITCODE -ne 0) { throw "Backend dependency install failed (exit $LASTEXITCODE)." }

    Push-Location $frontend
    try {
        npm ci --include=dev
        if ($LASTEXITCODE -ne 0) { throw "Frontend dependency install failed (exit $LASTEXITCODE)." }
    }
    finally { Pop-Location }
    Write-Host 'All dependencies installed. Run .\run.ps1 download_models to prefetch model weights.'
    return
}

function Install-FrontendDependencies {
    Push-Location $frontend
    try {
        if (-not (Test-Path 'node_modules')) {
            npm ci
            if ($LASTEXITCODE -ne 0) { throw "Frontend dependency install failed (exit $LASTEXITCODE)." }
        }
    }
    finally { Pop-Location }
}

function Build-Frontend {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw 'npm is missing. Install Node.js 20+ and reopen PowerShell.'
    }
    Install-FrontendDependencies
    Push-Location $frontend
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend build failed (exit $LASTEXITCODE)." }
    }
    finally { Pop-Location }
}

if ($command -eq 'build') {
    Build-Frontend
    Write-Host "Frontend build ready in $(Join-Path $frontend 'dist')."
    return
}
if ($command -eq 'ps-plugin') {
    $sidecarArguments = @{}
    if ($port) { $sidecarArguments['Port'] = $port }
    & (Join-Path $root 'ps-plugin\start-server.ps1') @sidecarArguments
    return
}
if (-not (Test-Path $python)) {
    throw 'Python environment missing. Run: .\run.ps1 install'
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

Push-Location (Join-Path $root 'backend')
try {
    $defaultsJson = & $python -m app.config --server
    if ($LASTEXITCODE -ne 0) { throw 'Configuration validation failed. Check config.json.' }
    $defaults = ($defaultsJson -join "`n") | ConvertFrom-Json
}
finally { Pop-Location }
if (-not $port) {
    if ($command -eq 'dev') { $port = $defaults.devPort }
    else { $port = $defaults.port }
}
if (-not $apiPort) { $apiPort = $defaults.port }
if ($command -eq 'dev' -and $port -eq $apiPort) {
    throw 'The UI and API ports must be different. Set --api-port to another port.'
}

if ($command -eq 'dev') {
    Install-FrontendDependencies
}
elseif ($command -eq 'buildrun') {
    Build-Frontend
    Write-Host "Frontend build ready in $(Join-Path $frontend 'dist')."
}
elseif (-not (Test-Path (Join-Path $frontend 'dist\index.html'))) {
    Write-Host 'No frontend build found; building it now (use .\run.ps1 build to rebuild).'
    Build-Frontend
}

if ($command -in 'run', 'buildrun') {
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
