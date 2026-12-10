# SEXTA-FEIRA — Progresso (leia antes de alterar o código)

## Arquitetura atual
```
sexta_feira/
  config.py            TOML + .env
  logging_setup.py     logs rotativos em logs/
  diagnostics/         coleta de hardware (psutil, nvidia-smi, PowerShell)
  models/              OllamaClient (stdlib) + ModelManager (modelo por VRAM e modo de energia)
  memory/              MemoryStore (SQLite): conversas, mensagens, memórias; bloqueia credenciais
  core/                EventBus (desacopla a futura interface), State (12 estados), Assistant
  cli.py               console de teste da Etapa 1
scripts/               install.ps1, run.ps1, diagnose.ps1 (Windows)
tests/                 pytest, com servidor Ollama falso local
```
Decisões: núcleo só com stdlib+psutil; Ollama via HTTP; interface futura (PySide6) rodará em
processo separado e falará com o núcleo (IPC na Etapa 3); aprendizado por memória, sem alterar pesos.

## Etapa 1 — Diagnóstico e fundação
Concluído e testado (pytest, ambiente Linux): config, logs, diagnóstico, seleção de modelo,
cliente Ollama com streaming, memória SQLite básica, máquina de estados, conversa em modo texto.
**NÃO verificado ainda:** execução no seu Windows, Ollama real, diagnóstico com RTX 4050 real.

## Etapa 2 — Voz (código escrito; testes de lógica OK; hardware NÃO validado)
Arquivos: `sexta_feira/voice/` — `commands` (palavra de ativação + intenções), `endpointer` (detecção de
fim de fala por energia), `mic` (microfone; mutar = fechar o stream), `stt` (faster-whisper, CPU int8),
`tts` (Piper, com voz do Windows/SAPI como alternativa), `responder` (resposta em streaming, fala frase a
frase, interrupção e retomada), `loop` (espera → ativação → conversa contínua → espera), `app` (console).
Testado (21 testes, microfone/STT/TTS simulados): ativação só no início da frase, conversa sem repetir a
palavra, "pare"/"pode continuar" com retomada, "encerre a conversa", modo silencioso, microfone desligado
=> REPOUSO, timeout de conversa, transcrição duplicada, ruído/estalo ignorados.
**Ainda não validado no notebook real:** captura do microfone, Whisper pt-BR, Piper/SAPI, latência, eco.
Decisões: (1) palavra de ativação via Whisper pequeno atrás de um detector de voz (openWakeWord não tem
modelo "sexta-feira"; treinar um é opção futura); (2) STT na CPU para preservar a VRAM do LLM;
(3) durante a fala, só obedece se ouvir "SEXTA-FEIRA" (evita reagir ao próprio eco; use fones se possível).

## Etapa 3 — Segundo plano (código escrito; lógica testada; Windows NÃO validado)
`sexta_feira/service/`: `runtime` (dono dos componentes; pausa/repouso/microfone; recuperação de falhas),
`control` (IPC local 127.0.0.1 com token; também detecta segunda instância), `tray` (ícone pystray, cor =
estado real, ponto vermelho = microfone desligado), `autostart` (HKCU Run, opt-in), `main` (serviço).
Uso: `scripts\start_service.ps1` (sem janela) | `--service` (com console) | `--ctl status|pause|...|quit` |
`--autostart on|off|status`. Logs só de estados e erros (nunca o conteúdo falado).

| Ação | Microfone | Whisper/LLM na memória | Como |
|---|---|---|---|
| Desativar microfone | fechado | carregados | menu da bandeja / `--ctl mic_off` (estado ONLINE) |
| Pausar | fechado | carregados | menu / `--ctl pause` (estado PAUSADA) |
| Repouso | fechado | descarregados (libera VRAM) | menu / `--ctl rest` (estado REPOUSO); sair: menu / `--ctl wake` |
| Encerrar | fechado | descarregados | menu "Encerrar" / `--ctl quit` (processo termina) |
| Fechar/minimizar janela | — | — | só existem com a interface gráfica (Etapa 5) |

Recuperação: Ollama ainda subindo => tenta de novo (backoff 2→30 s) e tenta iniciar `ollama serve` uma vez;
falha do loop de voz => reinicia; 5 falhas em 5 min => pausa em ERRO e avisa; sem modelo instalado => erro permanente.
Testado (33 testes): retry no boot, erro permanente, pausa/retomada, repouso/acordar, microfone desligado ≠ repouso,
modo silencioso, queda do microfone com recuperação, desistência após falhas repetidas, servidor de controle
(token, comando inválido, 2ª instância, quit), ícones.
**Não validado no notebook:** menu da bandeja (pystray), início automático no logon, pythonw sem janela, `ollama serve`.
Também: MemoryStore agora é thread-safe (a voz usa várias threads).

