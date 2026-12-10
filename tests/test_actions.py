import json, tempfile, time
from pathlib import Path
import numpy as np
import pytest
from sexta_feira.actions.audit import AuditLog
from sexta_feira.actions.memory_tools import MemoryTools, register_memory_tools
from sexta_feira.actions.registry import Registry
from sexta_feira.actions.router import Router
from sexta_feira.actions.runner import ActionRunner
from sexta_feira.actions.safety import SafetyError, check_openable, inside, valid_name
from sexta_feira.actions.system import SystemOps, Unsupported
from sexta_feira.actions.windows_tools import WindowsTools, register_windows_tools
from sexta_feira.learning.regression import RegressionStore
from sexta_feira.learning.store import LearningStore
from sexta_feira.memory.store import MemoryStore
from sexta_feira.voice.commands import parse_yes_no


class FakeOps(SystemOps):
    APP_WINDOWS = {"chrome": ("Nova guia - Google Chrome", "chrome.exe", "Chrome_WidgetWin_1"),
                   "notepad": ("Sem título - Bloco de Notas", "notepad.exe", "Notepad"),
                   "calc": ("Calculadora", "ApplicationFrameHost.exe", "ApplicationFrameWindow"),
                   "explorer": ("Documentos", "explorer.exe", "CabinetWClass")}

    def __init__(self):
        self.running, self.started, self.recycled, self.killed, self.urls, self.vol = set(), [], [], [], [], []
        self.menu = {"Google Chrome": "C:/x/chrome.lnk", "Microsoft Edge": "C:/x/edge.lnk", "Meu Editor Legal": "C:/x/ed.lnk"}
        self.fail_start, self.stubborn, self.windows, self._n = False, False, [], 100
        self.closed_hwnds, self.tab_closed, self.foreground = [], [], None

    def add_window(self, title, image, cls="X"):
        from sexta_feira.actions.system import Win
        self._n += 1
        w = Win(self._n, title, self._n, cls, image); self.windows.append(w); self.running.add(image); return w
    def start(self, t):
        if self.fail_start: raise RuntimeError("boom")
        self.started.append(t)
        img = {"chrome": "chrome.exe", "msedge": "msedge.exe", "notepad": "notepad.exe"}.get(t, t)
        self.running.add(img)
        if t in self.APP_WINDOWS:
            title, image, cls = self.APP_WINDOWS[t]; self.add_window(title, image, cls)
    def startfile(self, p): self.started.append(p)
    def open_url(self, u): self.urls.append(u)
    def process_running(self, i): return i in self.running
    def wait_process(self, i, timeout=5, gone=False): return self.process_running(i) != gone
    def list_windows(self): return list(self.windows)
    def foreground_window(self): return self.foreground
    def post_close(self, hwnds):
        self.closed_hwnds += list(hwnds)
        if not self.stubborn:                          # janela teimosa (ex.: "Deseja salvar?") não fecha
            self.windows = [w for w in self.windows if w.hwnd not in hwnds]
    def alive(self, hwnds): return sum(1 for w in self.windows if w.hwnd in hwnds)
    def wait_closed(self, hwnds, timeout=6.0): return self.alive(hwnds) == 0
    def ctrl_w(self, hwnd):
        self.tab_closed.append(hwnd)
        for w in self.windows:
            if w.hwnd == hwnd: w.title = "Nova guia - Google Chrome"
        return True
    def kill_pids(self, pids):
        self.killed.append(sorted(pids)); self.windows = [w for w in self.windows if w.pid not in pids]; return True
    def taskkill(self, i, force=False): raise AssertionError("taskkill não deve ser usado")
    def recycle(self, p):
        self.recycled.append(p); Path(p).unlink() if Path(p).is_file() else __import__("shutil").rmtree(p)
    def volume_keys(self, k, n): self.vol.append((k, n))
    def start_menu_entries(self): return self.menu
    def battery(self):
        import types; return types.SimpleNamespace(percent=73.0, power_plugged=True)
    def system_usage(self): return {"cpu": 12.0, "ram": 55.0}
    def run_script(self, p): return 0, "feito"


def make(tmp=None):
    d = Path(tmp or tempfile.mkdtemp())
    docs = d / "Documentos"; docs.mkdir(exist_ok=True)
    (d / "Downloads").mkdir(exist_ok=True)
    scripts = d / "scripts"; scripts.mkdir(exist_ok=True)
    mem = MemoryStore(":memory:"); L = LearningStore(mem)
    ops = FakeOps()
    t = WindowsTools(ops, {"documentos": docs, "downloads": d / "Downloads"}, scripts, L.get_alias,
                     clock=lambda: __import__("datetime").datetime(2026, 11, 12, 14, 35))
    reg = Registry(); register_windows_tools(reg, t); register_memory_tools(reg, MemoryTools(mem, L))
    R = ActionRunner(reg, Router(), t, L, AuditLog(d / "actions.log"), RegressionStore(d / "reg.json"))
    return R, ops, d, mem, L


def say(R, u, confirm=False):
    calls = R.plan(u)
    assert calls, f"não roteou: {u}"
    return R.execute(calls, u, confirmed_first=confirm)


