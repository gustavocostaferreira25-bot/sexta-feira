# Estado, problemas conhecidos e roteiro

Última versão: **A13** (132 testes + teste de interface em 6 tamanhos de janela). Este documento existe para o projeto poder ser retomado depois sem recomeçar do zero.

## Medições reais (notebook do autor)

Acer Nitro V ANV15-51 · Core i5 (4 núcleos rápidos + 4 lentos) · RTX 4050 6 GB · 16 GB RAM · Windows 11.

| Item | Resultado |
|---|---|
| Reconhecimento (Whisper `small`, CPU, int8) | ~2 s para 2 s de áudio (tempo real) |
| `qwen2.5:7b-instruct` | 28,5 tok/s; **só 82% na GPU** (3,9 de 4,8 GB; o resto na CPU); 6/6 no teste em português |
| `qwen2.5:3b-instruct` | 2,0 GB, 100% na GPU (usado na bateria) |
| `gemma4:e2b` | 115 tok/s, 100% na GPU, 4/6 (2 respostas vazias, suspeita: o "pensar" gastou o limite de tokens); **não foi re-testado nem adotado** |
| 1º trecho do modelo / ações | 0,7–1,4 s / ~0,1 s |
| RAM da SEXTA-FEIRA (serviço) | ~0,6 GB (4%); com o motor do Ollama ~0,7 GB |

## Problemas conhecidos (não resolvidos)

1. **Fechar programas por voz:** o autor relatou que não fecha. A implementação usa as janelas (WM_CLOSE) e passou nos testes simulados, mas **a causa real no Windows nunca foi confirmada**. Rode `--selftest --live`.
2. **Cobertura de comandos limitada.** O roteador é por regras. O que não casa vira conversa, e o modelo de 7B às vezes **afirma que fez** (ex.: "Vou abrir o Bloco de Notas e escrever Oi") sem executar nada. É o maior defeito funcional.
3. **Hora e memória:** corrigidas na A13 (relógio no prompt, busca por relevância, conversas anteriores), mas **não validadas pelo autor**.
4. **CPU em espera com a interface aberta** (~20–30% do sistema todo): causa não identificada. Use `--diag` (CPU por grupo) com a janela aberta.
5. **Reconhecimento em CPU** limita a latência. Há `scripts/install_gpu_stt.ps1` (opção CUDA com volta automática para CPU), **não testada**.
6. **A palavra de ativação** usa o Whisper (não há modelo "sexta-feira" no openWakeWord): consome CPU quando há fala de fundo.
7. Cosmético: o PowerShell 5.1 mostra acentos errados nas mensagens dos `.ps1` (faltam BOM UTF-8).

## Próximos passos (projetados, não implementados)

1. **Agente com chamada de ferramentas** (prioridade): quando o roteador não reconhece o pedido, o modelo escolhe as ferramentas do registro (Ollama `tools`), executadas pela mesma camada de segurança e confirmação; o que ela diz ter feito vem **só do resultado verificado das ferramentas**. Junto: detecção de pedido imperativo, e **trava contra falsas promessas** (frases do modelo como "vou abrir…", "abri…" sem ferramenta executada são substituídas por "não executei nada").
2. **Ferramentas novas:** escrever texto num programa (`SendInput` Unicode; o programa-alvo é obrigatório e identificado; bloqueia terminais/Executar/administrador; confere com `WM_GETTEXT`), criar/ler arquivos de texto, **timers e lembretes** com agendador persistente, e "o que você sabe fazer".
3. **Internet (Etapa 9):** pesquisa com fontes e resumo. **Documentos (Etapa 8):** PDF, Word, Excel, PowerPoint e formatação ABNT. **Imagens (Etapa 10):** ComfyUI.
4. **Interface completa (Etapa 5/6):** gerenciador de memória, trocar voz e modelo, configurar a palavra de ativação, limites de recursos.
5. **Tarefas longas** com planejador e **executável** (Etapa 11).

## Decisões de projeto

Local-first; reconhecimento na CPU para preservar a VRAM do modelo de linguagem; o modelo pequeno entra na bateria e o grande na tomada; comandos por regras antes do modelo (rápidos e previsíveis); confirmação em ações sensíveis; aprendizado por memória, apelidos e testes de regressão (sem alterar pesos do modelo).

## Práticas que evitaram erros

- **Edição estrita:** `str.replace` sem correspondência passa em silêncio (uma "correção" nunca foi aplicada e foi anunciada como feita). Edições automáticas devem falhar se não acharem o trecho.
- **Teste de mutação manual:** desfazer cada conserto de propósito e conferir que algum teste falha (já achou testes fracos).
- **Teste da interface em vários tamanhos de janela** (achou o anel cortado).
- Medir antes de opinar (`--diag`, `--models`, `--selftest --live`).
