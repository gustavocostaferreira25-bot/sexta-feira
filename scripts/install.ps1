# Instalação da SEXTA-FEIRA (Etapa 1). Execute: powershell -ExecutionPolicy Bypass -File scripts\install.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "[1/5] Verificando Python 3.11+..."
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { Write-Host "Python não encontrado. Instale em https://www.python.org/downloads/ (marque 'Add to PATH') e rode de novo."; exit 1 }
python -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)"
if ($LASTEXITCODE -ne 0) { Write-Host "Python 3.11 ou superior é necessário."; exit 1 }

Write-Host "[2/5] Criando ambiente virtual..."
if (-not (Test-Path ".venv")) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip | Out-Null
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt

Write-Host "[3/5] Arquivo .env..."
if (-not (Test-Path ".env")) { Copy-Item .env.example .env }

Write-Host "[4/5] Diagnóstico de hardware..."
& .\.venv\Scripts\python.exe -m sexta_feira --diagnose

Write-Host "[5/5] Ollama..."
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
  Write-Host "Ollama não instalado. Baixe em https://ollama.com/download, instale, e depois execute o modelo recomendado acima: ollama pull <modelo>"
} else { Write-Host "Ollama encontrado. Modelos instalados:"; ollama list }
Write-Host "Pronto. Para conversar em modo texto (teste da Etapa 1): scripts\run.ps1"
