# OPCIONAL: faz o reconhecimento de voz rodar na placa de vídeo (bem mais rápido que a CPU).
# Baixa ~1 GB (bibliotecas NVIDIA CUDA/cuDNN via pip, só dentro do ambiente .venv; não instala nada no Windows).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
& .\.venv\Scripts\python.exe -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
if ($LASTEXITCODE -ne 0) { Write-Host "Falha ao instalar. Copie o erro e me envie."; exit 1 }
Write-Host ""
Write-Host "Pronto. Agora edite o config:  notepad config\config.toml"
Write-Host '  troque  stt_device = "cpu"  por  stt_device = "cuda"'
Write-Host "Se a GPU falhar por qualquer motivo, a SEXTA-FEIRA volta sozinha para a CPU."
Write-Host "Reinicie:  .\.venv\Scripts\python.exe -m sexta_feira --ctl quit ;  scripts\start_service.ps1"
Write-Host "Confira com:  .\.venv\Scripts\python.exe -m sexta_feira --selftest   (linha 'Reconhecimento de voz')"
