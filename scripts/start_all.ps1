param(
    [switch]$InstallDeps,
    [switch]$InstallFrontend
)

$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$venv = Join-Path $root ".venv"
$activate = Join-Path $venv "Scripts\Activate.ps1"

if (-not (Test-Path $venv)) {
    Write-Host "Creating venv..."
    python -m venv $venv
}

if (-not (Test-Path $activate)) {
    Write-Error "Cannot find venv activate script at $activate"
    exit 1
}

if ($InstallDeps) {
    Write-Host "Installing backend and crawler dependencies..."
    & $activate
    pip install -r (Join-Path $root "requirements.txt")
    pip install -r (Join-Path $root "requirements.scraper.txt")
}

if ($InstallFrontend) {
    Write-Host "Installing frontend dependencies..."
    Push-Location (Join-Path $root "frontend")
    npm install
    Pop-Location
}

$apiCmd = "cd '$root'; & '$activate'; python app.py"
$crawlerCmd = "cd '$root'; & '$activate'; python run_crawler.py"
$frontendCmd = "cd '$root\frontend'; npm run dev"

Start-Process powershell -ArgumentList "-NoExit", "-Command", $apiCmd
Start-Process powershell -ArgumentList "-NoExit", "-Command", $crawlerCmd
Start-Process powershell -ArgumentList "-NoExit", "-Command", $frontendCmd

Write-Host "Started API, crawler, and frontend in separate windows."
