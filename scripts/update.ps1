# Atualiza a SEXTA-FEIRA com UM comando: powershell -ExecutionPolicy Bypass -File scripts\update.ps1 [-Zip caminho.zip]
# Pega o zip mais novo em Downloads, encerra o serviço, copia os arquivos preservando config.toml, .env, data, logs,
# models_local e o ambiente (.venv), reinicia e roda o autoteste.
param([string]$Zip)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not $Zip) {
  $f = Get-ChildItem "$env:USERPROFILE\Downloads\sexta-feira-*.zip" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
  if (-not $f) { Write-Host "Nenhum sexta-feira-*.zip em Downloads. Use: scripts\update.ps1 -Zip caminho\arquivo.zip"; exit 1 }
  $Zip = $f.FullName
}
Write-Host "Atualizando com: $Zip"
& .\.venv\Scripts\python.exe -m sexta_feira --ctl quit 2>$null | Out-Null
Start-Sleep -Seconds 3
$tmp = Join-Path $env:TEMP "sf_update"
if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
Expand-Archive $Zip -DestinationPath $tmp -Force
$src = Join-Path $tmp "sexta-feira"
robocopy $src $root /E /XD .venv .venv_py3.15 data logs models_local __pycache__ /XF config.toml .env /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { Write-Host "Falha ao copiar (robocopy $LASTEXITCODE)."; exit 1 }
Remove-Item -Recurse -Force $tmp
Write-Host "Arquivos atualizados (config.toml, .env, data e modelos preservados)."
& .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt -r requirements-voice.txt -r requirements-service.txt
powershell -ExecutionPolicy Bypass -File "$root\scripts\start_service.ps1"
Write-Host ""
Write-Host "Aguardando 70 s para os modelos carregarem, depois rodo o autoteste..."
Start-Sleep -Seconds 70
& .\.venv\Scripts\python.exe -m sexta_feira --selftest
