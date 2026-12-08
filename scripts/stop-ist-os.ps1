[CmdletBinding()]
param()

$ErrorActionPreference = "SilentlyContinue"

$Ports = @(8000, 8001, 3000)

function Stop-ProcessTreeById {
    param(
        [int]$ProcessId,
        [string]$Label
    )
    if ($ProcessId -le 0) { return }
    $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if (-not $proc) { return }
    Write-Host "Stopping $Label (PID $ProcessId - $($proc.ProcessName))..." -ForegroundColor Yellow
    & taskkill.exe /PID $ProcessId /T /F | Out-Null
}

foreach ($port in $Ports) {
    $connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($connections) {
        $pids = $connections | Select-Object -ExpandProperty OwningProcess -Unique
        foreach ($pidVal in $pids) {
            Stop-ProcessTreeById -ProcessId $pidVal -Label "port $port listener"
        }
    } else {
        Write-Host "No listener found on port $port." -ForegroundColor DarkGray
    }
}

$workerProcs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -and $_.CommandLine -match "ist_workers\.main" -and $_.Name -match "^(python|uv)"
}

if ($workerProcs) {
    foreach ($wp in $workerProcs) {
        Stop-ProcessTreeById -ProcessId ([int]$wp.ProcessId) -Label "ist_workers"
    }
} else {
    Write-Host "No ist_workers process found." -ForegroundColor DarkGray
}

Write-Host "Local IST OS app processes stopped (Docker containers left intact)." -ForegroundColor Cyan
