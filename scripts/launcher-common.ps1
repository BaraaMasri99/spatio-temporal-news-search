# Shared Windows launcher settings and process ownership checks.
$projectRoot = Split-Path -Parent $PSScriptRoot
$launcherDir = Join-Path $projectRoot 'data\cache\launcher'
$stateFile = Join-Path $launcherDir 'state.json'
$lockFile = Join-Path $launcherDir 'launcher.lock'
$esUrl = 'http://127.0.0.1:9200'

# Serialize start and stop operations using an exclusive file handle, so simultaneous calls cannot overwrite PID state.
function Enter-LauncherLock {
    New-Item -ItemType Directory -Path $launcherDir -Force | Out-Null
    try {
        return [IO.File]::Open($lockFile, 'OpenOrCreate', 'ReadWrite', 'None')
    } catch {
        throw "Cannot acquire the launcher lock. Another start or stop may be running. $lockFile"
    }
}

function Exit-LauncherLock($Lock) {
    if ($null -ne $Lock) {
        $Lock.Dispose()
        Remove-Item -LiteralPath $lockFile -ErrorAction SilentlyContinue
    }
}

# Locate docker.exe and the optional Desktop executable using PATH and the two Windows installation locations.
function Find-Docker {
    $desktopDirs = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop'),
        (Join-Path $env:ProgramFiles 'Docker\Docker')
    )
    $cli = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $cliPath = if ($cli) { $cli.Source } else { $null }
    if (-not $cliPath) {
        foreach ($directory in $desktopDirs) {
            $candidate = Join-Path $directory 'resources\bin\docker.exe'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                $cliPath = $candidate
                break
            }
        }
    }
    if (-not $cliPath) {
        throw 'Docker CLI was not found. Install Docker Desktop for Windows, or add its resources\bin directory to PATH.'
    }
    # Also support a custom Desktop installation whose CLI is on PATH.
    $desktopDirs += Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $cliPath))
    $desktop = $null
    foreach ($directory in $desktopDirs) {
        if ($directory) {
            $candidate = Join-Path $directory 'Docker Desktop.exe'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                $desktop = $candidate
                break
            }
        }
    }
    return @{ Cli = $cliPath; Desktop = $desktop }
}

# These commands use fixed arguments (or numeric PIDs/container IDs). The
# working directory is supplied separately, so paths with spaces work.
function Invoke-LauncherCommand([string]$Executable, [string[]]$Arguments, [int]$TimeoutSeconds = 15) {
    $startInfo = New-Object Diagnostics.ProcessStartInfo
    $startInfo.FileName = $Executable
    $startInfo.Arguments = $Arguments -join ' '
    $startInfo.WorkingDirectory = $projectRoot
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $process = [Diagnostics.Process]::Start($startInfo)
    try {
        $output = $process.StandardOutput.ReadToEndAsync()
        $errors = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            throw "Command timed out after $TimeoutSeconds seconds: $Executable $($Arguments -join ' ')"
        }
        return @{ ExitCode = $process.ExitCode; Output = $output.Result.Trim(); Error = $errors.Result.Trim() }
    } finally {
        if (-not $process.HasExited) { $process.Kill() }
        $process.Dispose()
    }
}

function Invoke-Docker([string[]]$Arguments, [int]$TimeoutSeconds = 30) {
    $result = Invoke-LauncherCommand $docker.Cli $Arguments $TimeoutSeconds
    if ($result.ExitCode -ne 0) {
        throw "Docker $($Arguments -join ' ') failed. $($result.Error) $($result.Output)"
    }
    return $result.Output
}

function Assert-LocalDocker {
    # Do not send Compose commands to a remote Docker context.
    $endpoint = Invoke-Docker @('context', 'inspect', '--format', '{{.Endpoints.docker.Host}}')
    if ($endpoint -notlike 'npipe:////./pipe/*' -or
        ($env:DOCKER_HOST -and $env:DOCKER_HOST -notlike 'npipe:////./pipe/*')) {
        throw 'The launcher requires a local Windows Docker Desktop context. Select the local Linux-container context first.'
    }
}

function Test-PortInUse([int]$PortNumber) {
    $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    return [bool]($listeners | Where-Object Port -eq $PortNumber)
}

function Read-LauncherState {
    if (-not (Test-Path -LiteralPath $stateFile)) { return $null }
    try {
        $state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
        if ($state.processId -le 0 -or $state.port -lt 1 -or $state.port -gt 65535 -or
            -not $state.startTicks -or -not $state.executable) {
            throw 'Invalid process record.'
        }
        return $state
    } catch {
        throw "Invalid launcher state in $stateFile. Inspect it before removing it. $($_.Exception.Message)"
    }
}

# PID alone can be reused by Windows. Compare the executable and start time before acting on a recorded process.
function Get-OwnedProcess($State) {
    if ($null -eq $State) { return $null }
    $process = Get-Process -Id $State.processId -ErrorAction SilentlyContinue
    if ($process -and -not $process.HasExited -and
        [string]$process.StartTime.ToUniversalTime().Ticks -eq $State.startTicks -and
        $process.Path -eq $State.executable) {
        return $process
    }
    return $null
}

function Stop-OwnedProcess($State) {
    $process = Get-OwnedProcess $State
    if ($process) {
        # Windows virtual-environment Python can be a redirector with a child.
        # Kill only the validated launcher's process tree, never a process by port/name.
        $result = Invoke-LauncherCommand (Join-Path $env:SystemRoot 'System32\taskkill.exe') @('/PID', [string]$process.Id, '/T', '/F')
        if ($result.ExitCode -ne 0 -and (Get-OwnedProcess $State)) {
            throw "Could not stop launcher process $($process.Id). $($result.Output) $($result.Error)"
        }
        Write-Host "Stopped the launcher-owned application (PID $($process.Id))."
    } else {
        Write-Host 'No launcher-owned application is running.'
    }
    if (Test-Path -LiteralPath $stateFile) { Remove-Item -LiteralPath $stateFile }
}