# ---------- segurança ----------
def test_safety_rules():
    d = Path(tempfile.mkdtemp())
    assert inside(d / "a" / "b.txt", [d])
    with pytest.raises(SafetyError): inside("/etc/passwd", [d])
    with pytest.raises(SafetyError): inside(d / ".." / "x", [d])
    for bad in ("", "a/b", "a\\b", "con", "x?y", "a" * 200): 
        with pytest.raises(SafetyError): valid_name(bad)
    assert valid_name("Faculdade 2026") == "Faculdade 2026"
    for ext in (".exe", ".bat", ".ps1", ".lnk", ".vbs"):
        with pytest.raises(SafetyError): check_openable(Path("x" + ext))
    check_openable(Path("x.pdf"))


# ---------- ferramentas ----------
def test_open_app_verified_and_graceful_close_is_immediate():
    R, ops, d, *_ = make()
    o = say(R, "abra o chrome")
    assert o.ok and "Chrome" in o.speech and "chrome" in ops.started
    o = say(R, "feche o chrome")                       # fechamento educado (como o X): sem confirmação
    assert o.pending is None and o.ok and "Fechei" in o.speech and not ops.windows and not ops.killed


def test_open_app_not_started_is_not_reported_as_done():
    R, ops, *_ = make()
    ops.wait_process = lambda i, timeout=5, gone=False: False     # o programa nunca aparece
    o = say(R, "abra o chrome")
    assert not o.ok and "não vi o programa iniciar" in o.speech


def test_create_folder_and_refuses_bad_names_and_outside_roots():
    R, ops, d, *_ = make()
    o = say(R, "crie uma pasta chamada Faculdade em documentos")
    assert o.ok and (d / "Documentos" / "Faculdade").is_dir()
    assert say(R, "crie uma pasta chamada Faculdade em documentos").speech.startswith("A pasta Faculdade já existe")
    assert not say(R, "crie uma pasta chamada a:b em documentos").ok


def test_find_and_open_files_and_block_executables():
    R, ops, d, *_ = make()
    docs = d / "Documentos"
    (docs / "relatorio final.pdf").write_text("x"); (docs / "relatorio rascunho.docx").write_text("x"); (docs / "setup.exe").write_text("x")
    o = say(R, "procure o relatório")
    assert o.ok and "2 arquivos" in o.speech
    o = say(R, "abra o primeiro")
    assert o.ok and ops.started[-1].endswith((".pdf", ".docx"))
    n = len(ops.started)
    assert not R.tools.open_file({"path": str(docs / "setup.exe")}).ok and len(ops.started) == n   # .exe nunca abre
    assert not R.tools.open_file({"path": "/etc/passwd"}).ok


def test_delete_move_rename_require_confirmation_and_never_overwrite():
    R, ops, d, *_ = make()
    docs = d / "Documentos"; (docs / "a.txt").write_text("1")
    o = say(R, "apague o arquivo a.txt")
    assert o.pending and (docs / "a.txt").exists() and not ops.recycled          # nada aconteceu ainda
    o = R.execute(o.pending.calls, "", confirmed_first=True)
    assert o.ok and (docs / "a.txt").exists() is False and len(ops.recycled) == 1  # foi para a Lixeira (simulada)
    (docs / "b.txt").write_text("b"); (d / "Downloads" / "b.txt").write_text("outro")
    o = say(R, "mova b.txt para downloads")                         # ambíguo (existem dois b.txt): nada é movido
    assert (docs / "b.txt").read_text() == "b" and (d / "Downloads" / "b.txt").read_text() == "outro"
    res = R.tools.move_item({"name": str(docs / "b.txt"), "dest": "downloads"})
    assert not res.ok and "não vou sobrescrever" in res.speech and (docs / "b.txt").exists()
    (docs / "c.txt").write_text("c")
    assert R.tools.rename_item({"name": "c.txt", "new": "d.txt"}).ok and (docs / "d.txt").exists()
    assert not R.tools.delete_item({"name": "../../etc/passwd"}).ok


def test_ambiguous_name_is_refused():
    R, ops, d, *_ = make()
    (d / "Documentos" / "x.txt").write_text("1"); (d / "Downloads" / "x.txt").write_text("2")
    res = R.tools.delete_item({"name": "x.txt"})
    assert not res.ok and res.kind == "ambiguous"


def test_run_script_only_from_allowed_folder_with_confirmation():
    R, ops, d, *_ = make()
    (d / "scripts" / "backup.ps1").write_text("echo oi")
    o = say(R, "execute o script backup")
    assert o.pending and "backup" in o.pending.description
    assert R.execute(o.pending.calls, "", confirmed_first=True).ok
    assert not R.tools.run_script({"name": "../../evil"}).ok


def test_system_info_and_volume_and_url():
    R, ops, d, *_ = make()
    assert "73" in say(R, "quanto de bateria temos?").speech
    assert "tomada" in say(R, "estamos na tomada?").speech
    assert say(R, "que horas são").speech == "São 14 horas e 35 minutos."
    say(R, "volume em 40"); assert ops.vol == [("down", 50), ("up", 20)]
    say(R, "abra google.com"); assert ops.urls[-1] == "https://google.com"
    assert not R.tools.open_url({"url": "javascript:alert(1)"}).ok
    assert not R.tools.open_url({"url": "http://user@evil.com"}).ok
    say(R, "pesquise gatos fofos"); assert "gatos+fofos" in ops.urls[-1]


