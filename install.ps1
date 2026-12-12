$ErrorActionPreference = "Stop"

$InstallDir = Join-Path $env:LOCALAPPDATA "SelvaAPI"
$Port = if ($env:SELVA_PORT) { $env:SELVA_PORT } else { "8768" }

Write-Host "`n  Selva API Gateway — Instalador Windows`n" -ForegroundColor Green

$Python = Get-Command python -ErrorAction SilentlyContinue
if (-not $Python) { $Python = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $Python) {
  Write-Error "Se requiere Python 3.9+ en el PATH. Instálalo desde python.org."
  exit 1
}

$SrcDir = Split-Path -Parent $MyInvocation.MyCommand.Path
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

$Files = @(
  "server.py", "control.py", "detect.py", "discover_radar.py", "hardware.py", "health.py", "keychain.py",
  "logos.py", "routing.py", "connect_agents.py", "panel.html", "app.js",
  "styles.css", "catalog.example.json", "README.md"
)
foreach ($f in $Files) {
  $src = Join-Path $SrcDir $f
  if (Test-Path $src) { Copy-Item -Force $src (Join-Path $InstallDir $f) }
}
Copy-Item -Recurse -Force (Join-Path $SrcDir "logos") (Join-Path $InstallDir "logos")

$Catalog = Join-Path $InstallDir "catalog.json"
$Example = Join-Path $InstallDir "catalog.example.json"
if ((-not (Test-Path $Catalog)) -and (Test-Path $Example)) {
  Copy-Item $Example $Catalog
}

$Launcher = Join-Path $InstallDir "selva-api.cmd"
"@echo off`r`n`"$($Python.Source)`" `"$InstallDir\server.py`" --port $Port %*`r`n" | Set-Content -Encoding ASCII $Launcher

$StartupDir = [Environment]::GetFolderPath("Startup")
$Shortcut = Join-Path $StartupDir "SelvaAPI.cmd"
"@echo off`r`nstart /B `"`" `"$($Python.Source)`" `"$InstallDir\server.py`" --port $Port`r`n" | Set-Content -Encoding ASCII $Shortcut

Start-Process -FilePath $Python.Source -ArgumentList "`"$InstallDir\server.py`" --port $Port" -WindowStyle Hidden

Write-Host "  Panel local:  http://127.0.0.1:$Port"
Write-Host "  Endpoint API: http://127.0.0.1:$Port/v1"
Write-Host "  Instalado en: $InstallDir`n"
