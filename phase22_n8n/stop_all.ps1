# Graceful Stop for Local Platform Services (Ports 8000, 5173, 5678)
# Phase 22F: Only stops processes verified to belong to uvicorn / vite / n8n (never unrelated PIDs!).
$ErrorActionPreference = "Continue"

$targets = @(
  @{ Port = 8000; Match = "uvicorn|python" },
  @{ Port = 5173; Match = "node|vite" },
  @{ Port = 5678; Match = "node|n8n" }
)

foreach ($t in $targets) {
  $conns = Get-NetTCPConnection -LocalPort $t.Port -ErrorAction SilentlyContinue
  if (-not $conns) {
    Write-Host "Port $($t.Port) is not running."
    continue
  }
  $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
  foreach ($p in $pids) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$p" -ErrorAction SilentlyContinue
    if (-not $proc) { continue }
    $cmd = "$($proc.Name) $($proc.CommandLine)".ToLower()
    if ($cmd -match $t.Match) {
      Write-Host "Gracefully stopping port $($t.Port) (PID $p, $($proc.Name))..."
      try {
        $gp = Get-Process -Id $p -ErrorAction SilentlyContinue
        if ($gp -and $gp.CloseMainWindow()) {
          Start-Sleep -Milliseconds 1200
        }
        if (Get-Process -Id $p -ErrorAction SilentlyContinue) {
          Stop-Process -Id $p -ErrorAction SilentlyContinue
          Start-Sleep -Milliseconds 500
        }
        if (Get-Process -Id $p -ErrorAction SilentlyContinue) {
          Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
        }
      } catch {
        Write-Host "Warning stopping PID ${p}: $($_.Exception.Message)"
      }
    } else {
      Write-Host "Skipping PID $p on port $($t.Port) — does not match expected service ($($t.Match))."
    }
  }
}
Write-Host "Done."