## Entrega A — Etapas 4 (memória/aprendizado) + 7 (controle do Windows) (testada com ops simulados; Windows NÃO validado)
`sexta_feira/actions/`: `router` (comandos em PT-BR por regras: rápido e previsível, sem LLM), `runner` (confirmação,
verificação, auditoria, aprendizado), `windows_tools` (abrir/fechar apps, pastas, arquivos, criar/mover/copiar/renomear/
apagar-para-Lixeira, volume, bateria, hora, scripts autorizados), `memory_tools`, `safety` (pastas permitidas, nomes
válidos, .exe/.bat/.ps1/.lnk nunca abrem), `audit` (logs/actions.log, sem conteúdo de memória), `system` (única camada
que toca o Windows; trocável nos testes). `sexta_feira/learning/`: `store` (erro → hipótese → tentativa → VALIDADA /
feedback; apelidos), `regression` (data/regressions.json: cada correção vira caso reproduzido no --selftest).
Segurança: nada fora de Documentos/Downloads/Área de Trabalho/Imagens/Vídeos/Músicas (+ `[tools] extra_roots`);
fechar app, mover, renomear, apagar (só Lixeira), executar script e esquecer memória pedem "sim"/"não" (expira em 25 s;
qualquer outra fala cancela); nunca sobrescreve; nome ambíguo é recusado; credenciais nunca vão para a memória.
Aprendizado (sem alterar pesos): falha → registra → hipótese (ex.: nome parecido) → tenta → VERIFICA → só então valida e
cria apelido + caso de regressão; "não, eu queria X" corrige e vira apelido; "o que você aprendeu" / "esqueça os aprendizados".
Ferramentas: `--selftest` (relatório por módulo) e `scripts\update.ps1` (atualiza preservando config/data/modelos).
Limites conhecidos: o roteador é por regras (frases muito diferentes das previstas vão para o LLM, que é instruído a não
fingir que executou); só `open_app`, `find_files` e `open_folder` entram no ciclo de aprendizado automático; sem planejador
de tarefas longas (Etapa 14 do projeto). **Não validado no Windows real:** `cmd /c start`, Menu Iniciar, taskkill, Lixeira
(PowerShell), teclas de volume, scripts.

## Ajustes A2–A5 (feedback do uso real)
Eco: microfone carimba o instante de captura; fala que coincide com a voz da assistente (+0,5 s) é descartada.
Ruído: palavra solta sem comando não ativa resposta. Fechar app: fecha as JANELAS (WM_CLOSE) e verifica; sem confirmação
(o programa pergunta se há algo a salvar); `force_close_app` ("force o fechamento do X") usa taskkill /F e pede "sim".
Respostas: fala no máximo `max_spoken_sentences` (3) e oferece continuar; `num_predict`=300. STT: `cpu_threads`=núcleos físicos,
`without_timestamps`, vocabulário dos comandos no prompt. Sites por nome (YouTube, Gmail...) e busca dentro de sites.
`--diag` resume tempos/descartes/erros dos logs. `--selftest` com bipe no microfone. Piper pré-carregado na inicialização.

## A7 — desempenho do reconhecimento (dados do --diag: reconhecimento mediana 7,7 s; ações 0,1 s; LLM 0,7 s)
Gargalo = Whisper na CPU. `stt_threads`=4 (CPU híbrida: 8 threads atrapalhavam); segmentos ≤12 s; fala >8 s sem conversa
ativa é ignorada (conversa ao fundo não gasta CPU); `stt_device`="cuda"/"auto" opcional (scripts\install_gpu_stt.ps1) com
fallback automático para CPU (no carregamento e no meio do uso); selftest mede velocidade E acerto com áudio do próprio Piper;
`--diag` só da última sessão (+p90); bug do cronômetro em say() corrigido.