def test_sequences_only_split_when_all_parts_are_commands():
    R, ops, *_ = make()
    assert len(R.plan("abra o chrome e depois abra o edge")) == 2
    assert [c.tool for c in R.plan("abra o chrome e pesquise gatos")] == ["open_app", "search_web"]
    assert len(R.plan("pesquise gatos e cachorros")) == 1
    assert R.plan("bom dia, tudo bem?") is None


# ---------- memória por voz ----------
def test_memory_by_voice_and_forget_needs_confirmation():
    R, ops, d, mem, L = make()
    assert say(R, "lembre que eu prefiro respostas curtas").ok
    assert "respostas curtas" in say(R, "o que você lembra sobre respostas").speech
    assert not say(R, "lembre que minha senha é 1234").ok                          # nunca guarda credenciais
    o = say(R, "esqueça respostas curtas")
    assert o.pending and mem.search("respostas")                                    # ainda não apagou
    R.execute(o.pending.calls, "", confirmed_first=True)
    assert not mem.search("respostas")
    o = say(R, "apague toda a memória"); assert o.pending and o.pending.description.startswith("apagar toda")


# ---------- aprendizado ----------
def test_learning_cycle_error_hypothesis_validated_and_reused():
    R, ops, d, mem, L = make()
    o = say(R, "abra o crome")                                  # erro de nome -> hipótese -> tentativa -> validação
    assert o.ok and "Aprendi" in o.speech and ops.started[-1] == "chrome"
    c = L.counts(); assert c["validated"] == 1 and c["aliases"] == 1
    n_exp = len(L.list_learnings(50))
    o2 = say(R, "abra o crome")                                 # agora usa o que aprendeu, sem novo erro
    assert o2.ok and "Aprendi" not in o2.speech and len(L.list_learnings(50)) == n_exp


def test_unverified_attempt_is_not_marked_validated():
    R, ops, *_ = make(); L = R.learning
    ops.wait_process = lambda i, timeout=5, gone=False: False   # nada confirma
    o = say(R, "abra o crome")
    assert not o.ok and L.counts()["validated"] == 0            # tentativa não verificada NÃO vira solução validada


def test_user_correction_becomes_alias_and_regression_case():
    R, ops, d, mem, L = make()
    say(R, "abra o navegador")                                  # vai para o Chrome (padrão)
    o = say(R, "não, eu queria o edge")
    assert o.ok and "msedge" in ops.started[-1] or "edge" in ops.started[-1]
    assert say(R, "abra o navegador").speech.startswith("Abri o Edge")
    assert R.regression.cases() and R.regression.replay(R.resolve_utterance) == []
    # se uma mudança futura quebrar a correção antiga, a regressão acusa
    L.wipe()
    assert R.regression.replay(R.resolve_utterance) != []


def test_alias_by_voice_and_review_and_erase():
    R, ops, d, mem, L = make()
    say(R, "quando eu disser editor, abra o bloco de notas")
    assert say(R, "abra o editor").speech.startswith("Abri o Bloco de Notas")
    assert "apelido" in say(R, "o que você aprendeu").speech
    o = say(R, "esqueça os aprendizados"); assert o.pending
    R.execute(o.pending.calls, "", confirmed_first=True); assert L.counts()["aliases"] == 0


def test_find_files_broadens_query_when_nothing_found():
    R, ops, d, mem, L = make()
    (d / "Documentos" / "relatorio vendas.pdf").write_text("x")
    o = say(R, "procure o relatório vendas 2025")
    assert o.ok and "Aprendi" in o.speech and L.counts()["validated"] == 1


def test_audit_log_never_stores_memory_content():
    R, ops, d, mem, L = make()
    say(R, "lembre que meu segredo é azul"); say(R, "abra o chrome")
    log = (d / "actions.log").read_text(encoding="utf-8")
    assert "azul" not in log and "<oculto>" in log and "open_app" in log


def test_yes_no_parsing():
    for y in ("sim", "Pode sim.", "confirmo", "claro"): assert parse_yes_no(y) is True
    for n in ("não", "Cancela", "melhor não"): assert parse_yes_no(n) is False
    assert parse_yes_no("talvez amanhã") is None


# ---------- integração com a voz ----------
def _loop_with_actions():
    from tests.test_voice import FakeMic, FakeSTT, FakeTTS
    from sexta_feira.voice.loop import VoiceLoop
    R, ops, d, mem, L = make()
    states, ev, tts, stt = [], [], FakeTTS(), FakeSTT()
    loop = VoiceLoop(FakeMic(), stt, tts, lambda t: iter(["Resposta do modelo. "]), lambda s: states.append(s),
                     lambda t, **k: ev.append((t, k)), 25.0, actions=R)
    return loop, stt, tts, R, ops, d, states


