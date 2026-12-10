"""Ferramentas do Windows: cada uma valida, executa e VERIFICA o resultado antes de dizer que concluiu."""
from __future__ import annotations
import difflib, logging, os, re, time, urllib.parse
from datetime import datetime
from pathlib import Path
from .registry import Registry, ToolResult, ToolSpec
from .safety import (SafetyError, FOLDER_SYNONYMS, check_openable, default_roots, fold, inside, plain, strip_determiners,
                     valid_name)
from .system import SystemOps, Unsupported

log = logging.getLogger("sexta.tools")

# nome falado -> (alvo para iniciar, processo para verificar, nome falado na resposta)
APPS = {
    "chrome": ("chrome", "chrome.exe", "o Chrome"), "edge": ("msedge", "msedge.exe", "o Edge"),
    "firefox": ("firefox", "firefox.exe", "o Firefox"), "vscode": ("code", "Code.exe", "o VS Code"),
    "bloco de notas": ("notepad", "notepad.exe", "o Bloco de Notas"), "calculadora": ("calc", None, "a Calculadora"),
    "explorador": ("explorer", None, "o Explorador de Arquivos"), "word": ("winword", "WINWORD.EXE", "o Word"),
    "excel": ("excel", "EXCEL.EXE", "o Excel"), "powerpoint": ("powerpnt", "POWERPNT.EXE", "o PowerPoint"),
    "paint": ("mspaint", None, "o Paint"), "spotify": ("spotify", "Spotify.exe", "o Spotify"),
    "steam": ("steam", "steam.exe", "a Steam"), "discord": ("discord", None, "o Discord"),
    "configuracoes": ("ms-settings:", None, "as Configurações"),
}
SYNONYMS = {"google chrome": "chrome", "navegador": "chrome", "internet": "chrome", "microsoft edge": "edge",
            "vs code": "vscode", "visual studio code": "vscode", "code": "vscode", "visual studio": "vscode",
            "notepad": "bloco de notas", "bloco notas": "bloco de notas", "explorer": "explorador",
            "explorador de arquivos": "explorador", "gerenciador de arquivos": "explorador",
            "calc": "calculadora", "configuracao": "configuracoes", "ajustes": "configuracoes",
            "power point": "powerpoint", "ms word": "word", "microsoft word": "word"}
# sites que você pode pedir pelo nome: "abra o YouTube" (chave sem acento) -> (endereço, como ela fala)
SITES = {
    "youtube": ("https://www.youtube.com", "o YouTube"), "gmail": ("https://mail.google.com", "o Gmail"),
    "google": ("https://www.google.com", "o Google"), "drive": ("https://drive.google.com", "o Google Drive"),
    "maps": ("https://www.google.com/maps", "o Google Maps"), "agenda": ("https://calendar.google.com", "a Agenda do Google"),
    "docs": ("https://docs.google.com", "o Google Docs"), "planilhas": ("https://sheets.google.com", "o Google Planilhas"),
    "facebook": ("https://www.facebook.com", "o Facebook"), "instagram": ("https://www.instagram.com", "o Instagram"),
    "whatsapp": ("https://web.whatsapp.com", "o WhatsApp Web"), "twitter": ("https://x.com", "o X"),
    "linkedin": ("https://www.linkedin.com", "o LinkedIn"), "netflix": ("https://www.netflix.com", "a Netflix"),
    "prime video": ("https://www.primevideo.com", "o Prime Video"), "disney": ("https://www.disneyplus.com", "o Disney Plus"),
    "github": ("https://github.com", "o GitHub"), "chatgpt": ("https://chatgpt.com", "o ChatGPT"),
    "claude": ("https://claude.ai", "o Claude"), "wikipedia": ("https://pt.wikipedia.org", "a Wikipédia"),
    "amazon": ("https://www.amazon.com.br", "a Amazon"), "mercado livre": ("https://www.mercadolivre.com.br", "o Mercado Livre"),
    "twitch": ("https://www.twitch.tv", "a Twitch"), "reddit": ("https://www.reddit.com", "o Reddit"),
    "tiktok": ("https://www.tiktok.com", "o TikTok"), "outlook": ("https://outlook.live.com", "o Outlook"),
    "globo": ("https://www.globo.com", "o Globo"), "g1": ("https://g1.globo.com", "o G1"),
}
SITE_SYNONYMS = {"you tube": "youtube", "yt": "youtube", "e-mail": "gmail", "email": "gmail", "google drive": "drive",
                 "google maps": "maps", "mapas": "maps", "mapa": "maps", "google agenda": "agenda", "calendario": "agenda",
                 "google docs": "docs", "google planilhas": "planilhas", "whatsapp web": "whatsapp", "zap": "whatsapp",
                 "x": "twitter", "disney plus": "disney", "chat gpt": "chatgpt", "wiki": "wikipedia", "face": "facebook",
                 "insta": "instagram"}
