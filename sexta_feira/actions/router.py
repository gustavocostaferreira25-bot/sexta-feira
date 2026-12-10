"""Interpreta comandos em português (regras determinísticas: rápidas e previsíveis, sem depender do LLM)."""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from .safety import plain, strip_determiners, strip_trailing_fillers

I = re.IGNORECASE


@dataclass
class Call:
    tool: str
    args: dict = field(default_factory=dict)
    spoken: str = ""        # como você chamou (para aprender apelidos)


_ART = re.compile(r"^(?:o|a|os|as|um|uma)\s+", I)
_DOMAIN = re.compile(r"^[\w\-]+(?:\.[\w\-]+)*\.(?:com|org|net|br|io|gov|edu|app|dev|tv|me)(?:\.[a-z]{2})?(?:/\S*)?$", I)
_ORD = {"primeiro": 0, "segundo": 1, "terceiro": 2, "quarto": 3, "quinto": 4, "ultimo": -1, "último": -1}


def strip_article(s: str) -> str:
    return strip_determiners(s)


def _clean(text: str) -> str:
    t = text.strip().strip(".!?,; ").strip()
    t = strip_trailing_fillers(t)
    return re.sub(r"^(?:(?:por favor|pode(?:ria)?|voc[eê] pode(?:ria)?|vamos|agora|ent[aã]o)[, ]+)+", "", t, flags=I)


_RULES: list[tuple[re.Pattern, callable, bool]] = []


def rule(pattern: str, search: bool = False):
    """search=True: a frase pode CONTER o padrão (em qualquer lugar); senão ele precisa casar desde o início.
    A função pode devolver None para dizer "não era isso" e deixar as próximas regras tentarem."""
    rx = re.compile(pattern, I)
    def deco(fn):
        _RULES.append((rx, fn, search)); return fn
    return deco


# ---------- memória e aprendizado ----------
@rule(r"^quando eu (?:disser|falar|pedir) (.+?),? (?:abr[ae]r?|use|usar|entenda(?: como)?)\s+(?:o |a )?(.+)$")
def _alias(m): return Call("learn_alias", {"spoken": plain(strip_article(m[1])), "target": plain(strip_article(m[2]))})
@rule(r"^o que (?:voc[eê] )?(?:j[aá] )?aprendeu\b.*$|^quais (?:s[aã]o )?(?:os )?(?:seus )?aprendizados$")
def _learned(m): return Call("list_learnings")
@rule(r"^esque[cç]a (?:todos )?(?:os )?(?:seus )?(?:aprendizados|apelidos)$")
def _forget_learn(m): return Call("forget_learnings")
@rule(r"^(?:apague|limpe|esque[cç]a)\s+(?:toda\s+|tudo\s+(?:d?a\s+)?)?(?:a\s+)?(?:minha\s+|sua\s+)?mem[oó]ria(?:\s+e\s+o\s+hist[oó]rico)?$|^esque[cç]a tudo$")
def _wipe(m): return Call("wipe_memory")
@rule(r"^o que (?:voc[eê] )?(?:lembra|sabe)(?: (?:sobre|de|a respeito d[eo]|do|da))?\s*(.*)$")
def _recall(m): return Call("recall", {"query": m[1].strip()})
@rule(r"^(?:voc[eê]\s+)?lembra\s+(?:do|da|dos|das)\s+(.+)$|^o\s+que\s+eu\s+(?:te\s+)?(?:falei|disse|contei)(?:\s+(?:sobre|de|do|da)\s+(.+))?$")
def _recall2(m): return Call("recall", {"query": (m[1] or m[2] or "").strip()})
@rule(r"^esque[cç]a(?: que| o que| sobre| de)?\s+(.+)$")
def _forget(m): return Call("forget", {"query": m[1]})
@rule(r"^(?:ei[, ]+)?(?:lembr[ae](?:-se)?(?:\s+de)?|n[aã]o\s+esque[cç]a(?:\s+de)?|salve|guard[ae]|registr[ae]|grave|anot[ae])(?:\s+a[ií])?\s+que\s+(.+)$")
def _remember(m): return Call("remember", {"text": m[1]})
@rule(r"^(?:anot[ae](?:\s+a[ií])?|memorize|lembr[ae](?:-se)?\s+(?:disso|isso):?)\s*:?\s*(.+)$")
def _remember2(m): return Call("remember", {"text": m[1]})
@rule(r"^(?:n[aã]o|errado|n[aã]o era isso)[,. ]+(?:eu\s+)?(?:queria|quis|era|falei|disse|pedi)\s+(?:o\s+|a\s+)?(.+)$")
def _correction(m): return Call("__correct__", {"target": m[1]})

# ---------- energia ----------
@rule(r"^(?:ative\s+o\s+|entre\s+no\s+|mude\s+para\s+o\s+|coloque\s+no\s+|v[aá]\s+para\s+o\s+)?modo\s+(economia|econ[oô]mico|desempenho|autom[aá]tico)(?:\s+de\s+energia)?$")
def _power(m): return Call("set_power_mode", {"mode": plain(m[1])})
@rule(r"^(?:qual\s+(?:[eé]\s+)?o\s+)?modo\s+de\s+energia(?:\s+atual)?$|^em\s+que\s+modo\s+(?:voc[eê]\s+)?(?:est[aá]|estamos)$")
def _power_status(m): return Call("power_status")