def hear2(loop, stt, text):
    stt.script.append(text)
    loop.handle_segment(np.zeros(480, dtype=np.int16))
    loop.wait_actions()


def test_voice_executes_actions_and_confirms_destructive_ones():
    from sexta_feira.core.state import State
    loop, stt, tts, R, ops, d, states = _loop_with_actions()
    hear2(loop, stt, "Sexta-feira, abra o chrome")
    assert "chrome" in ops.started and tts.spoken[-1].startswith("Abri o Chrome")
    assert State.EXECUTANDO in states
    (d / "Documentos" / "teste.txt").write_text("x")
    hear2(loop, stt, "apague o arquivo teste.txt")
    assert "Posso enviar teste.txt para a Lixeira? Diga sim ou não." in tts.spoken[-1] and not ops.recycled
    hear2(loop, stt, "sim")
    assert len(ops.recycled) == 1 and "Lixeira" in tts.spoken[-1]
    (d / "Documentos" / "outro.txt").write_text("x")
    hear2(loop, stt, "apague o arquivo outro.txt"); hear2(loop, stt, "não")
    assert tts.spoken[-1] == "Cancelado." and len(ops.recycled) == 1 and (d / "Documentos" / "outro.txt").exists()


def test_voice_confirmation_expires_and_other_speech_cancels_it():
    loop, stt, tts, R, ops, d, states = _loop_with_actions()
    (d / "Documentos" / "t.txt").write_text("x")
    hear2(loop, stt, "Sexta-feira, apague o arquivo t.txt")
    t = [loop.clock() + 100]; loop.clock = lambda: t[0]
    hear2(loop, stt, "sim")                                           # tarde demais: expirou
    assert not ops.recycled
    loop.clock = __import__("time").monotonic
    hear2(loop, stt, "apague o arquivo t.txt"); hear2(loop, stt, "que horas são")   # outra fala cancela a pendência
    assert not ops.recycled and "horas" in tts.spoken[-1]
    hear2(loop, stt, "sim"); assert not ops.recycled


def test_non_command_still_goes_to_the_language_model():
    loop, stt, tts, R, ops, d, states = _loop_with_actions()
    hear2(loop, stt, "Sexta-feira, qual a capital da França")
    assert tts.spoken[-1] == "Resposta do modelo."


# ---------- sites ----------
def test_open_known_sites_by_name():
    R, ops, d, *_ = make()
    o = say(R, "abra o youtube")
    assert o.ok and ops.urls[-1] == "https://www.youtube.com" and "YouTube" in o.speech and not ops.started
    say(R, "abra o gmail"); assert ops.urls[-1] == "https://mail.google.com"
    say(R, "abra o whatsapp"); assert ops.urls[-1] == "https://web.whatsapp.com"
    say(R, "abra o google maps"); assert ops.urls[-1] == "https://www.google.com/maps"
    say(R, "abra o chrome"); assert "chrome" in ops.started            # programas continuam sendo programas


def test_search_inside_a_site_opens_results_without_claiming_to_play():
    R, ops, d, *_ = make()
    o = say(R, "pesquise receita de bolo no youtube")
    assert ops.urls[-1] == "https://www.youtube.com/results?search_query=receita+de+bolo" and "Escolha o resultado" in o.speech
    say(R, "toque a música Evidências no youtube")
    assert "search_query=Evid%C3%AAncias" in ops.urls[-1]
    say(R, "procure restaurantes no maps"); assert ops.urls[-1].startswith("https://www.google.com/maps/search/")
    say(R, "pesquise gatos fofos"); assert ops.urls[-1].startswith("https://www.google.com/search?q=")   # sem site = Google
    assert [c.tool for c in R.plan("abra o youtube e pesquise gatos no youtube")] == ["open_app", "search_web"]


def test_alias_pointing_to_a_website():
    R, ops, d, mem, L = make()
    say(R, "quando eu disser faculdade, abra portal.universidade.edu.br")
    o = say(R, "abra a faculdade")
    assert o.ok and ops.urls[-1] == "https://portal.universidade.edu.br"


def test_misspelled_site_is_used_but_not_marked_validated():
    R, ops, d, mem, L = make()
    o = say(R, "abra o youtub")
    assert o.ok and ops.urls[-1] == "https://www.youtube.com" and "Entendi" in o.speech and "Aprendi" not in o.speech
    assert L.counts()["validated"] == 0                       # não dá para verificar que o navegador abriu o site
    assert L.get_alias("youtub") == "youtube"                 # mas o apelido fica guardado (não validado)
    n = len(ops.urls)
    o2 = say(R, "abra o youtub")
    assert o2.ok and len(ops.urls) == n + 1 and "Entendi" not in o2.speech      # na 2ª vez abre direto


def test_learning_failure_never_breaks_the_action():
    R, ops, d, mem, L = make()
    L.record_error = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("banco travado"))
    o = say(R, "abra o crome")                         # o aprendizado explode, mas a resposta continua coerente
    assert o.ok is False and "Não encontrei" in o.speech



