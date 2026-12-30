param(
    [ValidateRange(1, 5000)]
    [int]$BatchSize = 200,
    [switch]$SkipIngestion
)

$ErrorActionPreference = "Stop"
$BackendDirectory = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $BackendDirectory "venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    throw "SIGNAL virtual-environment Python was not found at '$Python'. Create backend\venv and install backend\requirements.txt first."
}

Push-Location $BackendDirectory
try {
    $Arguments = @("scripts/run_signal_pipeline.py", "--batch-size", "$BatchSize")
    if (-not $SkipIngestion) {
        $Arguments += "--ingest"
    }

    Write-Host "Starting SIGNAL refresh (batch size: $BatchSize; include due ingestion: $(-not $SkipIngestion))." -ForegroundColor Cyan
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "SIGNAL refresh failed with exit code $LASTEXITCODE. Review the worker output above."
    }
    Write-Host "SIGNAL refresh completed. Check source health and recommendation job status in the dashboard." -ForegroundColor Green
}
finally {
    Pop-Location
}