## A8 — Fechar apps pela janela + interface holográfica (Etapa 5, parte)
Fechar: casa por processo conhecido, classe (Explorador) ou título (apps da Loja: Calculadora, Paint); site = só a ABA
(Ctrl+W, só se a janela vier para a frente); janela de navegador nunca casa por título; Progman/barra de tarefas/processos
do sistema protegidos; verifica que a janela sumiu; `force_close_app` pede confirmação.
Interface (`sexta_feira/ui/`): servidor HTTP em 127.0.0.1:47616 (stdlib; Host + token + CSP; sem CORS), SSE com o estado REAL
(estado, nível do microfone, falas, ações, erros, métricas psutil/nvidia-smi, rede), página única offline (canvas: globo de arame,
feixe, anéis HUD, visualizador de áudio; cor/velocidade por estado; animação de escuta só com o microfone realmente ativo).
Controles: pausar/retomar, repouso/acordar, microfone, silencioso, privacidade (borra texto), encerrar (com confirmação).
Abrir: ícone da bandeja ("Abrir interface"/clique) ou `--ui` (janela em modo app do Edge/Chrome); fechar a janela NÃO encerra a assistente.
Tratamento: `address_as = "chefe"` (saudação "À sua disposição, chefe.").
Testes: 95 (inclui o JS da página rodando num DOM simulado, com 4 mutações provando que o teste detecta regressões).
**Não validado:** o VISUAL no seu monitor (não há navegador no ambiente de desenvolvimento), `msedge --app`, métricas reais.
Fora desta entrega (Etapa 5 completa): gerenciar memória, trocar voz/modelo, configurar palavra de ativação, modo de energia,
permissões, temperatura de CPU.

## A9 — Chat na interface + medição de memória/modelos
Chat (aba CHAT na interface; também mostra a conversa por voz): `POST /api/chat` -> `Runtime.chat` -> `VoiceLoop.handle_text` (mesmo
caminho da voz: confirmações "sim/não" digitadas, ações, modelo); funciona com o microfone desligado; sem voz por padrão (botão "VOZ NO
CHAT"); texto sempre via textContent (sem HTML); máx. 500 caracteres; token + Host obrigatórios; respostas longas do chat não são
cortadas. Memória: `--diag` agora mostra RAM por grupo (SEXTA-FEIRA / Ollama / interface / outros programas), VRAM e o modelo carregado
(tamanho total e % na GPU, via /api/ps). `llm_preload=false` não carrega o modelo ao iniciar (libera ~4 GB de VRAM; comandos não usam o
LLM). `--models [lista]` compara modelos no próprio computador (carga, 1º trecho, tokens/s, GPU %, 6 testes em PT-BR).
Gemma 4 (pesquisa, jun/2026): tags gemma4:e2b/e4b/12b/26b/31b; fontes divergem no tamanho (e2b 4,6–7,2 GB; e4b 6,6–9,6 GB) e na VRAM
usada (2–7 GB p/ o mesmo tag): NÃO trocar o padrão sem medir (`--models`). Padrão continua qwen2.5:7b-instruct.

## A10 — Benchmark de modelos (1ª medição real do usuário, RTX 4050 6 GB)
qwen2.5:7b-instruct: 6/6, 28,5 tok/s, só 82% na GPU (3,9 de 4,8 GB; o resto na CPU/RAM). gemma4:e2b: 4/6, 115 tok/s, 100% na GPU,
seguiu o tratamento "chefe"; 2 respostas VAZIAS (suspeita: "pensar" gastou o limite de 300 tokens) e "memória 0,3 GB" implausível
(download 4,6 GB). Correções: `think:false` em todas as chamadas de chat (com recuo se o modelo recusar o parâmetro); o benchmark mede
VRAM pelo nvidia-smi e RAM do Ollama, carga fria vs morna, e rotula respostas vazias por "pensar". PENDENTE: repetir a medição e decidir.

## A11 — Energia e otimização (Etapa 6 básica) a partir da 1ª tela real da interface
Visto no print do usuário: CPU 34% em espera; conversa de fundo aparecendo no chat como "VOCÊ"; rótulos e anel cortados.
Corrigido: (1) servidor da interface só mede métricas com janela aberta (antes: nvidia-smi a cada 2 s o tempo todo) e consulta a GPU só
a cada 2ª/3ª amostra; (2) transcrição só é publicada (tela/log) se dirigida a ela; (3) `PowerManager`: tomada=desempenho, bateria=economia
(modelo pequeno `economy_model`, keep_alive 2 min, sem pré-carga do LLM, falas longas de fundo >5 s nem são transcritas), preferência
manual (auto/economia/desempenho) por voz ("modo economia/desempenho/automático", "qual o modo de energia"), botão ENERGIA e linha na UI;
(4) animação adaptativa: 30 fps ativa / 18 em espera / 11 na economia, 0 com a janela escondida, desenho mais leve na economia (menos
traços, sem partículas/varredura/falhas, DPR 1); (5) fallback de modelo prefere os configurados (não "o primeiro da lista");
(6) `--diag`: CPU por grupo (SEXTA-FEIRA/Ollama/interface incl. processos-filho/outros). Decisão do usuário: manter só Ollama/Qwen
(remover gemma4). Não prometemos economia de bateria sem medir (use Gerenciador de Tarefas > "Uso de energia" e `--diag`).
Testes: 117 + harness JS (11 mutações verificadas).

## A12 — Correções a partir dos prints do usuário (interface 14:57 e --diag 09:45)
1) A11 AFIRMOU ter corrigido os rótulos cortados do canvas, mas a edição (str.replace sem correspondência) falhou em silêncio: erro
nosso. Agora rótulos presos aos cantos + marcador "· ECONOMIA"; edições passam a usar `rep()` estrito (falha alto). 2) Rótulo ENERGIA
preso em "ECONOMIA" com a tomada ligada: a interface não ouvia o evento "power" (agora "flags"); a linha mostra também TOMADA/BATERIA.
3) Geometria: o teste do harness agora mede texto e desenho em 6 tamanhos de janela; achou anel externo cortado no topo (~35 px) em janelas
largas (raio limitado só pela largura): raio = min(largura, altura). 4) --diag: "System Idle Process" (tempo ocioso) saía como 99% de
"outros programas"; llama-server.exe (motor do Ollama, 0,6 GB) saía como programa de fora.
Medido no usuário: SEXTA-FEIRA ~0,6-0,7 GB de RAM (4%); Ollama ~0,7 GB com o motor; modelo 3B 2,0 GB 100% na GPU (VRAM total em uso 2,1 GB).
Maiores de fora: svchost 1,5 GB, claude.exe 1,3, NitroSense 0,7, msedgewebview2 0,5, explorer 0,5. CPU de 29% na tela cheia: causa ainda
DESCONHECIDA (rodar --diag com a interface aberta, após o conserto do cálculo).