SEARCH_SITES = {"youtube": "https://www.youtube.com/results?search_query=", "maps": "https://www.google.com/maps/search/",
                "wikipedia": "https://pt.wikipedia.org/w/index.php?search=", "amazon": "https://www.amazon.com.br/s?k=",
                "mercado livre": "https://lista.mercadolivre.com.br/", "google": "https://www.google.com/search?q="}
_DOMAIN_RX = re.compile(r"^[\w\-]+(?:\.[\w\-]+)*\.(?:com|org|net|br|io|gov|edu|app|dev|tv|me)(?:\.[a-z]{2})?(?:/\S*)?$", re.I)


def canonical_site(name: str) -> str:
    k = canonical_app(name)
    return SITE_SYNONYMS.get(k, k)


PROTECTED_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow"}
PROTECTED_IMAGES = {"explorer.exe", "applicationframehost.exe", "dwm.exe", "csrss.exe", "winlogon.exe", "svchost.exe",
                    "lsass.exe", "services.exe", "system", "taskmgr.exe", "searchhost.exe", "startmenuexperiencehost.exe"}
BROWSER_IMAGES = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
# como achar a JANELA de apps que não têm um processo próprio fácil (apps da Loja, Explorador...)
CLOSE_HINTS = {"explorador": {"cls": {"CabinetWClass"}}, "calculadora": {"titles": ["calculadora", "calculator"]},
               "paint": {"titles": ["paint"]}, "configuracoes": {"titles": ["configuracoes", "settings"]}}

KIND_EXT = {"pdf": {".pdf"}, "imagem": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
            "foto": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}, "planilha": {".xlsx", ".xls", ".csv", ".ods"},
            "documento": {".docx", ".doc", ".pdf", ".txt", ".odt", ".md"}, "apresentacao": {".pptx", ".ppt", ".odp"}}
SKIP_DIRS = {"node_modules", ".git", "__pycache__", "appdata", "$recycle.bin", ".venv"}


DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]


def hora_falada(h: int, m: int) -> str:
    """'É uma hora e 5 minutos.', 'É meio-dia.', 'São 14 horas e 35 minutos.'"""
    if h == 0 and m == 0:
        return "É meia-noite."
    if h == 12 and m == 0:
        return "É meio-dia."
    pre = "É meia-noite" if h == 0 else "É meio-dia" if h == 12 else "É uma hora" if h == 1 else f"São {h} horas"
    if m == 0:
        return pre + " em ponto."
    return pre + (" e 1 minuto." if m == 1 else f" e {m} minutos.")


def canonical_app(name: str) -> str:
    k = plain(strip_determiners(name))
    return SYNONYMS.get(k, k)


def catalog_names() -> list[str]:
    """Nomes como você os fala (para ajudar o reconhecimento de voz)."""
    names = [v[2].split(" ", 1)[1] if v[2].startswith(("o ", "a ")) else v[2] for v in APPS.values()]
    names += [v[1].split(" ", 1)[1] if v[1].startswith(("o ", "a ")) else v[1] for v in SITES.values()]
    return list(dict.fromkeys(names))


