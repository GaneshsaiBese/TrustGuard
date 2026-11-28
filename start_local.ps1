$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root "backend\venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Backend virtual environment was not found at $python. No packages were installed."
}
Set-Location (Join-Path $root "backend")
& $python -m app.seed_demo
if ($LASTEXITCODE -ne 0) {
    throw "Demo seed failed with exit code $LASTEXITCODE"
}
Set-Location $root
Start-Process -FilePath $python -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" -WorkingDirectory (Join-Path $root "backend")
Set-Location (Join-Path $root "frontend")
Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory (Join-Path $root "frontend")
Write-Host "TrustGuard frontend: http://localhost:3000"
Write-Host "TrustGuard API docs: http://localhost:8000/docs"