## A13 — Hora, fechar e memória (relato: "não fala a hora certa, não fecha programas, não lembra")
HORA: o roteador só aceitava "que horas são" exato; o resto ia para o LLM, que NÃO tinha relógio e inventava. Agora: qualquer jeito natural de
perguntar hora/data é respondido pelo relógio (frases curtas; "a que horas começa o jogo" não conta); hora falada correta ("É uma hora e 5",
"É meio-dia"); e TODA chamada ao LLM leva "Agora: <dia, data, hora>" + ordem de nunca inventar horário.
MEMÓRIA: (a) "lembra que", "anota aí que", "não esqueça que", "lembre-se de que", "salve/guarde/registre que" salvam (arquivos não viram memória);
o LLM era induzido a dizer "vou lembrar" sem salvar: persona agora proíbe a promessa e manda usar "lembre que ..."; (b) busca ignora palavras vazias
(que, meu, qual...), ignora acentos e ordena por relevância (antes: as 5 mais novas que casassem qualquer palavra); (c) preferências/instruções
sempre vão ao modelo; (d) conversas anteriores: perguntas com pista ("lembra do que conversamos/falei", "ontem", "antes") recebem trechos da
conversa anterior + mensagens antigas que citam as palavras; sem nada, o modelo é instruído a admitir que não lembra; (e) recall: "você lembra do X",
"o que eu te falei sobre X".
FECHAR (causa AINDA NÃO CONFIRMADA no computador do usuário): nome mal ouvido ("crome") agora também funciona ao fechar; "feche essa janela/aba/programa"
age na janela da frente (nunca a da própria assistente, nem sistema); quando não acha, diz o que está aberto; logs de diagnóstico ("fechar ..." em
logs/sexta_feira.log). NOVO `--selftest --live`: abre e fecha um Bloco de Notas de verdade, confere a hora e faz um ciclo lembrar/consultar na base real.
Autoteste: Ollama distingue carga a frio de lentidão; aviso do microfone mais claro.
Testes: 132 + harness JS. Mutação: 12 defeitos plantados (desfazendo cada conserto), 12 pegos.

## Pendente
Etapas 6 (restante: limites de recursos configuráveis), 8, 9, 10, 11 (e o restante da interface) (interface, energia, documentos, internet, imagens, integração final) (voz, segundo plano/bandeja, aprendizado, interface, energia, automação, documentos,
internet, imagens, integração final).

## Problemas conhecidos
- Wake word por Whisper consome CPU a cada fala detectada (não é contínuo), mas não é tão leve quanto um modelo dedicado.
- Interromper sem dizer a palavra de ativação não é possível (de propósito, por causa do eco).
- Áudio: lista de dispositivos é provisória (Win32_SoundDevice); refinar na Etapa 2.
- Temperatura de CPU/GPU: planejada para Etapa 5 (nvidia-smi / LibreHardwareMonitor).

## Próxima etapa
Validar a Entrega A no Windows (--selftest + comandos de voz). Depois Entrega B (documentos + internet).

(Histórico) Rodar `scripts\install.ps1` no Windows, colar a saída do diagnóstico, validar chat com Ollama real; depois Etapa 2 (voz).
