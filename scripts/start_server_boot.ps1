$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $RootDir

# Ensure user-local runtimes are on PATH in non-interactive boot/logon sessions
$extraPaths = @(
  "$RootDir\.venv\Scripts",
  "$env:LOCALAPPDATA\Programs\nodejs",
  "$env:LOCALAPPDATA\Programs\Python\Python312",
  "$env:LOCALAPPDATA\Programs\Ollama"
) | Where-Object { Test-Path $_ }
if ($extraPaths.Count -gt 0) {
  $env:Path = ($extraPaths -join ";") + ";" + $env:Path
}

# Load .env variables into process
$envFile = Join-Path $RootDir ".env"
if (Test-Path $envFile) {
  Get-Content $envFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and ($line -match '^([A-Za-z0-9_]+)\s*=\s*"?(.*?)"?\s*$')) {
      [Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process")
    }
  }
}

$port = if ($env:PORT) { [int]$env:PORT } else { 3000 }

# Avoid duplicate instances if already listening
$client = New-Object System.Net.Sockets.TcpClient
try {
  $iar = $client.BeginConnect("127.0.0.1", $port, $null, $null)
  if ($iar.AsyncWaitHandle.WaitOne(500, $false) -and $client.Connected) {
    $client.EndConnect($iar)
    exit 0
  }
} catch {
} finally {
  $client.Dispose()
}

$logDir = Join-Path $RootDir "data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir "server.log"

if ((Test-Path $logFile) -and ((Get-Item $logFile).Length -gt 10MB)) {
  $prevLog = Join-Path $logDir "server.prev.log"
  Move-Item -Path $logFile -Destination $prevLog -Force
}

$stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Add-Content -Path $logFile -Value "[$stamp] Starting MCTE Digital Archive server on port $port..."

# Launch detached hidden server process logging stdout+stderr to data\logs\server.log
$cmdLine = "/c `"node scripts\start_prod.mjs >> `"$logFile`" 2>&1`""
Start-Process -FilePath "cmd.exe" -ArgumentList $cmdLine -WorkingDirectory $RootDir -WindowStyle Hidden
