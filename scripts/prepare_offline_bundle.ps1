<#
.SYNOPSIS
Run this script ONCE on an internet-connected Windows PC before copying this folder to an air-gapped Windows kiosk.
It downloads Windows x86_64/compatible Python wheels into `offline_wheels\` and warms `npm_cache\`
so `.\install.ps1` works completely offline.
#>

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $RootDir

$WheelsDir = Join-Path $RootDir "offline_wheels"
$NpmCache = Join-Path $RootDir "npm_cache"
New-Item -ItemType Directory -Force -Path $WheelsDir | Out-Null
New-Item -ItemType Directory -Force -Path $NpmCache | Out-Null

Write-Host "[..] Downloading Windows Python wheels into offline_wheels\..."
python -m pip download -r (Join-Path $RootDir "requirements.txt") -d $WheelsDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[..] Warming local npm_cache\..."
npm ci --cache $NpmCache --prefer-offline
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[OK] Offline Windows wheel & npm cache ready."
Write-Host "     Copy this entire folder onto your offline Windows PC and run: powershell -ExecutionPolicy Bypass -File .\install.ps1 -Run"