# ---------- fala natural: "meu", "pra mim", "acesse", som parecido ----------
def test_possessives_fillers_and_natural_verbs():
    R, ops, d, *_ = make()
    for phrase in ("abra o meu WhatsApp web", "abre meu whatsapp web pra mim agora", "acesse o whatsapp web",
                   "entre no zap", "quero abrir o meu zap", "vá para o whatsapp"):
        ops.urls.clear()
        o = say(R, phrase)
        assert o.ok and ops.urls == ["https://web.whatsapp.com"], phrase
    ops.urls.clear(); say(R, "entre no youtube"); assert ops.urls == ["https://www.youtube.com"]
    say(R, "abra o meu chrome por favor"); assert "chrome" in ops.started
    assert say(R, "feche o meu chrome pra mim").ok
    assert [c.tool for c in R.plan("abra a minha pasta downloads")] == ["open_folder"]
    assert [c.tool for c in R.plan("abra meu arquivo relatório")] == ["open_found"]


def test_sound_alike_names_from_bad_recognition_are_understood():
    from sexta_feira.actions.safety import fold, strip_determiners, strip_trailing_fillers
    assert fold("WhatsApp web") == fold("uatsapp web") and fold("Chrome") == fold("krome")
    assert strip_determiners("o meu WhatsApp web") == "WhatsApp web"
    assert strip_trailing_fillers("abra o chrome pra mim agora, por favor") == "abra o chrome"
    for heard, url in (("uatsapp web", "https://web.whatsapp.com"), ("iutube", "https://www.youtube.com")):
        R, ops, d, *_ = make()
        o = say(R, f"abra o meu {heard}")
        assert o.ok and ops.urls[-1] == url, heard


def test_stt_vocabulary_has_your_apps_sites_and_learned_aliases():
    from sexta_feira.voice.stt import WhisperSTT
    from sexta_feira.actions.windows_tools import catalog_names
    names = catalog_names()
    assert "WhatsApp Web" in names and "YouTube" in names and "Chrome" in names and "Bloco de Notas" in names
    stt = WhisperSTT(); stt.set_vocabulary(names + ["faculdade"])
    assert "WhatsApp Web" in stt.vocabulary and "faculdade" in stt.vocabulary and len(stt.vocabulary) < 700


# ---------- fechar programas pela JANELA ----------
def test_close_app_stubborn_window_is_reported_honestly_and_force_needs_confirmation():
    R, ops, d, *_ = make()
    say(R, "abra o chrome")
    ops.stubborn = True                                          # a janela não fecha (ex.: "Deseja salvar?")
    o = say(R, "feche o chrome")
    assert not o.ok and "ainda há janela aberta" in o.speech and not ops.killed
    o = say(R, "force o fechamento do chrome")                   # forçar pede confirmação e avisa do risco
    assert o.pending and "forçar" in o.pending.description and "não foi salvo" in o.pending.description
    ops.stubborn = False
    o = R.execute(o.pending.calls, "", confirmed_first=True)
    assert o.ok and len(ops.killed) == 1 and not ops.windows


def test_close_app_without_windows_says_so_instead_of_claiming_it_closed():
    R, ops, d, *_ = make()
    o = say(R, "feche o chrome")
    assert o.ok and "Não achei nenhuma janela aberta" in o.speech and "Fechei" not in o.speech


def test_close_apps_that_have_no_known_process_by_window_title_or_class():
    R, ops, d, *_ = make()
    say(R, "abra a calculadora"); say(R, "abra o bloco de notas")
    ops.add_window("Program Manager", "explorer.exe", "Progman")                 # área de trabalho: intocável
    o = say(R, "feche a calculadora")                                             # app da Loja (ApplicationFrameHost)
    assert o.ok and "Calculadora" in o.speech and not any(w.title == "Calculadora" for w in ops.windows)
    assert say(R, "feche o meu bloco de notas pra mim").ok and not any("Bloco de Notas" in w.title for w in ops.windows)
    say(R, "abra o explorador"); ops.add_window("Downloads", "explorer.exe", "CabinetWClass")
    o = say(R, "feche o explorador")
    assert o.ok and "2 janelas" in o.speech
    assert [w.title for w in ops.windows] == ["Program Manager"]                  # nunca fecha a área de trabalho/barra


def test_close_a_website_closes_only_its_tab_and_never_the_whole_browser():
    R, ops, d, *_ = make()
    yt = ops.add_window("YouTube - Google Chrome", "chrome.exe", "Chrome_WidgetWin_1")
    other = ops.add_window("Gmail - Google Chrome", "chrome.exe", "Chrome_WidgetWin_1")
    o = say(R, "feche o youtube")
    assert o.ok and ops.tab_closed == [yt.hwnd] and not ops.closed_hwnds         # Ctrl+W na aba; nenhuma janela fechada
    assert other in ops.windows and yt in ops.windows
    o = say(R, "feche o instagram")
    assert o.ok and "Não vi" in o.speech and ops.tab_closed == [yt.hwnd]


def test_force_never_kills_system_processes():
    R, ops, d, *_ = make()
    ops.add_window("Documentos", "explorer.exe", "CabinetWClass")
    o = say(R, "force o fechamento do explorador")
    o = R.execute(o.pending.calls, "", confirmed_first=True)
    assert not o.ok and "sistema" in o.speech and not ops.killed


