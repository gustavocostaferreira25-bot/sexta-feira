# Instalação no Windows (passo a passo)

Não precisa de administrador. Todos os comandos são no **PowerShell**.

## 1. Programas necessários

1. **Python 3.12** (precisa ser o 3.12): <https://www.python.org/downloads/> → "Windows installer (64-bit)" da versão 3.12.x. Pode deixar "Add python.exe to PATH" desmarcado, mas **mantenha o "py launcher"**. Confira:
   ```powershell
   py -3.12 --version
   ```
2. **Ollama:** <https://ollama.com/download> (ou `irm https://ollama.com/install.ps1 | iex`). Confira com `ollama --version`.
3. **Git** (só para baixar do GitHub; dá para baixar o ZIP no site): `winget install --id Git.Git -e`

## 2. Baixar o projeto

Use um caminho **sem espaços** (o início automático grava o caminho completo):

```powershell
git clone https://github.com/SEU-USUARIO/sexta-feira.git C:\SextaFeira\sexta-feira
cd C:\SextaFeira\sexta-feira
```
(Repositório privado: o Git abre uma janela do navegador para você entrar no GitHub.)

## 3. Instalar

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_voice.ps1
powershell -ExecutionPolicy Bypass -File scripts\install_service.ps1
```
O primeiro cria o ambiente (`.venv`), instala as dependências de voz e baixa a voz em português. O segundo instala o ícone da bandeja. Leva alguns minutos.

## 4. Baixar os modelos de linguagem

```powershell
ollama pull qwen2.5:7b-instruct    # ~4,7 GB (usado na tomada)
ollama pull qwen2.5:3b-instruct    # ~1,9 GB (usado na bateria)
```

## 5. (Opcional) Configurar

```powershell
Copy-Item config\config.example.toml config\config.toml
notepad config\config.toml
```
Calibre o microfone com `.\.venv\Scripts\python.exe -m sexta_feira --mic-test` (fale e depois fique em silêncio) e ajuste `noise_min_rms`. Se a sua voz aparecer com valores muito baixos, suba o "Volume de entrada" do microfone no Windows (Configurações → Sistema → Som → Entrada).

## 6. Iniciar

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_service.ps1
```
Espere uns 70 segundos (na **primeira vez** ela baixa o reconhecimento de voz, ~460 MB). O ícone aparece perto do relógio. Diga **"Sexta-feira"**.

## 7. Conferir

```powershell
.\.venv\Scripts\python.exe -m sexta_feira --selftest
.\.venv\Scripts\python.exe -m sexta_feira --selftest --live
.\.venv\Scripts\python.exe -m sexta_feira --ui
```
O `--live` abre e fecha um Bloco de Notas de verdade (não deixe nada importante aberto nele).

## 8. (Opcional) Iniciar junto com o Windows

```powershell
.\.venv\Scripts\python.exe -m sexta_feira --autostart on     # para desfazer: --autostart off
```

## Atualizar

Quem usa Git: `git pull`, depois `.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-voice.txt -r requirements-service.txt`, depois `.\.venv\Scripts\python.exe -m sexta_feira --ctl quit` e `scripts\start_service.ps1`.
Quem recebe um ZIP: `scripts\update.ps1` pega o `sexta-feira-*.zip` mais novo em Downloads e preserva `config.toml`, `.env`, `data`, `logs` e os modelos.

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| "a execução de scripts foi desabilitada" | use sempre `powershell -ExecutionPolicy Bypass -File ...` |
| "SEXTA-FEIRA não está rodando em segundo plano" | rode `scripts\start_service.ps1` e espere ~70 s |
| Ela não me ouve | `--mic-test`; suba o volume de entrada; ajuste `noise_min_rms` |
| "Ollama indisponível" | abra o Ollama pelo menu Iniciar; confira com `ollama list` |
| Quero ver o que aconteceu | `Get-Content logs\sexta_feira.log -Tail 30 -Encoding UTF8` e `--diag` |
| Porta 47615/47616 ocupada | já existe uma instância: `--ctl quit` |
| Acentos estranhos nas mensagens dos scripts | cosmético do PowerShell 5.1; não afeta nada |
