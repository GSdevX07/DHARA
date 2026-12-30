# Start Full Platform After Computer Restart (Phase 22)
# Launches:
#   1. FastAPI Backend    -> http://127.0.0.1:8000
#   2. Vite Frontend      -> http://127.0.0.1:5173
#   3. Local n8n Server   -> http://127.0.0.1:5678
# Strictly localhost-only.

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$RepoRoot = Split-Path -Parent $ProjectRoot
$PythonExe = Join-Path $RepoRoot "dc_sustainability_platform\.venv\Scripts\python.exe"
$EnvFile = Join-Path $ProjectRoot ".env"

if (-not (Test-Path $PythonExe)) {
  throw "Python venv not found at $PythonExe"
}

Write-Host "=== Starting India Data Center Sustainability Research Platform ==="

# 1. Start Backend (port 8000) — load ALL .env keys safely without printing values
$bCmd = "Set-Location '$ProjectRoot'; " +
  "if (Test-Path '$EnvFile') { Get-Content '$EnvFile' | ForEach-Object { if (`$_ -match '^([A-Z0-9_]+)=(.+)$') { Set-Item -Path ('Env:' + `$matches[1]) -Value `$matches[2].Trim() } } }; " +
  "`$env:PYTHONPATH = 'backend;.'; " +
  "& '$PythonExe' -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $bCmd -WindowStyle Minimized
Write-Host "[1/3] Backend starting on http://127.0.0.1:8000"

# 2. Start Frontend (port 5173)
$fCmd = "`$env:PATH = 'C:\Program Files\nodejs;' + `$env:PATH; " +
  "Set-Location '$ProjectRoot\frontend'; " +
  "& 'C:\Program Files\nodejs\npm.cmd' run dev -- --host 127.0.0.1 --port 5173"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $fCmd -WindowStyle Minimized
Write-Host "[2/3] Frontend starting on http://127.0.0.1:5173"

# 3. Start Local n8n (port 5678)
Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", "'$ScriptDir\start_n8n.ps1'" -WindowStyle Minimized
Write-Host "[3/3] n8n starting on http://127.0.0.1:5678"

Write-Host ""
Write-Host "All services launched! Wait ~10 seconds then open:"
Write-Host "  Website:  http://127.0.0.1:5173/"
Write-Host "  Admin:    http://127.0.0.1:5173/admin/contributions"
Write-Host "  n8n:      http://127.0.0.1:5678/"