# ---------- chat digitado: mesmo caminho da voz, sem precisar de microfone ----------
def _chat_loop():
    loop, stt, tts, R, ops, d, states = _loop_with_actions()
    ev = []
    loop.publish = lambda t, **k: ev.append((t, k))
    loop.responder.publish = loop.publish
    return loop, tts, R, ops, d, ev


def test_typed_chat_runs_commands_and_the_model_without_speaking_by_default():
    loop, tts, R, ops, d, ev = _chat_loop()
    loop.handle_text("abra o youtube"); loop.wait_actions()
    assert ops.urls[-1] == "https://www.youtube.com" and tts.spoken == []                    # texto, sem voz
    assert ("assistant_text", {"text": "Abrindo o YouTube no navegador."}) in ev and ("transcript", {"text": "abra o youtube"}) in ev
    loop.handle_text("qual a capital da França"); loop.wait_actions()
    assert ("assistant_text", {"text": "Resposta do modelo."}) in ev and tts.spoken == []
    loop.handle_text("que horas são", speak=True); loop.wait_actions()                        # com o botão de voz ligado, ela fala
    assert "horas" in tts.spoken[-1]
    loop.handle_text("Sexta-feira, abra o chrome", speak=True); loop.wait_actions()          # palavra de ativação digitada é ignorada
    assert "chrome" in ops.started


def test_typed_chat_confirms_dangerous_actions_with_typed_yes_no():
    loop, tts, R, ops, d, ev = _chat_loop()
    (d / "Documentos" / "teste.txt").write_text("x")
    loop.handle_text("apague o arquivo teste.txt"); loop.wait_actions()
    assert not ops.recycled and any("Posso enviar teste.txt para a Lixeira" in k.get("text", "") for t, k in ev)
    loop.handle_text("não"); loop.wait_actions()
    assert not ops.recycled and (d / "Documentos" / "teste.txt").exists()
    loop.handle_text("apague o arquivo teste.txt"); loop.wait_actions()
    loop.handle_text("sim"); loop.wait_actions()
    assert len(ops.recycled) == 1


def test_chat_text_is_bounded_and_empty_is_ignored():
    loop, tts, R, ops, d, ev = _chat_loop()
    loop.handle_text("   "); loop.handle_text(None)
    assert ev == []
    loop.handle_text("a" * 900); loop.wait_actions()
    assert next(k["text"] for t, k in ev if t == "transcript") == "a" * 500


def test_long_typed_answers_are_not_cut_nor_held_for_voice():
    from tests.test_voice import FakeMic, FakeSTT, FakeTTS
    from sexta_feira.voice.loop import VoiceLoop
    ev, tts = [], FakeTTS()
    loop = VoiceLoop(FakeMic(), FakeSTT(), tts, lambda t: iter(["Um. Dois. Três. Quatro. Cinco. "]), lambda s: None,
                     lambda t, **k: ev.append((t, k)), 25.0, max_spoken_sentences=3)
    loop.handle_text("explique"); loop.responder.wait_idle()
    assert [k["text"] for t, k in ev if t == "assistant_text"] == ["Um.", "Dois.", "Três.", "Quatro.", "Cinco."]   # chat mostra tudo
    assert tts.spoken == [] and loop.responder.pending == []                                                      # nada fica "retido para continuar"


# ---------- HORA: qualquer jeito de perguntar; nunca inventada ----------
def test_every_natural_way_to_ask_the_time_or_date_is_answered_by_the_clock_not_the_model():
    R, ops, d, *_ = make()
    for phrase in ("que horas são", "Que horas são agora?", "qual o horário", "que horário é", "qual é a hora", "me diz as horas", "tem horas?",
                   "pode me dizer as horas", "Sexta-feira, que horas são aí", "diga as horas por favor"):
        o = say(R, phrase); assert o.ok and o.speech == "São 14 horas e 35 minutos.", phrase
    for phrase in ("que dia é hoje", "qual a data de hoje", "que dia da semana é hoje", "em que dia estamos", "hoje é que dia"):
        assert say(R, phrase).speech == "Hoje é quinta-feira, 12 de novembro de 2026.", phrase
    for phrase in ("a que horas começa o jogo", "que horas você acorda", "que horas o mercado abre amanhã"):
        assert R.plan(phrase) is None, phrase                                  # isto é conversa, não consulta ao relógio


def test_spoken_time_is_good_portuguese():
    from sexta_feira.actions.windows_tools import hora_falada
    assert hora_falada(14, 35) == "São 14 horas e 35 minutos." and hora_falada(1, 5) == "É uma hora e 5 minutos."
    assert hora_falada(12, 0) == "É meio-dia." and hora_falada(0, 0) == "É meia-noite." and hora_falada(0, 40) == "É meia-noite e 40 minutos."
    assert hora_falada(9, 1) == "São 9 horas e 1 minuto." and hora_falada(18, 0) == "São 18 horas em ponto." and hora_falada(12, 7) == "É meio-dia e 7 minutos."