# ---------- scripts e web ----------
@rule(r"^(?:execute|executar|rode|rodar|inicie|iniciar)\s+(?:o\s+)?script\s+(.+)$")
def _script(m): return Call("run_script", {"name": m[1]})
@rule(r"^(?:pesquis[ae]r?|procure|procura|busque|buscar|toque|ponha|coloque|ache)\s+(?:(?:a\s+m[uú]sica|o\s+v[ií]deo|o\s+clipe|por|sobre)\s+)?(.+?)\s+(?:n[oa]|em)\s+(youtube|you tube|maps|google maps|mapas|wikipedia|wikip[eé]dia|amazon|mercado livre)$")
def _site_search(m): return Call("search_web", {"query": m[1], "site": plain(m[2]).replace("google maps", "maps").replace("mapas", "maps")})
@rule(r"^(?:pesquis[ae]r?)\s+(?:(?:na internet|no google|na web|no navegador)\s+)?(?:sobre\s+|por\s+)?(.+)$")
def _web(m): return Call("search_web", {"query": m[1]})
@rule(r"^(?:procure|procura|busque|buscar)\s+(.+?)\s+(?:na internet|no google|na web)$")
def _web2(m): return Call("search_web", {"query": m[1]})

# ---------- abrir ----------
@rule(r"^(?:abr[ae]r?|acesse)\s+(?:(?:a|minha)\s+)*pasta\s+(?:de\s+|do\s+|da\s+)?(.+)$")
def _folder(m): return Call("open_folder", {"name": m[1]})
@rule(r"^(?:abr[ae]r?|acesse)\s+(?:(?:o|a|meu|minha)\s+)*(?:site|p[aá]gina|endere[cç]o)\s+(?:d[eo]s?\s+)?(.+)$")
def _site(m): return Call("open_url", {"url": m[1].replace(" ponto ", ".").replace(" ", "")})
@rule(r"^abr[ae]r?\s+(?:o\s+)?(primeiro|segundo|terceiro|quarto|quinto|[uú]ltimo)(?:\s+(?:arquivo|resultado))?$")
def _result(m): return Call("open_result", {"index": _ORD[m[1].lower()]})
@rule(r"^abr[ae]r?\s+(?:(?:o|meu)\s+)*arquivo\s+(.+)$")
def _file(m): return Call("open_found", {"query": m[1]})
@rule(r"^(?:abr[ae]r?|inicie|iniciar|ligue|execute|executar|rode|acesse|acessar|entre\s+n[oa]|v[aá]\s+(?:para|pra)|ir\s+(?:para|pra)|"
      r"quero\s+(?:abrir|ver|acessar|usar|entrar\s+n[oa])|me\s+(?:leve|leva)\s+(?:para|pra)|vamos\s+(?:abrir|ver))\s+(.+)$")
def _app(m):
    arg = strip_determiners(m[1])
    if _DOMAIN.match(arg):
        return Call("open_url", {"url": arg})
    return Call("open_app", {"name": arg}, spoken=arg)
@rule(r"^(?:force o fechamento d[eoa]s?|feche [aà] for[cç]a|mate|force)\s+(?:o\s+|a\s+)?(.+)$")
def _force_close(m): return Call("force_close_app", {"name": strip_article(m[1])}, spoken=strip_article(m[1]))
@rule(r"^(?:feche|fechar|fecha)\s+(?:(?:essa|esta|esse|este|a|o)\s+)?(janela|aba|programa|aplicativo|app)(?:\s+(?:atual|ativa|aberta|da\s+frente|em\s+foco|que\s+est[aá]\s+aberta))?$")
def _close_active(m): return Call("close_active", {"what": "aba" if m[1].lower() == "aba" else "janela"})
@rule(r"^(?:feche|fechar|fecha|finalize|encerre o programa|encerre)\s+(.+)$")
def _close(m): return Call("close_app", {"name": strip_article(m[1])}, spoken=strip_article(m[1]))

# ---------- arquivos ----------
@rule(r"^(?:procure|procura|procurar|ache|achar|localize|localizar|busque|buscar)\s+(?:por\s+)?(?:(?:o|a|um|uma|os|as)\s+)?"
      r"(?:(arquivo|pdf|imagem|foto|planilha|documento|apresenta[cç][aã]o)s?\s+)?(?:chamad[oa]\s+|com o nome\s+|de nome\s+|sobre\s+|de\s+)?(.+)$")
def _find(m): return Call("find_files", {"query": m[2], "kind": plain(m[1] or "")})
@rule(r"^cri[ae]r?\s+(?:uma\s+|a\s+)?pasta\s+(?:chamada\s+|com o nome\s+|de nome\s+|com nome\s+)?(.+?)"
      r"(?:\s+(?:em|na|no|dentro d[aeo]|dentro)\s+(?:minha\s+|meu\s+)?(?:pasta\s+)?(?:de\s+|do\s+|da\s+)?(.+))?$")
