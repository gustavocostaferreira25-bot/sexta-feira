# Inicia a SEXTA-FEIRA em segundo plano, sem janela de terminal (ícone na bandeja).
$root = Split-Path -Parent $PSScriptRoot
$pyw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pyw)) { Write-Host "Ambiente não encontrado. Rode scripts\install_voice.ps1"; exit 1 }
Start-Process -FilePath $pyw -ArgumentList "`"$root\scripts\service_entry.py`"" -WorkingDirectory $root -WindowStyle Hidden
Write-Host "SEXTA-FEIRA iniciada em segundo plano. Procure o ícone perto do relógio (seta ^)."
Write-Host "Status:   .\.venv\Scripts\python.exe -m sexta_feira --ctl status"
Write-Host "Encerrar: .\.venv\Scripts\python.exe -m sexta_feira --ctl quit   (ou menu do ícone)"
