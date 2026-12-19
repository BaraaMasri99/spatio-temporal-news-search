[CmdletBinding()]
param([switch]$StopDocker)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'launcher-common.ps1')

$lock = $null
try {
    # Share the launcher's lock and identity check so shutdown targets only the process it recorded.
    $lock = Enter-LauncherLock
    Stop-OwnedProcess (Read-LauncherState)
    if ($StopDocker) {
        $docker = Find-Docker
        Assert-LocalDocker
        Write-Host 'Stopping the project Elasticsearch service (its data volume is retained)...'
        Invoke-Docker @('compose', 'stop', 'elasticsearch') 120 | Out-Host
    }
    Write-Host 'Docker Desktop remains running.'
} finally {
    Exit-LauncherLock $lock
}
