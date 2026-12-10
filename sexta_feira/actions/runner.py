"""Executor de ações: confirmação de ações sensíveis, verificação, auditoria e ciclo de aprendizado com erros."""
from __future__ import annotations
import logging, time
from dataclasses import dataclass
from .registry import Registry, ToolResult
from .router import Call, Router, strip_article
from .safety import SafetyError, plain

log = logging.getLogger("sexta.actions")
LEARNABLE = {"open_app", "find_files", "open_folder"}


@dataclass
class Pending:
    description: str
    calls: list[Call]
    utterance: str


@dataclass
class Outcome:
    speech: str
    ok: bool = True
    pending: Pending | None = None


class ActionRunner:
    def __init__(self, registry: Registry, router: Router, tools, learning, audit, regression):
        self.registry, self.router, self.tools = registry, router, tools
        self.learning, self.audit, self.regression = learning, audit, regression
        self.last: tuple[str, Call] | None = None       # última ação bem-sucedida (para "não, eu queria...")

    # ---------- entrada ----------
    def plan(self, text: str) -> list[Call] | None:
        return self.router.route_sequence(text)

    def execute(self, calls: list[Call], utterance: str = "", confirmed_first: bool = False) -> Outcome:
        speeches: list[str] = []
        for i, call in enumerate(calls):
            if call.tool == "__correct__":
                return self._correct(call)
            spec = self.registry.get(call.tool)
            if spec.risk == "confirm" and not (confirmed_first and i == 0):
                return Outcome(" ".join(speeches), True, Pending(spec.describe(call.args), calls[i:], utterance))
            res = self._run_one(call, utterance)
            speeches.append(res.speech)
            if not res.ok:
                return Outcome(" ".join(speeches), False)
            self.last = (utterance, call)
        return Outcome(" ".join(speeches), True)

    # ---------- uma chamada ----------
    def _call(self, call: Call) -> ToolResult:
        spec = self.registry.get(call.tool)
        try:
            res = spec.fn(call.args)
        except SafetyError as e:
            res = ToolResult(False, str(e), kind="denied", learn=False)
        except Exception as e:  # uma ferramenta com bug nunca derruba a assistente
            log.exception("Falha na ferramenta %s", call.tool)
            res = ToolResult(False, "Tive um erro ao executar isso.", {"error": str(e)}, kind="failed")
        self.audit.write(call.tool, call.args, res.ok, res.speech, spec.sensitive)
        return res

    def _run_one(self, call: Call, utterance: str) -> ToolResult:
        res = self._call(call)
        if res.ok or not res.learn or call.tool not in LEARNABLE:
            return res
        try:
            return self._recover(call, res, utterance)
        except Exception:                      # o aprendizado nunca pode piorar uma falha: devolve o erro original
            log.exception("Falha no ciclo de aprendizado")
            return res

    # ---------- erro -> análise -> hipótese -> tentativa -> verificação -> registro ----------
    @staticmethod
    def _key(call: Call) -> str:
        return plain(str(call.args.get("name") or call.args.get("query") or ""))

    def _recover(self, call: Call, res: ToolResult, utterance: str) -> ToolResult:
        key = self._key(call)
        name = call.args.get("name") or call.args.get("query") or ""
        exp = self.learning.record_error(call.tool, key, res.kind or "failed", res.speech)       # 1-3 identifica e registra
        known = self.learning.find_solution(call.tool, res.kind or "failed", key)                 # 10 consulta experiência anterior
        if known:
            sid, sol = known
            r2 = self._call(Call(sol["tool"], sol["args"], call.spoken))
            if r2.ok:
                self.learning.bump(sid)
                return ToolResult(True, r2.speech, r2.data)
        for hyp, alt in self._hypotheses(call, res):                                              # 4-5 causa provável / solução
            self.learning.set_hypothesis(exp, hyp)
            self.learning.set_attempt(exp, alt)                                                   # 6 tenta corrigir (seguro)
            r2 = self._call(Call(alt["tool"], alt["args"], call.spoken))                          # 7 executa de novo
            if r2.ok and (r2.data.get("verified", True)):                                         # 8 só vale se VERIFICADO
                self.learning.validate(exp, alt)                                                  # 9 registra a solução validada
                self._after_validated(call, alt, utterance)
                return ToolResult(True, r2.speech + " Aprendi isso para a próxima vez.", r2.data)
            if r2.ok:                                                                             # funcionou, mas NÃO dá para verificar (ex.: site no navegador)
                if call.tool == "open_app" and alt["tool"] == "open_app":
                    self.learning.add_alias(plain(strip_article(str(call.args["name"]))), plain(alt["args"]["name"]), validated=False)
                return ToolResult(True, f"{r2.speech} Entendi {name} como {alt['args'].get('name', alt['args'].get('query', ''))}.", r2.data)
        return res

    def _hypotheses(self, call: Call, res: ToolResult):
        name = call.args.get("name") or call.args.get("query") or ""
        if call.tool == "open_app":
            if res.kind == "not_found":
                for cand, score in self.tools.fuzzy_apps(name)[:2]:
                    yield (f"'{name}' é parecido com '{cand}' (similaridade {score:.2f})", {"tool": "open_app", "args": {"name": cand}})
            elif res.kind == "not_started":
                yield ("o programa ainda estava iniciando", {"tool": "open_app", "args": {"name": name, "recheck": True}})
        elif call.tool == "find_files" and res.kind == "not_found":
            words = str(name).split()
            if len(words) > 1:
                yield ("o nome completo é específico demais; tentando sem a última palavra",
                       {"tool": "find_files", "args": {**call.args, "query": " ".join(words[:-1])}})
        elif call.tool == "open_folder" and res.kind == "not_found":
            import difflib
            labels = list(self.tools.roots)
            for c in difflib.get_close_matches(plain(str(name)), labels, n=1, cutoff=0.75):
                yield (f"'{name}' é parecido com a pasta '{c}'", {"tool": "open_folder", "args": {"name": c}})

    def _after_validated(self, call: Call, alt: dict, utterance: str) -> None:
        if call.tool == "open_app" and alt["tool"] == "open_app" and not alt["args"].get("recheck"):
            spoken = plain(strip_article(str(call.args["name"])))
            self.learning.add_alias(spoken, plain(alt["args"]["name"]), validated=True)
            if utterance:
                self.regression.add(utterance, "open_app", {"name": plain(alt["args"]["name"])})

    # ---------- correções do usuário ----------
    def _correct(self, call: Call) -> Outcome:
        target = call.args["target"]
        if not self.last:
            return Outcome("Não tenho nenhuma ação recente para corrigir.", False)
        last_utt, last = self.last
        if last.tool == "open_app":
            res = self._run_one(Call("open_app", {"name": strip_article(target)}, spoken=target), "")
            if not res.ok:
                self.learning.record_feedback("open_app", plain(str(last.args["name"])), f"corrigido para {target}, mas falhou")
                return Outcome(res.speech, False)
            spoken = plain(strip_article(str(last.spoken or last.args["name"])))
            tgt = plain(strip_article(target))
            self.learning.add_alias(spoken, tgt, validated=True)           # só depois de funcionar
            self.learning.record_feedback("open_app", spoken, f"corrigido para {target}", {"tool": "open_app", "args": {"name": tgt}})
            if last_utt:
                self.regression.add(last_utt, "open_app", {"name": tgt})
            self.last = (last_utt, Call("open_app", {"name": tgt}, spoken=tgt))
            return Outcome(f"{res.speech} Anotei: da próxima vez, {spoken} abre {tgt}.", True)
        self.learning.record_feedback(last.tool, self._key(last), f"correção: {target}")
        return Outcome("Anotado. Vou levar sua correção em conta.", True)

    # ---------- usado pelos testes de regressão ----------
    def resolve_utterance(self, utterance: str):
        calls = self.router.route_sequence(utterance)
        if not calls:
            return None
        c = calls[0]
        if c.tool == "open_app":
            alias = self.learning.get_alias(plain(strip_article(str(c.args["name"]))))
            return ("open_app", {"name": alias or plain(c.args["name"])})
        return (c.tool, c.args)
