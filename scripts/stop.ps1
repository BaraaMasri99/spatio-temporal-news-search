[CmdletBinding()]
param([switch]$StopDocker)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'launcher-common.ps1')

$lock = $null
try {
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
