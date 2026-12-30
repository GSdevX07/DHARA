# Local Self-Hosted n8n Startup Script (Phase 22)
# Strictly localhost-only (127.0.0.1:5678). Never exposes credentials in Git.
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$EnvFile = Join-Path $ProjectRoot ".env"

if (Test-Path $EnvFile) {
  Get-Content $EnvFile | ForEach-Object {
    if ($_ -match "^(N8N_AUTOMATION_TOKEN|N8N_BACKEND_URL)=(.*)$") {
      [System.Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim(), "Process")
    }
  }
}

$UserN8nConfig = Join-Path (Join-Path $env:USERPROFILE ".n8n") "config"
if (-not (Test-Path $UserN8nConfig) -and (Test-Path $EnvFile)) {
  Get-Content $EnvFile | ForEach-Object {
    if ($_ -match "^(N8N_ENCRYPTION_KEY)=(.*)$") {
      [System.Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim(), "Process")
    }
  }
}

$env:PATH = "C:\Program Files\nodejs;C:\Users\sathw\AppData\Roaming\npm;" + $env:PATH
$env:N8N_HOST = "127.0.0.1"
$env:N8N_PORT = "5678"
$env:N8N_PROTOCOL = "http"
$env:N8N_LISTEN_ADDRESS = "127.0.0.1"
$env:GENERIC_TIMEZONE = "Asia/Kolkata"
$env:TZ = "Asia/Kolkata"
$env:N8N_DIAGNOSTICS_ENABLED = "false"
$env:N8N_PERSONALIZATION_ENABLED = "false"
$env:N8N_VERSION_NOTIFICATIONS_ENABLED = "false"
$env:N8N_SECURE_COOKIE = "false"
# N8N_USER_FOLDER is the PARENT directory; n8n appends ".n8n" automatically!
$env:N8N_USER_FOLDER = $env:USERPROFILE
$env:EXECUTIONS_DATA_PRUNE = "true"
$env:EXECUTIONS_DATA_MAX_AGE = "168"
$env:N8N_DEFAULT_BINARY_DATA_MODE = "filesystem"
$env:N8N_BLOCK_ENV_ACCESS_IN_NODE = "false"
$env:WEBHOOK_URL = "http://127.0.0.1:5678/"

Write-Host "Starting local n8n on http://127.0.0.1:5678 (Timezone: Asia/Kolkata)..."
& "C:\Users\sathw\AppData\Roaming\npm\n8n.cmd" start
