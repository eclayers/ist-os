[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LocalBin = Join-Path $env:USERPROFILE ".local\bin"
if (($env:PATH -split ";") -notcontains $LocalBin) {
    $env:PATH = "$LocalBin;$env:PATH"
}

Set-Location -LiteralPath $RepoRoot

Write-Host "Ensuring Docker parity stack is running..." -ForegroundColor Cyan
docker compose -f infra/docker/docker-compose.dev.yml up -d
if ($LASTEXITCODE -ne 0) {
    throw "Failed to start Docker parity stack (exit code $LASTEXITCODE)."
}

$Services = @(
    @{
        Title   = "IST OS - API (8000)"
        Command = "`$Host.UI.RawUI.WindowTitle = 'IST OS - API (8000)'; uv run --package ist-api uvicorn ist_api.main:app --host 0.0.0.0 --port 8000"
    },
    @{
        Title   = "IST OS - Anon Pulse (8001)"
        Command = "`$Host.UI.RawUI.WindowTitle = 'IST OS - Anon Pulse (8001)'; uv run --package ist-anon-pulse uvicorn ist_anon_pulse.main:app --host 0.0.0.0 --port 8001"
    },
    @{
        Title   = "IST OS - Workers"
        Command = "`$Host.UI.RawUI.WindowTitle = 'IST OS - Workers'; uv run --package ist-workers python -m ist_workers.main"
    },
    @{
        Title   = "IST OS - Web (3000)"
        Command = "`$Host.UI.RawUI.WindowTitle = 'IST OS - Web (3000)'; pnpm --filter @ist-os/web start"
    }
)

foreach ($svc in $Services) {
    Write-Host "Launching $($svc.Title)..." -ForegroundColor Green
    Start-Process powershell -WorkingDirectory $RepoRoot -ArgumentList "-NoExit", "-Command", $svc.Command
}

Write-Host "All 4 IST OS service windows launched." -ForegroundColor Cyan