class WindowsTools:
    def __init__(self, ops: SystemOps | None = None, roots: dict[str, Path] | None = None,
                 scripts_dir: Path | None = None, alias_lookup=None, clock=None):
        self.clock = clock or datetime.now          # relógio injetável (os testes fixam a hora)
        self.ops = ops or SystemOps()
        self.roots = roots if roots is not None else default_roots()
        self.scripts_dir = Path(scripts_dir) if scripts_dir else None
        self.alias_lookup = alias_lookup or (lambda spoken: None)
        self.last_results: list[Path] = []

    # ---------- apps ----------
    def resolve_app(self, name: str, learned: str | None = None):
        """-> (alvo, processo|None, nome_falado) ou None. Ordem: aprendido > catálogo > Menu Iniciar."""
        key = canonical_app(learned or name)
        if key in APPS:
            return APPS[key]
        entries = self.ops.start_menu_entries()
        pk = {plain(n): (n, p) for n, p in entries.items()}
        if key in pk:
            n, p = pk[key]; return (("file", p), None, f"o {n}")
        sub = [v for k, v in pk.items() if key and key in k]
        if len(sub) == 1:
            n, p = sub[0]; return (("file", p), None, f"o {n}")
        return None

    def fuzzy_apps(self, name: str, cutoff: float = 0.72) -> list[tuple[str, float]]:
        """Candidatos com som parecido ('uatsapp web' ~ 'whatsapp web', 'krome' ~ 'chrome')."""
        pool = {*APPS, *SYNONYMS, *SITES, *SITE_SYNONYMS, *(plain(n) for n in self.ops.start_menu_entries())}
        key = fold(canonical_app(name))
        scored = [(c, difflib.SequenceMatcher(None, key, fold(c)).ratio()) for c in pool if len(c) >= 3]
        return sorted([x for x in scored if x[1] >= cutoff], key=lambda x: -x[1])[:3]

    def open_app(self, a: dict) -> ToolResult:
        name = a["name"]
        learned = None if a.get("recheck") else self.alias_lookup(plain(name))
        if learned and _DOMAIN_RX.match(learned):                      # apelido que aponta para um site
            return self.open_url({"url": learned})
        hit = self.resolve_app(name, learned)
        if not hit:
            site = SITES.get(canonical_site(learned or name))
            if site:                                                   # "abra o YouTube" = abrir o site no navegador
                self.ops.open_url(site[0])
                return ToolResult(True, f"Abrindo {site[1]} no navegador.", {"verified": False, "url": site[0]})
            return ToolResult(False, f"Não encontrei um programa ou site chamado {name}.", kind="not_found")
        target, image, spoken = hit
        if a.get("recheck"):                      # hipótese de aprendizado: o programa ainda estava iniciando
            if image and self.ops.wait_process(image, 8.0):
                return ToolResult(True, f"Agora vi {spoken} aberto.", {"verified": True})
            return ToolResult(False, f"{spoken.capitalize()} continua sem iniciar.", kind="not_started", learn=False)
        try:
            if isinstance(target, tuple):
                self.ops.startfile(target[1])
            else:
                self.ops.start(target)
        except Unsupported as e:
            return ToolResult(False, str(e), kind="unsupported", learn=False)
        except Exception as e:
            return ToolResult(False, f"Não consegui abrir {spoken}.", data={"error": str(e)}, kind="failed")
        if image:
            if self.ops.wait_process(image, 6.0):
                return ToolResult(True, f"Abri {spoken}.", {"verified": True})
            return ToolResult(False, f"Tentei abrir {spoken}, mas não vi o programa iniciar.", kind="not_started")
        return ToolResult(True, f"Abrindo {spoken}.", {"verified": False})

    def _match_windows(self, key: str, hit) -> list:
        wins = [w for w in self.ops.list_windows()
                if w.cls not in PROTECTED_CLASSES and w.title != "Program Manager"]
        image = hit[1] if hit else None
        if image:                                                   # programa com processo conhecido
            return [w for w in wins if w.image.lower() == image.lower()]
        h = CLOSE_HINTS.get(key, {})
        if "cls" in h:                                              # ex.: Explorador de Arquivos
            return [w for w in wins if w.cls in h["cls"]]
        names = {plain(t) for t in h.get("titles", [])} | {key}
        if hit:
            names.add(plain(strip_determiners(hit[2])))
        names = {n for n in names if len(n) >= 3}
        # janelas de navegador ficam de fora: um título como "YouTube - Chrome" é uma ABA, não o programa
        return [w for w in wins if w.image.lower() not in BROWSER_IMAGES and any(n in plain(w.title) for n in names)]

    def _site_tab(self, skey: str):
        label = plain(strip_determiners(SITES[skey][1]))
        for w in self.ops.list_windows():
            if w.image.lower() in BROWSER_IMAGES and (skey in plain(w.title) or label in plain(w.title)):
                return w, label
        return None, label

    def _visible_apps(self) -> list[str]:
        """Nomes dos programas com janela aberta agora (para dizer o que ela está enxergando)."""
        out: list[str] = []
        for w in self.ops.list_windows():
            if w.cls in PROTECTED_CLASSES or w.title == "Program Manager" or w.title.upper().startswith("SEXTA-FEIRA"):
                continue
            name = "Explorador" if w.cls == "CabinetWClass" else (w.image[:-4] if w.image.lower().endswith(".exe") else w.image) or w.title[:20]
            if name and name.lower() not in [x.lower() for x in out]:
                out.append(name)
        return out[:6]

    def close_app(self, a: dict) -> ToolResult:
        name = a["name"]
        res = self._close(a, name)
        if res.data.get("matched"):
            return res
        for cand, _score in self.fuzzy_apps(name)[:2]:                 # nome mal ouvido ("crome", "uatsapp"): tenta o parecido
            r2 = self._close(a, cand)
            if r2.data.get("matched"):
                log.info("fechar: %r entendido como %r", name, cand)
                r2.speech += f" Entendi {strip_determiners(name)} como {cand}."
                return r2
        return res

    def _close(self, a: dict, name: str) -> ToolResult:
        learned = self.alias_lookup(plain(name))
        hit = self.resolve_app(name, learned)
        key = canonical_app(learned or name)
        spoken = hit[2] if hit else f"o {strip_determiners(name)}"
        skey = canonical_site(learned or name)
        is_site = skey in SITES and not (hit and hit[1])               # programa conhecido (ex.: Spotify) tem prioridade
        try:
            wins = [] if is_site else self._match_windows(key, hit)
            log.info("fechar %r: programa=%s, site=%s, janelas encontradas=%d", name, hit[1] if hit else None, is_site, len(wins))
            if not wins:
                if is_site:                                             # "feche o YouTube" = fechar a ABA desse site
                    tab, label = self._site_tab(skey)
                    if not tab:
                        return ToolResult(True, f"Não vi {SITES[skey][1]} aberto no navegador.", {"matched": False}, kind="not_found", learn=False)
                    if a.get("force"):
                        return ToolResult(False, "Para uma aba eu não forço nada: só fecho a aba.", {"matched": True}, kind="denied", learn=False)
                    if not self.ops.ctrl_w(tab.hwnd):
                        return ToolResult(False, f"Não consegui trazer o navegador para a frente para fechar a aba d{SITES[skey][1][0]} {label}.",
                                          {"matched": True}, kind="failed", learn=False)
                    time.sleep(0.7)
                    still = any(w.hwnd == tab.hwnd and (skey in plain(w.title) or label in plain(w.title)) for w in self.ops.list_windows())
                    return (ToolResult(False, f"Mandei fechar a aba, mas {SITES[skey][1]} ainda parece aberto.", {"matched": True}, kind="failed", learn=False) if still
                            else ToolResult(True, f"Fechei a aba d{SITES[skey][1][0]} {label}.", {"matched": True}))
                seen = self._visible_apps()
                more = f" Vejo abertos: {', '.join(seen)}." if seen else " Não vejo nenhum programa com janela aberta."
                return ToolResult(True, f"Não achei nenhuma janela aberta de {strip_determiners(name)}.{more}", {"matched": False}, kind="not_found", learn=False)
            hwnds = [w.hwnd for w in wins[:8]]
            if a.get("force"):
                if any(w.image.lower() in PROTECTED_IMAGES for w in wins):
                    return ToolResult(False, "Isso faz parte do sistema; não vou forçar o fechamento.", {"matched": True}, kind="denied", learn=False)
                self.ops.kill_pids({w.pid for w in wins})
                return (ToolResult(True, f"Forcei o fechamento de {spoken}.", {"matched": True}) if self.ops.wait_closed(hwnds, 5.0)
                        else ToolResult(False, f"Não consegui forçar o fechamento de {spoken}.", {"matched": True}, kind="failed", learn=False))
            self.ops.post_close(hwnds)
        except Unsupported as e:
            return ToolResult(False, str(e), {"matched": False}, kind="unsupported", learn=False)
        if self.ops.wait_closed(hwnds, 6.0):
            return ToolResult(True, f"Fechei {spoken}." if len(hwnds) == 1 else f"Fechei as {len(hwnds)} janelas d{spoken[0]} {spoken[2:]}.", {"matched": True})
        return ToolResult(False, f"Pedi para fechar {spoken}, mas ainda há janela aberta. Talvez esteja perguntando se você quer salvar. "
                                 f"Se quiser, diga force o fechamento d{spoken[0]} {spoken[2:]}.", {"matched": True}, kind="failed", learn=False)

    def close_active(self, a: dict) -> ToolResult:
        """"feche essa janela" / "feche a aba": a janela que está na frente (a que você estava usando)."""
        try:
            fg = self.ops.foreground_window()
        except Unsupported as e:
            return ToolResult(False, str(e), kind="unsupported", learn=False)
        if fg is None or fg.cls in PROTECTED_CLASSES or fg.title == "Program Manager":
            return ToolResult(False, "Não consegui ver qual janela está na frente.", kind="failed", learn=False)
        if fg.title.upper().startswith("SEXTA-FEIRA"):
            return ToolResult(False, "A janela da frente é a minha. Diga qual programa você quer fechar.", kind="denied", learn=False)
        log.info("fechar janela da frente: %s (%s)", fg.title[:40], fg.image)
        if a.get("what") == "aba":
            if fg.image.lower() not in BROWSER_IMAGES:
                return ToolResult(False, "A janela da frente não é um navegador, então não há aba para fechar.", kind="invalid", learn=False)
            before = fg.title
            if not self.ops.ctrl_w(fg.hwnd):
                return ToolResult(False, "Não consegui trazer o navegador para a frente.", kind="failed", learn=False)
            time.sleep(0.7)
            now = next((w for w in self.ops.list_windows() if w.hwnd == fg.hwnd), None)
            if now is None or now.title != before:
                return ToolResult(True, "Fechei a aba.")
            return ToolResult(False, "Mandei fechar a aba, mas não consegui confirmar que fechou.", kind="failed", learn=False)
        self.ops.post_close([fg.hwnd])
        if self.ops.wait_closed([fg.hwnd], 6.0):
            return ToolResult(True, "Fechei a janela.")
        return ToolResult(False, "Pedi para fechar a janela, mas ela continua aberta. Talvez esteja perguntando se você quer salvar.", kind="failed", learn=False)

    # ---------- web ----------
    def open_url(self, a: dict) -> ToolResult:
        raw = a["url"].strip().rstrip(".")
        url = raw if "://" in raw else "https://" + raw
        p = urllib.parse.urlparse(url)
        if p.scheme not in ("http", "https") or not p.hostname or " " in raw or "@" in p.netloc or \
                ("." not in p.hostname and p.hostname != "localhost"):
            return ToolResult(False, "Esse endereço não parece válido.", kind="invalid", learn=False)
        self.ops.open_url(url)
        return ToolResult(True, f"Abrindo {p.hostname}.")

    def search_web(self, a: dict) -> ToolResult:
        q = a["query"].strip()
        if not q:
            return ToolResult(False, "O que devo pesquisar?", kind="invalid", learn=False)
        site = canonical_site(a.get("site") or "google")
        base = SEARCH_SITES.get(site, SEARCH_SITES["google"])
        self.ops.open_url(base + urllib.parse.quote_plus(q))
        where = SITES.get(site, ("", "o Google"))[1]
        return ToolResult(True, f"Abri a busca por {q} em {where}. Escolha o resultado na tela.")

    # ---------- pastas e arquivos ----------
    def _label(self, name: str) -> str:
        k = plain(name)
        for art in ("a ", "o ", "de ", "do ", "da ", "minha ", "meu "):
            if k.startswith(art):
                k = k[len(art):]
        return FOLDER_SYNONYMS.get(k, k)

    def _walk(self, root: Path, depth: int = 4, limit: int = 60000):
        n = 0
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            if Path(dp).relative_to(root).parts.__len__() >= depth:
                dns[:] = []
            for f in dns + fns:
                n += 1
                if n > limit:
                    return
                yield Path(dp) / f

    def _folder(self, name: str) -> Path:
        label = self._label(name)
        if label in self.roots:
            return self.roots[label]
        for r in self.roots.values():                    # subpasta com esse nome (ex.: Documentos\Faculdade)
            for p in self._walk(r, depth=2):
                if p.is_dir() and plain(p.name) == label:
                    return p
        raise SafetyError(f"Não achei a pasta {name}.")

    def open_folder(self, a: dict) -> ToolResult:
        try:
            p = self._folder(a["name"])
        except SafetyError as e:
            return ToolResult(False, str(e), kind="not_found")
        self.ops.startfile(str(p))
        return ToolResult(True, f"Abrindo a pasta {p.name}.", {"path": str(p)})

    def find_files(self, a: dict) -> ToolResult:
        words = [w for w in plain(a["query"]).split() if w]
        exts = KIND_EXT.get(plain(a.get("kind") or ""), None)
        if not words and not exts:
            return ToolResult(False, "Me diga o nome do arquivo.", kind="invalid", learn=False)
        end, found = time.time() + 8, []
        for root in self.roots.values():
            for p in self._walk(root):
                if time.time() > end:
                    break
                if p.is_file() and (not exts or p.suffix.lower() in exts) and all(w in plain(p.stem + p.suffix) for w in words):
                    found.append(p)
        found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        self.last_results = found[:10]
        if not found:
            return ToolResult(False, "Não achei nenhum arquivo com esse nome.", kind="not_found")
        names = ", ".join(p.name for p in found[:3])
        if len(found) == 1:
            return ToolResult(True, f"Achei um arquivo: {found[0].name}, em {found[0].parent.name}.", {"paths": [str(found[0])]})
        return ToolResult(True, f"Achei {len(found)} arquivos. Os mais recentes: {names}. Diga abra o primeiro para abrir.",
                          {"paths": [str(p) for p in found[:10]]})

    def open_file(self, a: dict) -> ToolResult:
        try:
            p = inside(a["path"], self.roots.values()); check_openable(p)
        except SafetyError as e:
            return ToolResult(False, str(e), kind="denied", learn=False)
        if not p.exists():
            return ToolResult(False, "Esse arquivo não existe mais.", kind="not_found")
        self.ops.startfile(str(p))
        return ToolResult(True, f"Abrindo {p.name}.")

    def open_found(self, a: dict) -> ToolResult:
        """Procura e abre SÓ se houver exatamente um arquivo; com vários, lista para você escolher."""
        r = self.find_files(a)
        if not r.ok:
            return r
        paths = r.data["paths"]
        return self.open_file({"path": paths[0]}) if len(paths) == 1 else r

    def open_result(self, a: dict) -> ToolResult:
        i = a["index"]
        if not self.last_results or not (-len(self.last_results) <= i < len(self.last_results)):
            return ToolResult(False, "Não tenho essa lista de resultados. Peça para eu procurar primeiro.", kind="not_found", learn=False)
        return self.open_file({"path": str(self.last_results[i])})

    def _unique(self, name: str) -> Path:
        c = Path(name)
        if c.is_absolute():
            return inside(c, self.roots.values())
        key, hits = plain(name), []
        for r in self.roots.values():
            for p in self._walk(r):
                if plain(p.name) == key or (p.is_file() and plain(p.stem) == key):
                    hits.append(p)
        if not hits:
            raise FileNotFoundError(name)
        if len(hits) > 1:
            raise LookupError(f"Achei {len(hits)} itens com o nome {name}. Seja mais específico.")
        return hits[0]

    def _target(self, name: str):
        try:
            return self._unique(name), None
        except FileNotFoundError:
            return None, ToolResult(False, f"Não encontrei {name}.", kind="not_found")
        except LookupError as e:
            return None, ToolResult(False, str(e), kind="ambiguous", learn=False)
        except SafetyError as e:
            return None, ToolResult(False, str(e), kind="denied", learn=False)

    def create_folder(self, a: dict) -> ToolResult:
        try:
            name = valid_name(a["name"])
            parent = self._folder(a.get("parent") or "documentos")
            target = inside(parent / name, self.roots.values())
        except SafetyError as e:
            return ToolResult(False, str(e), kind="invalid", learn=False)
        if target.is_dir():
            return ToolResult(True, f"A pasta {name} já existe em {parent.name}.")
        target.mkdir(parents=False)
        if not target.is_dir():
            return ToolResult(False, "Tentei criar a pasta, mas ela não apareceu.", kind="failed")
        return ToolResult(True, f"Criei a pasta {name} em {parent.name}.", {"path": str(target)})

    def _dest_dir(self, dest: str) -> Path:
        try:
            return self._folder(dest)
        except SafetyError:
            return inside(Path(dest), self.roots.values())

    def move_item(self, a: dict) -> ToolResult:
        src, err = self._target(a["name"])
        if err:
            return err
        try:
            d = self._dest_dir(a["dest"]); out = inside(d / src.name, self.roots.values())
        except SafetyError as e:
            return ToolResult(False, str(e), kind="denied", learn=False)
        if out.exists():
            return ToolResult(False, f"Já existe {src.name} em {d.name}; não vou sobrescrever.", kind="denied", learn=False)
        __import__("shutil").move(str(src), str(out))
        if out.exists() and not src.exists():
            return ToolResult(True, f"Movi {src.name} para {d.name}.")
        return ToolResult(False, "Não consegui confirmar que o item foi movido.", kind="failed")

    def copy_item(self, a: dict) -> ToolResult:
        import shutil
        src, err = self._target(a["name"])
        if err:
            return err
        try:
            d = self._dest_dir(a["dest"]); out = inside(d / src.name, self.roots.values())
        except SafetyError as e:
            return ToolResult(False, str(e), kind="denied", learn=False)
        if out.exists():
            return ToolResult(False, f"Já existe {src.name} em {d.name}; não vou sobrescrever.", kind="denied", learn=False)
        shutil.copytree(src, out) if src.is_dir() else shutil.copy2(src, out)
        return ToolResult(True, f"Copiei {src.name} para {d.name}.") if out.exists() else \
            ToolResult(False, "A cópia não apareceu no destino.", kind="failed")

    def rename_item(self, a: dict) -> ToolResult:
        src, err = self._target(a["name"])
        if err:
            return err
        try:
            new = valid_name(a["new"]); out = inside(src.with_name(new), self.roots.values())
        except SafetyError as e:
            return ToolResult(False, str(e), kind="invalid", learn=False)
        if out.exists():
            return ToolResult(False, f"Já existe {new}; não vou sobrescrever.", kind="denied", learn=False)
        src.rename(out)
        return ToolResult(True, f"Renomeei para {new}.") if out.exists() else ToolResult(False, "Não consegui renomear.", kind="failed")

    def delete_item(self, a: dict) -> ToolResult:
        src, err = self._target(a["name"])
        if err:
            return err
        if src in [Path(r).resolve() for r in self.roots.values()]:
            return ToolResult(False, "Não apago pastas principais.", kind="denied", learn=False)
        try:
            self.ops.recycle(str(src))
        except Unsupported as e:
            return ToolResult(False, str(e), kind="unsupported", learn=False)
        except Exception as e:
            return ToolResult(False, "Não consegui enviar para a Lixeira.", {"error": str(e)}, kind="failed", learn=False)
        return ToolResult(True, f"Enviei {src.name} para a Lixeira.") if not src.exists() else \
            ToolResult(False, "O item ainda está lá.", kind="failed", learn=False)

    def run_script(self, a: dict) -> ToolResult:
        if not self.scripts_dir or not self.scripts_dir.is_dir():
            return ToolResult(False, "A pasta de scripts autorizados não existe.", kind="not_found", learn=False)
        key = plain(a["name"])
        hits = [p for p in self.scripts_dir.iterdir() if p.suffix.lower() in (".ps1", ".bat") and plain(p.stem) == key]
        if not hits:
            return ToolResult(False, f"Não há script autorizado chamado {a['name']}.", kind="not_found", learn=False)
        try:
            code, out = self.ops.run_script(str(hits[0]))
        except Unsupported as e:
            return ToolResult(False, str(e), kind="unsupported", learn=False)
        except Exception as e:
            return ToolResult(False, "O script falhou ou demorou demais.", {"error": str(e)}, kind="failed", learn=False)
        return ToolResult(code == 0, "Script concluído." if code == 0 else f"O script terminou com erro {code}.", {"output": out},
                          kind=None if code == 0 else "failed", learn=False)

    # ---------- sistema ----------
    def set_volume(self, a: dict) -> ToolResult:
        try:
            lvl = max(0, min(100, int(a["level"])))
            self.ops.volume_keys("down", 50); self.ops.volume_keys("up", lvl // 2)
        except Unsupported as e:
            return ToolResult(False, str(e), kind="unsupported", learn=False)
        return ToolResult(True, f"Volume em cerca de {lvl} por cento.")

    def volume_step(self, a: dict) -> ToolResult:
        try:
            self.ops.volume_keys("up" if a["dir"] == "up" else "down", 5)
        except Unsupported as e:
            return ToolResult(False, str(e), kind="unsupported", learn=False)
        return ToolResult(True, "Pronto.")

    def battery(self, a: dict) -> ToolResult:
        b = self.ops.battery()
        if not b:
            return ToolResult(False, "Não consegui ler a bateria.", kind="failed", learn=False)
        plug = "conectado à tomada" if b.power_plugged else "usando a bateria"
        return ToolResult(True, f"A bateria está em {round(b.percent)} por cento, {plug}.")

    def plugged(self, a: dict) -> ToolResult:
        b = self.ops.battery()
        if not b:
            return ToolResult(False, "Não consegui ler o estado da energia.", kind="failed", learn=False)
        return ToolResult(True, "Sim, estamos na tomada." if b.power_plugged else "Não, estamos na bateria.")

    def time_now(self, a: dict) -> ToolResult:
        n = self.clock()
        return ToolResult(True, hora_falada(n.hour, n.minute), {"hour": n.hour, "minute": n.minute})

    def date_today(self, a: dict) -> ToolResult:
        n = self.clock()
        return ToolResult(True, f"Hoje é {DIAS[n.weekday()]}, {n.day} de {MESES[n.month - 1]} de {n.year}.")

    def system_status(self, a: dict) -> ToolResult:
        u = self.ops.system_usage()
        if not u:
            return ToolResult(False, "Não consegui ler o uso do computador.", kind="failed", learn=False)
        return ToolResult(True, f"A CPU está em {round(u['cpu'])} por cento e a memória em {round(u['ram'])} por cento.")


def register_windows_tools(reg: Registry, t: WindowsTools) -> None:
    S, C = "safe", "confirm"
    for name, risk, fn, desc in [
        ("open_app", S, t.open_app, lambda a: ""), ("close_active", S, t.close_active, lambda a: ""),
        ("close_app", S, t.close_app, lambda a: ""),      # fechamento educado (como o X): o programa pergunta se há algo a salvar
        ("force_close_app", C, lambda a: t.close_app({**a, "force": True}), lambda a: f"forçar o fechamento de {a['name']}, o que pode perder o que não foi salvo"),
        ("open_url", S, t.open_url, lambda a: ""), ("search_web", S, t.search_web, lambda a: ""),
        ("open_folder", S, t.open_folder, lambda a: ""), ("find_files", S, t.find_files, lambda a: ""),
        ("open_file", S, t.open_file, lambda a: ""), ("open_found", S, t.open_found, lambda a: ""), ("open_result", S, t.open_result, lambda a: ""),
        ("create_folder", S, t.create_folder, lambda a: ""),
        ("move_item", C, t.move_item, lambda a: f"mover {a['name']} para {a['dest']}"),
        ("copy_item", S, t.copy_item, lambda a: ""),
        ("rename_item", C, t.rename_item, lambda a: f"renomear {a['name']} para {a['new']}"),
        ("delete_item", C, t.delete_item, lambda a: f"enviar {a['name']} para a Lixeira"),
        ("run_script", C, t.run_script, lambda a: f"executar o script {a['name']}"),
        ("set_volume", S, t.set_volume, lambda a: ""), ("volume_step", S, t.volume_step, lambda a: ""),
        ("battery", S, t.battery, lambda a: ""), ("plugged", S, t.plugged, lambda a: ""),
        ("time_now", S, t.time_now, lambda a: ""), ("date_today", S, t.date_today, lambda a: ""),
        ("system_status", S, t.system_status, lambda a: ""),
    ]:
        reg.register(ToolSpec(name, risk, fn, desc))
