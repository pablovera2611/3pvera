# Instalación NVN en Windows (PC de la casa y laptop: el mismo script en ambos).
# Uso, desde la carpeta del repositorio:
#   powershell -ExecutionPolicy Bypass -File scripts\instalar.ps1 -Equipo pc-casa
param(
  [Parameter(Mandatory = $true)][string]$Equipo,
  [string]$Datos = "C:\NVN\datos"
)
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
Set-Location $raiz

function Falta($cmd) { -not (Get-Command $cmd -ErrorAction SilentlyContinue) }

if (Falta "py") { winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements }
if (Falta "ffmpeg") { winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements }
if (Falta "node") { winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements }
if (Falta "git") { winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements }

if (-not (Test-Path ".venv")) { py -3.12 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m pip install --no-deps -e .

$nvnHome = Join-Path $env:USERPROFILE ".nvn"
New-Item -ItemType Directory -Force -Path $nvnHome, $Datos | Out-Null
$cfg = Join-Path $nvnHome "config.toml"
if (-not (Test-Path $cfg)) {
  $texto = (Get-Content config\ejemplo.toml -Raw -Encoding UTF8) `
    -replace 'nombre = ""', "nombre = `"$Equipo`"" `
    -replace 'datos_dir = ""', ("datos_dir = `"" + ($Datos -replace '\\', '/') + "`"")
  # UTF-8 sin BOM (Set-Content -Encoding UTF8 agrega BOM en Windows PowerShell 5.1)
  [System.IO.File]::WriteAllText($cfg, $texto, (New-Object System.Text.UTF8Encoding($false)))
  Write-Host "Creado $cfg"
}
$sec = Join-Path $nvnHome "secretos.toml"
if (-not (Test-Path $sec)) { Copy-Item config\secretos.ejemplo.toml $sec; Write-Host "Creado $sec (complétalo)" }

Write-Host ""
Write-Host "Listo. Abre una terminal NUEVA (para que tome FFmpeg) y ejecuta:"
Write-Host "  .\.venv\Scripts\nvn verificar"
