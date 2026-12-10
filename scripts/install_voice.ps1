# Instala a Etapa 2 (voz). Feche/desative o ambiente atual antes:  deactivate
# Execute: powershell -ExecutionPolicy Bypass -File scripts\install_voice.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

py -3.12 --version
if ($LASTEXITCODE -ne 0) { Write-Host "Python 3.12 não encontrado (teste: py -0). Instale o 3.12 e rode de novo."; exit 1 }

$venvPy = ".\.venv\Scripts\python.exe"
$recreate = $true
if (Test-Path $venvPy) {
  $v = & $venvPy -c "import sys;print('%d.%d'%sys.version_info[:2])"
  if ($v -eq "3.12") { $recreate = $false }
  else {
    $bak = ".venv_py$v"
    Write-Host "Ambiente atual usa Python $v; movendo para $bak e criando um novo com 3.12..."
    if (Test-Path $bak) { Remove-Item -Recurse -Force $bak }
    Rename-Item .venv $bak
  }
}
if ($recreate) { py -3.12 -m venv .venv }

& $venvPy -m pip install --upgrade pip | Out-Null
& $venvPy -m pip install -r requirements.txt -r requirements-voice.txt
if ($LASTEXITCODE -ne 0) { Write-Host "Falha ao instalar dependências de voz. Copie o erro e me envie."; exit 1 }

& $venvPy scripts\download_voice.py
Write-Host ""
Write-Host "Pronto. Próximos passos:"
Write-Host "  .\.venv\Scripts\python.exe -m sexta_feira --audio-devices   (lista microfones/saídas)"
Write-Host "  .\.venv\Scripts\python.exe -m sexta_feira --say 'Olá, eu sou a Sexta-Feira'"
Write-Host "  .\.venv\Scripts\python.exe -m sexta_feira --mic-test"
Write-Host "  .\.venv\Scripts\python.exe -m sexta_feira --voice"
