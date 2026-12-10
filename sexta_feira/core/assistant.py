"""Núcleo da SEXTA-FEIRA (Etapa 1): conversa local com memória. Voz/ferramentas entram nas próximas etapas."""
from __future__ import annotations
import logging, re
from datetime import datetime
from typing import Iterator
from ..config import Config
from ..memory.store import MemoryStore
from ..models.manager import ModelManager
from ..models.ollama_client import OllamaError
from .events import EventBus
from .state import State

log = logging.getLogger("sexta.core")

_DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
_MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
_CUES = re.compile(r"\b(?:lembr\w*|conversamos|falamos|falei|disse|contei|ontem|antes|[uú]ltima vez|retom\w*|continu\w*|de novo)\b", re.I)


def agora(clock=datetime.now) -> str:
    n = clock()
    return f"{_DIAS[n.weekday()]}, {n.day} de {_MESES[n.month - 1]} de {n.year}, {n.hour:02d}:{n.minute:02d} (horário do computador)"


def build_persona(address_as: str = "") -> str:
    extra = (f" Trate o usuário por '{address_as}' de vez em quando, com naturalidade, como a F.R.I.D.A.Y. trata o Tony Stark "
             f"(no máximo uma vez por resposta, nunca em toda frase).") if address_as else ""
    return PERSONA + extra


PERSONA = (
    "Você é SEXTA-FEIRA, assistente pessoal inspirada na F.R.I.D.A.Y. Fale em português brasileiro, "
    "de forma natural, educada, objetiva e discreta, com leve bom humor quando apropriado. "
    "Respostas curtas (1 a 3 frases) por padrão, pois serão faladas em voz alta; sem listas nem formatação. "
    "Use o contexto da conversa para resolver ambiguidades (ex.: se o assunto é futebol, 'Flamengo' é o clube). "
    "Se ainda ficar ambíguo, faça UMA pergunta curta em vez de adivinhar. A fala do usuário vem de "
    "reconhecimento de voz e pode ter erros de transcrição: interprete pela intenção mais provável. "
    "Nunca invente fatos, fontes ou resultados: se não souber, diga. "
    "Comandos de controle do computador (abrir programas e pastas, procurar arquivos, criar pastas, volume, "
    "memória) são executados por outro módulo ANTES de chegarem a você. Se um pedido desse tipo chegou até "
    "você, é porque não foi reconhecido: diga que não entendeu o comando e peça para reformular; NUNCA diga "
    "que executou algo. "
    "Nunca afirme ter executado ações que não executou. "
    "Você NÃO guarda informações por conta própria: a memória só é salva quando o usuário diz 'lembre que ...'. "
    "Se ele pediu para lembrar algo e isso chegou até você, NÃO prometa que guardou: peça para ele falar 'lembre que ...'. "
    "Use SEMPRE a data e a hora informadas abaixo; nunca invente horário nem data."
)


class Assistant:
    def __init__(self, cfg: Config, models: ModelManager, memory: MemoryStore, bus: EventBus | None = None):
        self.cfg, self.models, self.memory = cfg, models, memory
        self.bus = bus or EventBus()
        self.state = State.DESLIGADA
        self.conv_id: int | None = None
        self.announce_state = True  # a camada de voz desliga isto e controla os estados
        self.clock = datetime.now
        self.persona = build_persona(getattr(cfg, "address_as", ""))

    def _set(self, st: State) -> None:
        self.state = st
        self.bus.publish("state", state=st.value)

    def set_state(self, st: State) -> None:
        self._set(st)

    def _auto(self, st: State) -> None:
        if self.announce_state or st is State.ERRO:
            self._set(st)

    def start(self) -> None:
        self._set(State.INICIANDO)
        try:
            model = self.models.ensure_installed()
        except (OllamaError, RuntimeError) as e:
            log.error("Falha ao iniciar: %s", e)
            self._set(State.ERRO)
            raise
        self.conv_id = self.memory.new_conversation()
        log.info("Iniciada com modelo %s", model)
        self.bus.publish("model", model=model)
        self._set(State.ONLINE)

    def _build_messages(self, user_text: str) -> list[dict]:
        system = self.persona + f"\nAgora: {agora(self.clock)}."
        if self.cfg.memory_enabled:
            seen, mems = set(), []
            for mid, cat, text in [*self.memory.standing(3), *self.memory.search(user_text, 5)]:   # preferências sempre + as mais relevantes
                if mid not in seen:
                    seen.add(mid); mems.append(text)
            if mems:
                system += "\nMemórias salvas pelo usuário (são fatos dele; use-as quando ajudarem):\n" + "\n".join(f"- {t}" for t in mems[:6])
            if self.conv_id and _CUES.search(user_text):                                           # "do que conversamos?", "lembra do que falei?"
                lines = [f"{'Usuário' if r == 'user' else 'Eu'}: {c[:160]}" for r, c in
                         [*self.memory.previous_messages(self.conv_id, 6), *self.memory.search_messages(user_text, self.conv_id)]]
                system += ("\nTrechos de conversas anteriores:\n" + "\n".join(lines)) if lines else \
                          "\nNão há conversas anteriores registradas sobre isso: diga que não lembra, sem inventar."
        history = self.memory.recent_messages(self.conv_id, self.cfg.context_messages) if self.conv_id else []
        return [{"role": "system", "content": system}, *history, {"role": "user", "content": user_text}]

    def ask(self, user_text: str) -> Iterator[str]:
        if self.state in (State.DESLIGADA, State.ERRO) or self.conv_id is None:
            raise RuntimeError("Assistente não está ativa.")
        self._auto(State.PROCESSANDO)
        msgs = self._build_messages(user_text)
        parts: list[str] = []
        try:
            for chunk in self.models.client.chat_stream(self.models.ensure_installed(), msgs, self.cfg.temperature):
                parts.append(chunk)
                yield chunk
        except OllamaError as e:
            log.error("Erro no modelo: %s", e)
            self._set(State.ERRO)
            raise
        finally:
            # salva também respostas interrompidas (parciais) para manter o contexto
            if parts:
                self.memory.add_message(self.conv_id, "user", user_text)
                self.memory.add_message(self.conv_id, "assistant", "".join(parts))
        self._auto(State.ONLINE)

    def stop(self) -> None:
        self._set(State.DESLIGADA)
