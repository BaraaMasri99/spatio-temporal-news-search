[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$Port = 8000,
    [ValidateRange(10, 900)][int]$StartupTimeoutSeconds = 180,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$portSpecified = $PSBoundParameters.ContainsKey('Port')
. (Join-Path $PSScriptRoot 'launcher-common.ps1')

# Verify the existing environment and approved assets before starting services; the Python check reads pinned versions and cache metadata.
function Assert-PythonEnvironment {
    Write-Host 'Checking the project Python 3.11 environment and local NLP assets...'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'Missing .venv\Scripts\python.exe. Follow the README Python 3.11 environment setup first.'
    }
    # Read the approved revisions and cache locations directly from the project.
    @'
import hashlib
import json
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

if sys.version_info[:2] != (3, 11):
    sys.exit(f"Expected Python 3.11 in .venv; found {sys.version.split()[0]}")

problems = []
for line in Path("requirements.txt").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if not line or line.startswith(("#", "--")):
        continue
    name, _, expected = line.partition("==")
    try:
        installed = version(name)
    except PackageNotFoundError:
        installed = "missing"
    if installed != expected:
        problems.append(f"{name}: expected {expected}, found {installed}")
if problems:
    sys.exit("\n".join(problems))

from src.extraction.embeddings import MODEL_CACHE, MODEL_NAME, MODEL_REVISION
from src.extraction.geocoder import GAZETTEER, GAZETTEER_INFO

if not GAZETTEER.is_file() or not GAZETTEER_INFO.is_file():
    sys.exit("GeoNames cache missing. Copy the team's gazetteer files or follow README SCRUMIR-10 setup.")
info = json.loads(GAZETTEER_INFO.read_text(encoding="utf-8"))
with GAZETTEER.open("rb") as source:
    if hashlib.file_digest(source, "sha256").hexdigest() != info.get("gazetteer_sha256"):
        sys.exit("GeoNames cache checksum mismatch. Restore the team's matching gazetteer files.")

snapshot = MODEL_CACHE / ("models--" + MODEL_NAME.replace("/", "--")) / "snapshots" / MODEL_REVISION
required = ("config.json", "modules.json", "tokenizer_config.json", "1_Pooling/config.json")
if (not all((snapshot / file).is_file() for file in required)
        or not any((snapshot / file).is_file() for file in ("model.safetensors", "pytorch_model.bin"))
        or not any((snapshot / file).is_file() for file in ("tokenizer.json", "vocab.txt"))):
    sys.exit("Pinned MiniLM cache incomplete. Follow the README SCRUMIR-14 model preparation command.")
print(f"Python {sys.version.split()[0]}, pinned packages and NLP assets verified.")
'@ | & $python -
    if ($LASTEXITCODE -ne 0) {
        throw 'Environment check failed. See the message above. Use .\.venv\Scripts\python.exe -m pip install -r requirements.txt for missing or mismatched packages.'
    }
    & $python -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'pip check failed. Repair the pinned .venv dependencies using the README.' }
}

# Probe the engine itself so a running Desktop GUI is not mistaken for a ready Linux engine.
function Test-DockerEngine {
    try {
        $result = Invoke-LauncherCommand $docker.Cli @('info', '--format', '{{.OSType}}') 10
    } catch {
        return $false
    }
    if ($result.ExitCode -ne 0) { return $false }
    if ($result.Output -ne 'linux') { throw 'Switch Docker Desktop to Linux containers.' }
    return $true
}

function Assert-ElasticsearchPort {
    if (Test-PortInUse 9200) {
        $container = Invoke-Docker @('compose', 'ps', '--status', 'running', '-q', 'elasticsearch')
        if (-not $container -or (Invoke-Docker @('compose', 'port', 'elasticsearch', '9200')) -ne '127.0.0.1:9200') {
            throw 'Port 9200 is already occupied by something other than this Compose service. Inspect the listener with netstat -ano or Docker Desktop.'
        }
        Write-Host 'Port 9200 is already published by the project Elasticsearch container.'
    }
}

