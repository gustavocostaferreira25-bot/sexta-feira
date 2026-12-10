# SEXTA-FEIRA

Assistente pessoal para **Windows**, inspirada na F.R.I.D.A.Y. do Homem de Ferro. Ela roda **no seu próprio computador** (local-first): você conversa por voz em português, ela guarda memórias, abre e fecha programas e sites, mexe em arquivos (com confirmação) e tem uma interface "holográfica".

> **Status:** projeto pessoal em desenvolvimento, validado em um único notebook (Acer Nitro V, Core i5, RTX 4050 de 6 GB, 16 GB de RAM, Windows 11). Funciona, mas tem limitações importantes, descritas com franqueza em [docs/ROADMAP.md](docs/ROADMAP.md). **Sem licença definida** (todos os direitos reservados): defina uma antes de tornar o repositório público.

## O que ela faz (implementado)

- **Voz:** palavra de ativação "Sexta-feira" (detectada localmente com Whisper), conversa contínua, interrupção ("pare", "pode continuar"), modo silencioso, voz Piper em português do Brasil.
- **Modelo de linguagem local** via [Ollama](https://ollama.com) (padrão: `qwen2.5:7b-instruct` na tomada e `qwen2.5:3b-instruct` na bateria).
- **Memória persistente** (SQLite): "lembra que meu time é o Flamengo", preferências, conversas anteriores; aprendizado por correções e apelidos, com testes de regressão.
- **Controle do Windows por comandos:** abrir/fechar programas e sites, pastas, procurar/criar/mover/copiar/renomear arquivos, apagar (só para a Lixeira), volume, bateria, hora e data, scripts autorizados.
- **Segurança:** só mexe em pastas permitidas, pede "sim" antes de ações sensíveis, nunca abre executáveis, nunca sobrescreve arquivos, registra as ações em log.
- **Segundo plano:** serviço com ícone na bandeja, início com o Windows (opcional), recuperação automática de falhas.
- **Interface holográfica** local (`http://127.0.0.1:47616`): globo 3D de arame, anéis de HUD, visualizador do microfone, chat, painéis de sistema e controles.
- **Energia:** modo desempenho na tomada, modo economia na bateria (modelo menor, animação leve).
- **Diagnóstico:** `--selftest`, `--selftest --live`, `--diag`, `--models`, `--mic-test`.

## O que ela NÃO faz (ainda)

Entender qualquer pedido (os comandos são por regras; o que não for reconhecido vira conversa), escrever texto em programas, timers e lembretes, pesquisar na internet com fontes, criar documentos (PDF/Word/Excel/PowerPoint) e gerar imagens. Está tudo no [roteiro](docs/ROADMAP.md).

## Requisitos

Windows 10/11 64 bits · **Python 3.12** (não 3.13+: faltam pacotes de voz) · [Ollama](https://ollama.com/download) · microfone · cerca de 10 GB livres · internet na instalação (modelos). Placa NVIDIA é recomendada para o modelo de linguagem, mas opcional.

## Instalação

Passo a passo para quem não é técnico em **[docs/INSTALL_WINDOWS.md](docs/INSTALL_WINDOWS.md)**. Resumo:

```powershell
git clone https://github.com/SEU-USUARIO/sexta-feira.git C:\SextaFeira\sexta-feira
cd C:\SextaFeira\sexta-feira
powershell -ExecutionPolicy Bypass -File scripts\install_voice.ps1
powershell -ExecutionPolicy Bypass -File scripts\install_service.ps1
ollama pull qwen2.5:7b-instruct
ollama pull qwen2.5:3b-instruct
powershell -ExecutionPolicy Bypass -File scripts\start_service.ps1
```

## Comandos de voz de exemplo

"Sexta-feira" (ativa) · "abra o Chrome" · "abra o meu WhatsApp Web" · "feche o Chrome" · "feche essa janela" · "pesquise gatos no YouTube" · "crie uma pasta chamada Faculdade em documentos" · "procure o PDF relatório" · "apague o arquivo teste.txt" (pede confirmação) · "volume em 40" · "quanto de bateria temos?" · "que horas são?" · "lembra que meu time é o Flamengo" · "o que você lembra sobre mim?" · "quando eu disser navegador, abra o Edge" · "modo economia" · "pare" · "pode continuar" · "fique em silêncio" · "encerre a conversa".

## Linha de comando

Use o Python do ambiente: `.\.venv\Scripts\python.exe -m sexta_feira <opção>`

| Opção | Para quê |
|---|---|
| `--service` | roda em segundo plano com ícone na bandeja (o dia a dia usa `scripts\start_service.ps1`) |
| `--ui` | abre a interface holográfica |
| `--ctl status\|pause\|resume\|rest\|wake\|mic_on\|mic_off\|silent_on\|silent_off\|power_auto\|power_eco\|power_perf\|quit` | controla a assistente em execução |
| `--autostart on\|off\|status` | iniciar junto com o Windows (só a sua conta, sem administrador) |
| `--selftest` / `--selftest --live` | testa os módulos; o `--live` abre e fecha um Bloco de Notas de verdade |
| `--diag` | tempos, descartes, erros, memória e CPU por grupo |
| `--models a,b` | compara modelos de linguagem na sua máquina |
| `--mic-test` / `--audio-devices` / `--say "texto"` | microfone, dispositivos e voz |
| `--voice` | modo de voz em console (teclas m, s, p, r, q) |

## Configuração

Copie `config/config.example.toml` para `config/config.toml` (esse arquivo é seu e **não vai para o Git**). O ajuste mais importante é `noise_min_rms` (sensibilidade do microfone): calibre com `--mic-test`.

## Privacidade e segurança

- Tudo é processado localmente: reconhecimento de voz, modelo de linguagem, síntese de voz e memória. **Sem telemetria.** O áudio não sai do computador.
- As únicas conexões externas: download dos modelos (Hugging Face/Ollama) e, com a interface aberta, **uma conexão TCP por minuto a 1.1.1.1:53** só para o indicador "REDE" (não envia dados).
- O controle (porta 47615) e a interface (47616) escutam **apenas em 127.0.0.1**, com chave por sessão.
- Seus dados ficam em `data/` (memória, histórico) e `logs/`: **ficam fora do Git** (veja `.gitignore`). Os logs guardam estados e erros, não o que você fala.

## Desenvolvimento

```powershell
.\.venv\Scripts\python.exe -m pytest -q      # 132 testes
```
A interface tem um teste em Node (`tests/ui_harness.js`, opcional) que executa o JavaScript num DOM simulado em vários tamanhos de janela. Estrutura: `sexta_feira/` (core, voice, actions, learning, memory, models, service, ui, diagnostics), `scripts/`, `tests/`, `docs/`. O diário de desenvolvimento está em [docs/PROGRESS.md](docs/PROGRESS.md).

## Remover

Veja [docs/UNINSTALL.md](docs/UNINSTALL.md).
