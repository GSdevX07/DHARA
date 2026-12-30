# Stop Local Self-Hosted n8n (Phase 22)
$conns = Get-NetTCPConnection -LocalPort 5678 -ErrorAction SilentlyContinue
if (-not $conns) {
  Write-Host "No n8n process is listening on port 5678."
  exit 0
}
$pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
foreach ($p in $pids) {
  Write-Host "Stopping n8n PID $p..."
  Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
}
Write-Host "n8n stopped."