# Start or reuse the local Compose service, wait for real server readiness and confirm the full Reuters index exists.
function Start-Elasticsearch {
    Write-Host "Docker CLI: $($docker.Cli)"
    if ($docker.Desktop) { Write-Host "Docker Desktop: $($docker.Desktop)" }
    Assert-LocalDocker
    if (-not (Test-DockerEngine)) {
        if (Test-PortInUse 9200) { throw 'Port 9200 is occupied while Docker Engine is unavailable. Resolve the conflict before launching Docker.' }
        if (-not (Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
            if (-not $docker.Desktop) { throw 'Docker Desktop executable was not found. Install or open Docker Desktop and retry.' }
            Write-Host 'Starting Docker Desktop...'
            Start-Process -FilePath $docker.Desktop -WindowStyle Hidden
        } else {
            Write-Host 'Docker Desktop is running. Waiting for its engine...'
        }
        $deadline = [DateTime]::UtcNow.AddSeconds($StartupTimeoutSeconds)
        while (-not (Test-DockerEngine)) {
            if ([DateTime]::UtcNow -ge $deadline) { throw 'Docker Engine did not become reachable. Open Docker Desktop and check its status.' }
            Start-Sleep -Seconds 2
        }
    }
    Write-Host 'Docker Engine is reachable.'
    Assert-ElasticsearchPort
    Write-Host 'Starting the project Elasticsearch service...'
    # Keep the existing container and its data volume when it is already present.
    Invoke-Docker @('compose', 'up', '-d', '--no-recreate', 'elasticsearch') 600 | Out-Host
    $container = Invoke-Docker @('compose', 'ps', '-q', 'elasticsearch')
    if (-not $container) { throw 'Compose did not return an Elasticsearch container.' }

    Write-Host 'Waiting for Elasticsearch 8.19.26 to become healthy...'
    $deadline = [DateTime]::UtcNow.AddSeconds($StartupTimeoutSeconds)
    try {
        while ($true) {
            $healthStatus = Invoke-Docker @('inspect', '--format', '{{.State.Health.Status}}', $container)
            if ($healthStatus -eq 'healthy') {
                try {
                    $info = Invoke-RestMethod "$esUrl/" -TimeoutSec 5
                    $health = Invoke-RestMethod "$esUrl/_cluster/health" -TimeoutSec 5
                } catch {
                    $health = $null
                }
                if ($health) {
                    if ($info.version.number -ne '8.19.26' -or $health.number_of_nodes -ne 1) {
                        throw 'Expected the local single-node Elasticsearch 8.19.26 server.'
                    }
                    if (-not $health.timed_out -and $health.status -in @('green', 'yellow')) { break }
                }
            }
            if ($healthStatus -eq 'unhealthy' -or [DateTime]::UtcNow -ge $deadline) {
                throw "Elasticsearch failed readiness (container health: $healthStatus)."
            }
            Start-Sleep -Seconds 3
        }
    } catch {
        try { Invoke-Docker @('compose', 'ps') | Out-Host } catch { Write-Warning $_.Exception.Message }
        try { Invoke-Docker @('compose', 'logs', '--tail', '50', 'elasticsearch') | Out-Host } catch { Write-Warning $_.Exception.Message }
        throw
    }
    Write-Host "Elasticsearch is healthy ($($health.status))."

    try {
        $count = (Invoke-RestMethod "$esUrl/reuters21578/_count" -TimeoutSec 10).count
    } catch {
        throw 'The reuters21578 index is unavailable. Follow the README first-time index build instructions, then retry. The launcher does not rebuild data.'
    }
    if ($count -ne 21578) {
        throw "The Reuters index contains $count of 21578 articles. Inspect the indexing summary and README rebuild instructions before deciding whether to rebuild."
    }
    Write-Host "Reuters index ready ($count articles)."
}

# Check the owned FastAPI process, static frontend and actual API responses before opening the browser.
function Confirm-Application($Process) {
    $deadline = [DateTime]::UtcNow.AddSeconds($StartupTimeoutSeconds)
    Write-Host 'Waiting for FastAPI and the frontend...'
    while ($true) {
        if ($Process.HasExited) { throw "FastAPI exited before readiness. Check $stderrLog." }
        try {
            $schema = Invoke-RestMethod "$baseUrl/openapi.json" -TimeoutSec 5
            if ($schema.info.title -eq 'Spatio-temporal Reuters news search' -and $schema.paths.'/search') { break }
        } catch { }
        if ([DateTime]::UtcNow -ge $deadline) { throw "FastAPI did not become ready at $baseUrl. Check $stderrLog." }
        Start-Sleep -Seconds 2
    }

    # The existing FastAPI static mount serves the actual frontend and its
    # relative fetch URLs on the same origin, with no second HTTP process.
    $page = Invoke-WebRequest $frontendUrl -UseBasicParsing -TimeoutSec 10
    $asset = Invoke-WebRequest "$baseUrl/app.js" -UseBasicParsing -TimeoutSec 10
    if ($page.StatusCode -ne 200 -or $asset.StatusCode -ne 200 -or $page.Content -notmatch 'search-form') {
        throw "Frontend files were not served correctly at $frontendUrl."
    }
    $suggestions = Invoke-RestMethod "$baseUrl/autocomplete?q=coc" -TimeoutSec 15
    # Warm and verify MiniLM as well as BM25 before declaring the application ready.
    Write-Host 'Checking semantic retrieval (the first MiniLM load may take a while)...'
    $search = Invoke-RestMethod "$baseUrl/search" -Method Post -ContentType 'application/json' -Body '{"text":"cocoa","variant":"D","limit":1}' -TimeoutSec $StartupTimeoutSeconds
    $places = Invoke-RestMethod "$baseUrl/georeferences" -Method Post -ContentType 'application/json' -Body '{}' -TimeoutSec 15
    $timeline = Invoke-RestMethod "$baseUrl/timeline" -Method Post -ContentType 'application/json' -Body '{}' -TimeoutSec 15
    if (-not $suggestions.suggestions.Count -or -not $search.results.Count -or -not $places.places.Count -or
        $timeline.buckets.Count -ne 237 -or ($timeline.buckets | Measure-Object count -Sum).Sum -ne 21578) {
        throw 'The application answered HTTP requests, but the four service readiness checks did not return the expected Reuters data.'
    }
    if ($Process.HasExited) { throw 'FastAPI stopped during readiness checks.' }
    Write-Host 'Frontend and all four REST services are reachable.'
}

$lock = $null
$createdState = $null
$createdProcess = $null
$ready = $false
$locationPushed = $false
try {
    if ($Port -eq 9200) { throw 'Port 9200 is reserved for Elasticsearch. Choose a different application port.' }
    $lock = Enter-LauncherLock
    Push-Location -LiteralPath $projectRoot
    $locationPushed = $true
    $python = Join-Path $projectRoot '.venv\Scripts\python.exe'
    $stdoutLog = Join-Path $launcherDir 'backend.stdout.log'
    $stderrLog = Join-Path $launcherDir 'backend.stderr.log'
    if (Test-Path -LiteralPath (Join-Path $projectRoot 'frontend\index.html') -PathType Leaf) {
        $frontendPath = '/'
    } elseif (Test-Path -LiteralPath (Join-Path $projectRoot 'frontend\index.htm') -PathType Leaf) {
        $frontendPath = '/index.htm'
    } else {
        throw 'Frontend entry file missing. Expected frontend\index.html or frontend\index.htm.'
    }

    $state = Read-LauncherState
    $process = Get-OwnedProcess $state
    if ($process) {
        if ($portSpecified -and $state.port -ne $Port) { throw "Launcher already owns an application on port $($state.port). Run scripts\stop.ps1 before changing ports." }
        $Port = $state.port
        Write-Host "Reusing launcher-owned application (PID $($process.Id), port $Port)."
    } else {
        if ($state) { Remove-Item -LiteralPath $stateFile }
        if (Test-PortInUse $Port) {
            if ($portSpecified) { throw "Port $Port is already in use. Choose another port with -Port. No existing process was stopped." }
            # Ask Windows for a free loopback port, then check it again before launching.
            $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
            try {
                $listener.Start()
                $Port = $listener.LocalEndpoint.Port
            } finally {
                $listener.Stop()
            }
            Write-Host "Default port 8000 is occupied. Using available port $Port."
        }
    }
    $baseUrl = "http://127.0.0.1:$Port"
    $frontendUrl = "$baseUrl$frontendPath"

    Assert-PythonEnvironment
    $docker = Find-Docker
    Start-Elasticsearch
    if (-not $process) {
        if (Test-PortInUse $Port) { throw "Port $Port became occupied during startup. Choose another port." }
        Write-Host "Starting FastAPI and its static frontend on port $Port..."
        $previousUrl = $env:ELASTICSEARCH_URL
        $previousOffline = $env:HF_HUB_OFFLINE
        try {
            $env:ELASTICSEARCH_URL = $esUrl
            $env:HF_HUB_OFFLINE = '1'
            $createdProcess = Start-Process -FilePath $python -ArgumentList @('-m', 'uvicorn', 'src.api.main:app', '--host', '127.0.0.1', '--port', [string]$Port) -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog -PassThru
        } finally {
            $env:ELASTICSEARCH_URL = $previousUrl
            $env:HF_HUB_OFFLINE = $previousOffline
        }
        $createdState = [ordered]@{
            processId = $createdProcess.Id
            startTicks = [string]$createdProcess.StartTime.ToUniversalTime().Ticks
            executable = $createdProcess.Path
            port = $Port
        }
        $createdState | ConvertTo-Json | Set-Content -LiteralPath $stateFile -Encoding UTF8
        $process = $createdProcess
    }
    Confirm-Application $process
    $ready = $true
    Write-Host "Application ready: $frontendUrl"
    Write-Host "API documentation: $baseUrl/docs"
    Write-Host "Logs: $launcherDir"
    Write-Host 'To shut down the application, run scripts\stop.ps1.'
    if (-not $NoBrowser) {
        try { Start-Process $frontendUrl } catch { Write-Warning "Could not open the default browser. Open $frontendUrl manually." }
    }
} finally {
    # Ctrl+C during startup and failed readiness clean up the newly launched
    # application. Successful startup leaves it running after this script exits.
    try {
        if (-not $ready -and $createdState) {
            Stop-OwnedProcess $createdState
        } elseif (-not $ready -and $createdProcess -and -not $createdProcess.HasExited) {
            # Handles an interruption between Start-Process and saving its state.
            Stop-OwnedProcess @{
                processId = $createdProcess.Id
                startTicks = [string]$createdProcess.StartTime.ToUniversalTime().Ticks
                executable = $createdProcess.Path
                port = $Port
            }
        }
    } finally {
        if ($locationPushed) { Pop-Location }
        Exit-LauncherLock $lock
    }
}
