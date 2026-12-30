# Stop All Local Services (Ports 8000, 5173, 5678)
foreach ($port in @(8000, 5173, 5678)) {
  $conns = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
  if ($conns) {
    $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($p in $pids) {
      Write-Host "Stopping port $port (PID $p)..."
      Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
    }
  } else {
    Write-Host "Port $port is not running."
  }
}
Write-Host "Done."
