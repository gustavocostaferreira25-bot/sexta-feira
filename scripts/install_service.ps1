# Instala as dependências da bandeja. NÃO altera o início do Windows (isso é opt-in: --autostart on).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (Test-Path ".\.venv\Scripts\python.exe")) { Write-Host "Rode antes scripts\install_voice.ps1"; exit 1 }
& .\.venv\Scripts\python.exe -m pip install -r requirements-service.txt
if ($LASTEXITCODE -ne 0) { Write-Host "Falha ao instalar. Copie o erro e me envie."; exit 1 }
Write-Host ""
Write-Host "Pronto. Para iniciar em segundo plano agora: scripts\start_service.ps1"
Write-Host "Para iniciar junto com o Windows (opcional):  .\.venv\Scripts\python.exe -m sexta_feira --autostart on"