def test_the_language_model_is_always_told_the_real_date_and_time_and_not_to_invent():
    from sexta_feira.core.assistant import Assistant, agora
    from sexta_feira.models.manager import ModelManager
    from sexta_feira.models.ollama_client import OllamaClient
    from sexta_feira.config import Config
    from datetime import datetime
    cfg = Config(); mem = MemoryStore(":memory:")
    a = Assistant(cfg, ModelManager(cfg, OllamaClient("http://x")), mem); a.clock = lambda: datetime(2026, 11, 12, 2, 35); a.conv_id = mem.new_conversation()
    sysmsg = a._build_messages("qual horário que o jogo começa?")[0]["content"]
    assert "Agora: quinta-feira, 12 de novembro de 2026, 02:35" in sysmsg and "nunca invente horário" in sysmsg


# ---------- FECHAR: nome mal ouvido, janela da frente, mensagem honesta ----------
def test_closing_understands_misheard_names_like_opening_does():
    R, ops, d, *_ = make()
    say(R, "abra o chrome")
    o = say(R, "feche o crome")                                            # o reconhecimento escreveu "crome"
    assert o.ok and "Fechei" in o.speech and "Entendi crome como chrome" in o.speech and not ops.windows


def test_closing_something_not_open_says_what_IS_open_instead_of_pretending():
    R, ops, d, *_ = make()
    say(R, "abra o chrome"); say(R, "abra o bloco de notas")
    o = say(R, "feche o excel")
    assert o.ok and "Não achei nenhuma janela aberta de excel" in o.speech and "Vejo abertos: chrome, notepad" in o.speech and len(ops.windows) == 2
    assert "Não vejo nenhum programa" in say(make()[0], "feche o word").speech


def test_close_the_window_or_tab_in_front():
    R, ops, d, *_ = make()
    w = ops.add_window("Relatório - Bloco de Notas", "notepad.exe", "Notepad"); ops.foreground = w
    o = say(R, "feche essa janela"); assert o.ok and o.speech == "Fechei a janela." and w not in ops.windows
    for phrase in ("feche a janela", "fecha o programa", "feche essa janela atual"):
        ops.foreground = ops.add_window("X", "x.exe"); assert say(R, phrase).ok
    tab = ops.add_window("Receita - Google Chrome", "chrome.exe", "Chrome_WidgetWin_1"); ops.foreground = tab
    o = say(R, "feche a aba"); assert o.ok and o.speech == "Fechei a aba." and ops.tab_closed[-1] == tab.hwnd and tab in ops.windows
    ops.foreground = ops.add_window("Bloco", "notepad.exe"); o = say(R, "feche a aba")
    assert not o.ok and "não é um navegador" in o.speech


def test_closing_the_front_window_never_touches_the_system_or_the_assistant_itself():
    R, ops, d, *_ = make()
    ops.foreground = None; assert not say(R, "feche essa janela").ok
    ops.foreground = ops.add_window("Program Manager", "explorer.exe", "Progman"); assert not say(R, "feche essa janela").ok
    ops.foreground = ops.add_window("", "explorer.exe", "Shell_TrayWnd"); assert not say(R, "feche essa janela").ok
    ops.foreground = ops.add_window("SEXTA-FEIRA · AGUARDANDO ATIVAÇÃO", "msedge.exe", "Chrome_WidgetWin_1")
    o = say(R, "feche essa janela"); assert not o.ok and "é a minha" in o.speech and not ops.closed_hwnds


# ---------- LEMBRAR: jeitos naturais, busca relevante, preferências sempre, conversas anteriores ----------
def test_every_natural_way_to_ask_to_remember_is_saved_and_never_a_false_promise():
    R, ops, d, mem, L = make()
    phrases = ("lembra que meu time é o Flamengo, o clube", "lembre-se de que moro em Curitiba", "anota aí que tenho prova segunda",
               "não esqueça que amanhã é meu aniversário", "salve que a senha do wifi é azul", "memorize meu CPF termina em 12", "lembre isso: gosto de café")
    for ph in phrases:
        o = R.execute(R.plan(ph), ph)
        if "senha" in ph: assert not o.ok                                   # credenciais nunca são salvas
        else: assert o.ok and "Anotado" in o.speech, ph
    assert len(mem.recent(10)) == 6
    assert R.plan("guarde o arquivo relatório") is None and R.plan("salve o documento") is None   # arquivos NÃO viram "memória"


def test_recall_phrasings_find_what_was_saved():
    R, ops, d, mem, L = make()
    mem.remember("fato", "Meu time é o Flamengo, o clube de futebol"); mem.remember("fato", "Meu aniversário é em março")
    for ph, expect in (("você lembra do meu time", "Flamengo"), ("o que eu te falei sobre o aniversario", "março"), ("o que você lembra sobre o meu time", "Flamengo"),
                       ("lembra do que eu falei sobre aniversário", "março")):
        o = say(R, ph); assert expect in o.speech, (ph, o.speech)


