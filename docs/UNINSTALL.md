# Remover a SEXTA-FEIRA do computador

**Antes de apagar:** se você quer guardar suas memórias e o histórico, copie `data\sexta_feira.db` para fora da pasta do projeto (esse arquivo tem informações pessoais: **nunca** o coloque no Git). Para reinstalar com as memórias, devolva o arquivo para `data\` antes da primeira execução.

Use o caminho onde você instalou (abaixo: `C:\SextaFeira\sexta-feira`).

## 1. Parar e desligar o início automático

```powershell
cd C:\SextaFeira\sexta-feira
.\.venv\Scripts\python.exe -m sexta_feira --ctl quit
.\.venv\Scripts\python.exe -m sexta_feira --autostart off
.\.venv\Scripts\python.exe -m sexta_feira --autostart status        # deve dizer "desativado"
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*service_entry.py*" } | Select-Object ProcessId, Name
```
O último comando deve **não mostrar nada**. Se mostrar, feche só esses: `Stop-Process -Id <ProcessId>`. Feche também a janela da interface, se estiver aberta.

## 2. Backup opcional

```powershell
Copy-Item data\sexta_feira.db "$env:USERPROFILE\Documents\sexta_feira_backup.db"
```

## 3. Apagar a pasta do projeto

Saia da pasta antes. Confira o que vai apagar e só então apague:

```powershell
cd C:\
Get-ChildItem C:\SextaFeira
Remove-Item -Recurse -Force C:\SextaFeira
Remove-Item -Recurse -Force C:\temp_sf* -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force "$env:TEMP\sf_update" -ErrorAction SilentlyContinue
Remove-Item "$env:USERPROFILE\Downloads\sexta-feira-*.zip" -ErrorAction SilentlyContinue
```
Isso remove também o ambiente (`.venv`), a voz Piper (`models_local`), os dados e os logs.

## 4. Fora da pasta (opcional)

- **Modelos do Ollama:** `ollama list`, depois `ollama rm qwen2.5:7b-instruct` e `ollama rm qwen2.5:3b-instruct` (e `gemma4:e2b`, se tiver baixado).
- **Reconhecimento de voz (Whisper, ~460 MB):** fica no cache do Hugging Face.
  ```powershell
  Get-ChildItem "$env:USERPROFILE\.cache\huggingface\hub" | Select-Object Name
  Remove-Item -Recurse -Force "$env:USERPROFILE\.cache\huggingface\hub\models--Systran--faster-whisper-small"
  ```
- **Programas de apoio**, se você não usa para mais nada: Ollama, Python 3.12 e Git (Configurações → Aplicativos).

## 5. Conferir

```powershell
Get-ItemProperty HKCU:\Software\Microsoft\Windows\CurrentVersion\Run
```
Não deve haver uma entrada `SEXTA-FEIRA`. A SEXTA-FEIRA **não** instala serviços do Windows, tarefas agendadas nem regras de firewall; o único registro que ela cria é essa entrada `Run` (da sua conta).