def _mkdir(m): return Call("create_folder", {"name": m[1], "parent": m[2] or ""})
@rule(r"^(?:mova|mover|move)\s+(?:o\s+|a\s+)?(?:arquivo\s+|pasta\s+)?(.+?)\s+para\s+(?:a\s+|o\s+)?(?:pasta\s+)?(.+)$")
def _move(m): return Call("move_item", {"name": m[1], "dest": m[2]})
@rule(r"^(?:copie|copiar|copia)\s+(?:o\s+|a\s+)?(?:arquivo\s+|pasta\s+)?(.+?)\s+para\s+(?:a\s+|o\s+)?(?:pasta\s+)?(.+)$")
def _copy(m): return Call("copy_item", {"name": m[1], "dest": m[2]})
@rule(r"^(?:renomeie|renomear)\s+(?:o\s+|a\s+)?(?:arquivo\s+|pasta\s+)?(.+?)\s+para\s+(.+)$")
def _rename(m): return Call("rename_item", {"name": m[1], "new": m[2]})
@rule(r"^(?:apague|apagar|exclua|excluir|delete|deletar|remova|remover)\s+(?:o\s+|a\s+)?(?:arquivo\s+|pasta\s+)?(.+)$")
def _delete(m): return Call("delete_item", {"name": m[1]})

# ---------- sistema ----------
@rule(r"^(?:(?:ponha|coloque|deixe|ajuste)\s+(?:o\s+)?)?volume\s+(?:em|no|para|a)?\s*(\d{1,3})\s*(?:%|por cento)?$")
def _vol(m): return Call("set_volume", {"level": int(m[1])})
@rule(r"^(?:aumente|aumenta|suba|sobe|aumentar)\s+(?:o\s+)?volume\b")
def _volup(m): return Call("volume_step", {"dir": "up"})
@rule(r"^(?:diminua|diminui|abaixe|abaixa|reduza|diminuir)\s+(?:o\s+)?volume\b")
def _voldown(m): return Call("volume_step", {"dir": "down"})
@rule(r"(?:quanto|qual|como|n[ií]vel).*\bbateria\b", search=True)
def _bat(m): return Call("battery")
@rule(r"\b(?:estamos|est[aá]|estou)\b.*\b(?:tomada|carregando)\b|^(?:na )?tomada\??$", search=True)
def _plug(m): return Call("plugged")
_NOT_NOW = re.compile(r"\ba que horas\b|\bque horas?\s+(?:come[cç]a|termina|abre|fecha|passa|vai|vou|voc[eê]|o\s|a\s|[eé]\s+o|[eé]\s+a)", I)


@rule(r"\b(?:que\s+horas?|que\s+hor[aá]rio|qual\s+(?:[eé]\s+)?(?:a|o)\s+(?:hora|hor[aá]rio)|"
      r"(?:diga|diz|dizer|fale|fala|falar|informe|informar|me\s+d[aê])\s+(?:me\s+)?(?:a|as|o)\s+(?:hora|horas|hor[aá]rio)|tem\s+horas|"
      r"horas\s+por\s+favor|hor[aá]rio\s+(?:de\s+)?agora)\b", search=True)
def _time(m):
    t = m.string
    return None if len(t.split()) > 7 or _NOT_NOW.search(t) else Call("time_now")
@rule(r"\b(?:que\s+dia\s+(?:[eé]\s+)?hoje|que\s+dia\s+da\s+semana|(?:em\s+)?que\s+dia\s+estamos|hoje\s+[eé]\s+que\s+dia|"
      r"qual\s+(?:[eé]\s+)?a\s+data(?:\s+de\s+hoje)?|que\s+data\s+(?:[eé]\s+)?hoje|data\s+de\s+hoje)\b", search=True)
def _date(m): return None if len(m.string.split()) > 8 else Call("date_today")
@rule(r"uso d[ae] (?:cpu|mem[oó]ria)|^como est[aá] o (?:computador|pc|notebook)$")
def _sys(m): return Call("system_status")


_SPLIT = re.compile(r"\s*,?\s*(?:e\s+)?(?:depois|em seguida|ent[aã]o)\s+|\s+e\s+(?=(?:abr[ae]|feche|procure|cri[ae]|pesquis[ae]|aument[ae]|diminu[ai]|abaix[ae]|ache|localize)\b)", I)


class Router:
    def route(self, text: str) -> Call | None:
        t = _clean(text)
        for rx, fn, srch in _RULES:
            m = rx.search(t) if srch else rx.match(t)
            if m:
                c = fn(m)
                if c is not None:
                    return c
        return None

    def route_sequence(self, text: str) -> list[Call] | None:
        """'abra o Chrome e depois pesquise gatos' -> 2 ações. Só divide se TODAS as partes forem comandos."""
        parts = [p for p in _SPLIT.split(_clean(text)) if p and p.strip()]
        if len(parts) > 1:
            calls = [self.route(p) for p in parts]
            if all(calls):
                return calls
        c = self.route(text)
        return [c] if c else None