def test_memory_search_ranks_by_relevance_ignores_filler_words_and_accents():
    mem = MemoryStore(":memory:")
    mem.remember("fato", "Meu time é o Flamengo")
    for i in range(12): mem.remember("fato", f"Meu carro número {i} é azul")         # 12 memórias que também têm "meu" (e são mais novas)
    mem.remember("fato", "Meu aniversário é em março")
    assert [t for _, _, t in mem.search("qual é o meu time?")] == ["Meu time é o Flamengo"]          # antes: as 5 mais novas, irrelevantes
    assert [t for _, _, t in mem.search("quando é meu aniversario")] == ["Meu aniversário é em março"]  # sem acento também acha
    assert mem.search("o que é que eu qual") == []                                                  # só palavras vazias: nada, em vez de lixo
    mem.remember("fato", "Meu time de vôlei favorito é o Minas")                                    # MAIS NOVA, mas menos relevante para a pergunta
    assert mem.search("o time do flamengo")[0][2] == "Meu time é o Flamengo"                         # 2 palavras batidas ganham de 1, mesmo sendo mais antiga
    assert mem.search("o time do flamengo", limit=1)[0][2] == "Meu time é o Flamengo"


def test_preferences_are_always_given_to_the_model_and_other_memories_only_when_relevant():
    from sexta_feira.core.assistant import Assistant
    from sexta_feira.models.manager import ModelManager
    from sexta_feira.models.ollama_client import OllamaClient
    from sexta_feira.config import Config
    cfg = Config(); mem = MemoryStore(":memory:")
    mem.remember("preferencia", "Prefiro respostas curtas"); mem.remember("fato", "Meu time é o Flamengo"); mem.remember("fato", "Moro em Curitiba")
    a = Assistant(cfg, ModelManager(cfg, OllamaClient("http://x")), mem); a.conv_id = mem.new_conversation()
    sysmsg = a._build_messages("qual é o meu time?")[0]["content"]
    assert "Prefiro respostas curtas" in sysmsg and "Meu time é o Flamengo" in sysmsg and "Curitiba" not in sysmsg


def test_the_assistant_can_recall_earlier_conversations_and_admits_when_it_cannot():
    from sexta_feira.core.assistant import Assistant
    from sexta_feira.models.manager import ModelManager
    from sexta_feira.models.ollama_client import OllamaClient
    from sexta_feira.config import Config
    cfg = Config(); mem = MemoryStore(":memory:")
    a = Assistant(cfg, ModelManager(cfg, OllamaClient("http://x")), mem)
    a.conv_id = mem.new_conversation()                                           # a conversa de ONTEM
    mem.add_message(a.conv_id, "user", "Estou montando o meu TCC sobre energia solar"); mem.add_message(a.conv_id, "assistant", "Ótimo tema! Quer começar pelo sumário?")
    first = a._build_messages("lembra do que conversamos?")[0]["content"]
    assert "Não há conversas anteriores" in first                                 # ainda não existe conversa anterior: não inventa
    a.conv_id = mem.new_conversation()                                           # serviço reiniciou: conversa nova (HOJE)
    sysmsg = a._build_messages("lembra do que conversamos ontem?")[0]["content"]
    assert "Trechos de conversas anteriores" in sysmsg and "TCC sobre energia solar" in sysmsg and "sumário" in sysmsg
    assert "TCC" in a._build_messages("o que eu falei sobre o TCC antes?")[0]["content"]
    assert "Trechos de conversas" not in a._build_messages("qual a capital da França?")[0]["content"]   # sem pista de memória, sem gastar contexto
    sysmsg = a._build_messages("oi")[0]["content"]; assert "Você NÃO guarda informações por conta própria" in sysmsg


# ---------- autoteste ao vivo (com o Windows simulado) ----------
def test_live_selftest_reports_whether_closing_really_works():
    from sexta_feira.config import Config
    from sexta_feira.selftest import live_checks
    cfg = Config(); mem = MemoryStore(":memory:")
    ops = FakeOps(); import sexta_feira.selftest as st; st.time.sleep = lambda s: None
    res = live_checks(cfg, ops, mem); names = {n: (s, d) for s, n, d in res}
    assert names["AO VIVO: abrir e fechar o Bloco de Notas"][0].strip() == "OK" and "fechou" in names["AO VIVO: abrir e fechar o Bloco de Notas"][1]
    assert names["AO VIVO: lembrar e consultar"][0].strip() == "OK" and names["AO VIVO: hora falada"][0].strip() == "OK"
    assert mem.recent(5) == []                                                   # o teste limpa o que criou
    ops2 = FakeOps(); ops2.stubborn = True                                       # janela teimosa: o teste TEM que acusar a falha
    r2 = {n: (s, d) for s, n, d in live_checks(cfg, ops2, MemoryStore(":memory:"))}
    assert r2["AO VIVO: abrir e fechar o Bloco de Notas"][0] == "FALHA" and "NÃO fechou" in r2["AO VIVO: abrir e fechar o Bloco de Notas"][1]
    class Blind(FakeOps):                                                        # não consegue ler as janelas (permissão): também acusa
        def list_windows(self): return []
    r3 = {n: (s, d) for s, n, d in live_checks(cfg, Blind(), MemoryStore(":memory:"))}
    assert r3["AO VIVO: abrir e fechar o Bloco de Notas"][0] == "FALHA" and "não achei a janela dele" in r3["AO VIVO: abrir e fechar o Bloco de Notas"][1]
