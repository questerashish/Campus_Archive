# MCTE Digital Archive - server control used by the desktop shortcuts.
#
#   -Action Start    Start the server if it is not answering (repairs a half-dead server), then open the page.
#   -Action Restart  Stop this archive's server processes and start them again, then open the page.
#   -Action Open     Open the archive page, starting the server first if it is not answering.
#
# Only processes that belong to this archive (listening on its ports AND started from this folder or
# by its start scripts) are ever stopped.
param(
  [ValidateSet("Start", "Restart", "Open")]
  [string]$Action = "Start",
  [switch]$NoBrowser
)

$ErrorActionPreference = "Continue"
$RootDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $RootDir
$Host.UI.RawUI.WindowTitle = "MCTE Digital Archive - $Action"

# Read ports from .env the same way the boot script does (no secrets are printed).
$port = 3000; $djangoPort = 8001
$envFile = Join-Path $RootDir ".env"
if (Test-Path $envFile) {
  foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*PORT\s*=\s*"?(\d+)"?\s*$') { $port = [int]$matches[1] }
    if ($line -match '^\s*DJANGO_PORT\s*=\s*"?(\d+)"?\s*$') { $djangoPort = [int]$matches[1] }
  }
}
$Url = "http://127.0.0.1:$port/"
$HealthUrl = "http://127.0.0.1:$port/api/v1/health"
$LogFile = Join-Path $RootDir "data\logs\server.log"

function Say([string]$msg, [string]$color = "Gray") { Write-Host ("  " + $msg) -ForegroundColor $color }

function Test-ArchiveHealthy {
  try {
    $r = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 4
    return ($r.StatusCode -eq 200)
  } catch { return $false }
}

function Get-ArchiveProcesses {
  # Processes listening on the archive ports, plus their parent cmd/node launchers,
  # restricted to ones whose command line points at this project.
  $rootLower = $RootDir.ToLower()
  $markers = @("start_prod.mjs", "server.ts", "campusvault_django", "manage.py", $rootLower)
  $all = @(Get-CimInstance Win32_Process)
  $byId = @{}; foreach ($p in $all) { $byId[[int]$p.ProcessId] = $p }

  $ids = New-Object System.Collections.Generic.HashSet[int]
  $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalPort -eq $port -or $_.LocalPort -eq $djangoPort } |
    Select-Object -ExpandProperty OwningProcess -Unique)
  foreach ($procId in $listeners) {
    $cur = $byId[[int]$procId]
    # Walk up the parent chain (python <- node <- node <- cmd) while it still belongs to us.
    while ($cur) {
      $cl = ("" + $cur.CommandLine).ToLower()
      $ours = $false
      foreach ($m in $markers) { if ($m -and $cl.Contains($m.ToLower())) { $ours = $true; break } }
      if (-not $ours) { break }
      [void]$ids.Add([int]$cur.ProcessId)
      $cur = $byId[[int]$cur.ParentProcessId]
    }
  }
  return @($ids)
}

function Stop-ArchiveServer {
  $ids = Get-ArchiveProcesses
  if ($ids.Count -eq 0) { Say "No running archive server processes found."; return }
  Say ("Stopping archive server processes: " + ($ids -join ", ")) "Yellow"
  foreach ($procId in $ids) { & taskkill.exe /PID $procId /T /F 2>$null | Out-Null }
  $deadline = (Get-Date).AddSeconds(15)
  while ((Get-Date) -lt $deadline) {
    $still = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
      Where-Object { $_.LocalPort -eq $port -or $_.LocalPort -eq $djangoPort })
    if ($still.Count -eq 0) { break }
    Start-Sleep -Milliseconds 500
  }
}

function Start-ArchiveServer {
  Say "Starting the archive server (log: data\logs\server.log)..." "Cyan"
  & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $RootDir "scripts\start_server_boot.ps1")
  $deadline = (Get-Date).AddSeconds(120)
  $dots = 0
  while ((Get-Date) -lt $deadline) {
    if (Test-ArchiveHealthy) { Write-Host ""; return $true }
    Start-Sleep -Seconds 2
    Write-Host -NoNewline "."
    $dots++
  }
  Write-Host ""
  return $false
}

function Show-Failure {
  Say "The server did not come up within 2 minutes." "Red"
  if (Test-Path $LogFile) {
    Say "Last lines of data\logs\server.log:" "Red"
    Get-Content $LogFile -Tail 25 | ForEach-Object { Write-Host ("    " + $_) -ForegroundColor DarkGray }
  }
  Write-Host ""
  Write-Host "  Press any key to close..." -ForegroundColor Gray
  try { [void][System.Console]::ReadKey($true) } catch { Start-Sleep -Seconds 60 }
  exit 1
}

Write-Host ""
Write-Host "  MCTE Digital Archive" -ForegroundColor White
Write-Host "  --------------------" -ForegroundColor DarkGray

$healthy = Test-ArchiveHealthy

if ($Action -eq "Restart") {
  Stop-ArchiveServer
  if (-not (Start-ArchiveServer)) { Show-Failure }
  Say "Server restarted and answering at $Url" "Green"
} elseif ($healthy) {
  Say "Server is already running at $Url" "Green"
} else {
  # Not answering: clear any half-dead leftovers (port held but no response), then start fresh.
  Stop-ArchiveServer
  if (-not (Start-ArchiveServer)) { Show-Failure }
  Say "Server started and answering at $Url" "Green"
}

if (-not $NoBrowser) {
  Say "Opening $Url"
  Start-Process $Url
}
Start-Sleep -Seconds 2
exit 0
