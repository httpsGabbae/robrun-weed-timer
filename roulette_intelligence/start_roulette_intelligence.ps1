$ErrorActionPreference = "Stop"

$projectRootDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDirectory = Join-Path $projectRootDirectory "backend"
$frontendDirectory = Join-Path $projectRootDirectory "frontend"
$backendPythonExecutable = Join-Path $backendDirectory ".venv\Scripts\python.exe"
$frontendNodeModulesDirectory = Join-Path $frontendDirectory "node_modules"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  ROULETTE INTELLIGENCE - Local Platform Launcher" -ForegroundColor Cyan
Write-Host "  Live Recognition. Historical Intelligence. Performance." -ForegroundColor Gray
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

if (-not (Test-Path $backendPythonExecutable)) {
    Write-Host "[ERROR] Backend Python virtual environment is missing:" -ForegroundColor Red
    Write-Host "        Expected: $backendPythonExecutable" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Run these commands to install backend dependencies:" -ForegroundColor White
    Write-Host "  cd `"$backendDirectory`"" -ForegroundColor Gray
    Write-Host "  python -m venv .venv" -ForegroundColor Gray
    Write-Host "  .\.venv\Scripts\python.exe -m pip install -r requirements.txt" -ForegroundColor Gray
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

if (-not (Test-Path $frontendNodeModulesDirectory)) {
    Write-Host "[ERROR] Frontend node_modules directory is missing:" -ForegroundColor Red
    Write-Host "        Expected: $frontendNodeModulesDirectory" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Run these commands to install frontend dependencies:" -ForegroundColor White
    Write-Host "  cd `"$frontendDirectory`"" -ForegroundColor Gray
    Write-Host "  npm install" -ForegroundColor Gray
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

$backendServerUrl = "http://127.0.0.1:8765"
$frontendAppUrl = "http://127.0.0.1:5173"

Write-Host "[1/3] Starting FastAPI Backend API on $backendServerUrl ..." -ForegroundColor Green
$backendStartArguments = @(
    "-NoExit",
    "-Command",
    "Set-Location '$backendDirectory'; & '$backendPythonExecutable' -m uvicorn run_roulette_intelligence_api_server:app --host 127.0.0.1 --port 8765"
)
Start-Process powershell -ArgumentList $backendStartArguments -WorkingDirectory $backendDirectory

Write-Host "[2/3] Starting Vite React Frontend on $frontendAppUrl ..." -ForegroundColor Green
$frontendStartArguments = @(
    "-NoExit",
    "-Command",
    "Set-Location '$frontendDirectory'; npm run dev -- --host 127.0.0.1 --port 5173"
)
Start-Process powershell -ArgumentList $frontendStartArguments -WorkingDirectory $frontendDirectory

Write-Host "[3/3] Waiting for local servers to initialize..." -ForegroundColor Cyan
$maxWaitAttempts = 20
for ($attemptIndex = 1; $attemptIndex -le $maxWaitAttempts; $attemptIndex++) {
    Start-Sleep -Milliseconds 750
    try {
        $healthCheckResponse = Invoke-WebRequest -Uri "$backendServerUrl/docs" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($healthCheckResponse.StatusCode -eq 200) {
            break
        }
    } catch {
    }
}

Write-Host "Opening $frontendAppUrl in your default browser..." -ForegroundColor Green
Start-Process $frontendAppUrl

Write-Host ""
Write-Host "ROULETTE INTELLIGENCE is running locally." -ForegroundColor Cyan
Write-Host "  Dashboard : $frontendAppUrl" -ForegroundColor White
Write-Host "  API Docs  : $backendServerUrl/docs" -ForegroundColor White
Write-Host "  Note      : Use http://127.0.0.1:5173 or http://localhost:5173 for browser screen sharing." -ForegroundColor Gray
Write-Host "  Close the two opened terminal windows to stop both servers." -ForegroundColor Gray
