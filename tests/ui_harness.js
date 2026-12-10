// Executa o JavaScript da interface com um DOM simulado: pega erros de execução e confere o comportamento.
const fs = require("fs"), vm = require("vm");
const html = fs.readFileSync(process.argv[2], "utf8");
const CW = +process.argv[3] || 900, CH = +process.argv[4] || 600;       // tamanho do desenho (janela larga ou estreita)
const src = html.match(/<script>([\s\S]*)<\/script>/)[1].replace("__TOKEN__", "tok123").replace("__ADDRESS__", "chefe");

const noop = () => {};
let drawn = 0; const ops = { beginPath: 0, fillRect: 0 };
const geo = { minX: 1e9, maxX: -1e9, minY: 1e9, maxY: -1e9 }, texts = [];
const ext = (x, y) => { if (isFinite(x) && isFinite(y)) { geo.minX = Math.min(geo.minX, x); geo.maxX = Math.max(geo.maxX, x); geo.minY = Math.min(geo.minY, y); geo.maxY = Math.max(geo.maxY, y); } };
function ctx2d() {
  const store = {};
  return new Proxy(store, {
    get: (t, p) => (p in t ? t[p] : p === "clearRect" ? () => { drawn++; } : p === "moveTo" || p === "lineTo" ? (x, y) => ext(x, y) : p === "arc" ? (x, y, r) => { ext(x - r, y - r); ext(x + r, y + r); } : p === "ellipse" ? (x, y, rx, ry) => { ext(x - rx, y - ry); ext(x + rx, y + ry); } : p === "fillText" ? (t, x, y) => texts.push({ t, x, y, align: store.textAlign }) : p === "beginPath" ? () => { ops.beginPath++; } : p === "fillRect" ? () => { ops.fillRect++; } : (p === "createLinearGradient" || p === "createRadialGradient" ? () => ({ addColorStop: noop }) :
      p === "measureText" ? () => ({ width: 10 }) : noop)),
    set: (t, p, v) => { t[p] = v; return true; },
  });
}
class El {
  constructor(id) { this.id = id; this.children = []; this.style = { setProperty: noop }; this._txt = ""; this.listeners = {};
    this.className = ""; this.disabled = false; this.value = ""; this.placeholder = ""; this.scrollTop = 0; this.scrollHeight = 999; this.clientWidth = CW; this.clientHeight = CH; this.width = 0; this.height = 0;
    const set = new Set(); this.classList = { add: c => set.add(c), remove: c => set.delete(c), contains: c => set.has(c),
      toggle: (c, on) => { (on ?? !set.has(c)) ? set.add(c) : set.delete(c); } }; }
  get textContent() { return this._txt; } set textContent(v) { this._txt = String(v); if (v === "") this.children = []; }
  appendChild(c) { this.children.push(c); return c; } prepend(c) { this.children.unshift(c); }
  removeChild(c) { this.children = this.children.filter(x => x !== c); } get lastChild() { return this.children[this.children.length - 1]; }
  addEventListener(ev, fn) { this.listeners[ev] = fn; } getContext() { return this._ctx ||= ctx2d(); }
  get parentElement() { return { clientWidth: CW, clientHeight: CH }; }
}
const els = {}; const created = [];
const document = { hidden: false, body: new El("body"), documentElement: new El("html"), title: "",
  getElementById: id => (els[id] ||= new El(id)), createElement: () => { const e = new El("new"); created.push(e); return e; } };
const sources = []; const posts = [];
class EventSource { constructor(url) { this.url = url; this.l = {}; sources.push(this); } addEventListener(ev, fn) { this.l[ev] = fn; }
  emit(ev, data) { this.l[ev] && this.l[ev]({ data: JSON.stringify(data) }); } }
let frames = []; let now = 1000;
const win = { devicePixelRatio: 2, addEventListener: noop };
const sandbox = { document, window: win, EventSource, performance: { now: () => now }, setInterval: noop, setTimeout: (f) => 1, clearTimeout: noop, Math, JSON, Date, console,
  fetch: (u, o) => { posts.push({ u, o }); return Promise.resolve({}); }, requestAnimationFrame: f => frames.push(f), Array, Number, String, Object };
win.document = document; vm.createContext(sandbox);
vm.runInContext(src, sandbox);

const run = n => { for (let i = 0; i < n; i++) { now += 16; const f = frames; frames = []; f.forEach(fn => fn(now)); } };
const eq = (a, b, m) => { if (a !== b) { console.error("FALHOU:", m, "->", JSON.stringify(a), "!=", JSON.stringify(b)); process.exit(1); } };
const es = sources[0]; eq(es.url, "/events?token=tok123", "SSE usa o token");
run(60);                                                                    // sem conexão: desenha sem erro
eq(els.stateName.textContent, "SEM CONEXÃO", "estado inicial");

const status = (o = {}) => ({ mode: "active", state: "AGUARDANDO ATIVAÇÃO", mic_enabled: true, mic_active: true, silent: false,
  conversation: false, model: "qwen2.5:7b-instruct", voice: "piper", error: null, uptime_s: 3725,
  power: { mode: "desempenho", pref: "auto", plugged: true, percent: 100 }, ...o });
es.emit("snapshot", { status: status(), metrics: { cpu: 41, ram: 62, ram_gb: 9.8, gpu: 12, vram_used: 4300, vram_total: 6141, temp: 55, battery: 87, plugged: true, net: true },
  history: [{ k: "voce", t: "10:00:01", x: "abra o chrome" }, { k: "sexta", t: "10:00:02", x: "Abri o Chrome." }] });
eq(els.stateName.textContent, "AGUARDANDO ATIVAÇÃO", "snapshot define o estado");
eq(els.rMic.textContent, "ATIVO", "microfone ativo"); eq(els.rUp.textContent, "1 h 2 min", "tempo ativa");
eq(els.vCpu.textContent, "41%", "CPU"); eq(els.vVram.textContent, "4300 / 6141 MB", "VRAM"); eq(els.vBat.textContent, "87%  ⚡ TOMADA", "bateria");
eq(els.bVram.style.width.startsWith("70.0"), true, "barra VRAM = 4300/6141 = 70%");
eq(els.rNet.textContent, "CONECTADA", "rede");
eq(els.feed.children.length, 2, "histórico carregado"); eq(els.heard.textContent, "VOCÊ › abra o chrome", "legenda ouvida");

const STATES = ["ESCUTANDO", "PROCESSANDO", "EXECUTANDO TAREFA", "FALANDO", "MODO SILENCIOSO", "REPOUSO", "PAUSADA", "ERRO", "INICIANDO", "DESLIGADA", "ECONOMIA DE ENERGIA", "ONLINE"];
for (const s of STATES) { es.emit("state", { state: s, status: status({ state: s }) }); eq(els.stateName.textContent, s, "estado " + s);
  for (let i = 0; i < 4; i++) { es.emit("level", { v: 50 + i * 400 }); run(8); } }             // nenhum estado quebra o desenho
es.emit("state", { state: "ONLINE", status: status({ mic_enabled: false, mic_active: false }) });
eq(els.rMic.textContent, "DESLIGADO", "mic desligado"); eq(els.bMic.className, "off", "botão do mic");

es.emit("log", { k: "erro", t: "10:01:00", x: "<img src=x onerror=alert(1)>" });
eq(els.feed.children[0].children[2].textContent, "<img src=x onerror=alert(1)>", "texto entra como texto, não como HTML");
for (let i = 0; i < 100; i++) es.emit("log", { k: "voce", t: "10:02:00", x: "fala " + i });
eq(els.feed.children.length, 80, "feed limitado a 80");

es.emit("flags", { status: status({ mode: "paused" }) }); eq(els.bPause.textContent, "RETOMAR", "botão retomar");
els.bPause.listeners.click(); eq(JSON.parse(posts.at(-1).o.body).cmd, "resume", "pausada -> resume"); eq(posts.at(-1).o.headers["X-Token"], "tok123", "POST com token");
es.emit("flags", { status: status({ mode: "rest" }) }); els.bRest.listeners.click(); eq(JSON.parse(posts.at(-1).o.body).cmd, "wake", "repouso -> wake");
es.emit("flags", { status: status() }); els.bMic.listeners.click(); eq(JSON.parse(posts.at(-1).o.body).cmd, "mic_off", "mic");
els.bSil.listeners.click(); eq(JSON.parse(posts.at(-1).o.body).cmd, "silent_on", "silencioso");
const n = posts.length; els.bQuit.listeners.click(); eq(posts.length, n, "ENCERRAR só abre a confirmação"); eq(els.modal.classList.contains("show"), true, "modal aberto");
els.mNo.listeners.click(); eq(els.modal.classList.contains("show"), false, "cancelar fecha");
els.bQuit.listeners.click(); els.mYes.listeners.click(); eq(JSON.parse(posts.at(-1).o.body).cmd, "quit", "confirmar encerra");
els.bPriv.listeners.click(); eq(document.body.classList.contains("private"), true, "modo privacidade");
es.emit("error", {}); eq(els.stateName.textContent, "SEM CONEXÃO", "queda de conexão é mostrada"); run(30);
// ----- chat -----
es.emit("snapshot", { status: status(), metrics: {}, history: [{ k: "voce", t: "10:00:01", x: "oi" }, { k: "sexta", t: "10:00:02", x: "Olá, chefe." }, { k: "acao", t: "10:00:03", x: "ação concluída" }] });
eq(els.chatLog.children.length, 2, "chat mostra só voce/sexta (ação fica na ATIVIDADE)"); eq(els.feed.children.length, 3, "atividade mostra tudo");
eq(els.chatInput.disabled, false, "chat habilitado com a assistente ativa");
const typeAndSend = (txt) => { els.chatInput.value = txt; els.chatInput.listeners.keydown({ key: "Enter", shiftKey: false, preventDefault() {} }); };
let n2 = posts.length; typeAndSend("   "); eq(posts.length, n2, "mensagem vazia não é enviada");
typeAndSend("quantas horas tem um dia?");
let last = posts.at(-1); eq(last.u, "/api/chat", "chat usa /api/chat"); eq(JSON.parse(last.o.body).text, "quantas horas tem um dia?", "texto enviado");
eq(JSON.parse(last.o.body).speak, false, "sem voz por padrão"); eq(last.o.headers["X-Token"], "tok123", "chat com token"); eq(els.chatInput.value, "", "campo limpo após enviar");
eq(els.chatLog.children.at(-1).className, "msg wait", "indicador de espera"); 
es.emit("log", { k: "sexta", t: "10:05:00", x: "Um dia tem 24 horas." });
eq(els.chatLog.children.at(-1).children[1].textContent, "Um dia tem 24 horas.", "resposta aparece no chat"); eq(els.chatLog.children.some(c => c.className === "msg wait"), false, "espera some com a resposta");
els.chatVoice.listeners.click(); eq(els.chatVoice.textContent, "VOZ NO CHAT: LIGADA", "alterna voz"); typeAndSend("oi"); eq(JSON.parse(posts.at(-1).o.body).speak, true, "voz no chat ligada");
es.emit("log", { k: "voce", t: "10:06:00", x: "<b onmouseover=x>negrito</b>" }); eq(els.chatLog.children.at(-1).children[1].textContent, "<b onmouseover=x>negrito</b>", "chat não interpreta HTML");
for (let i = 0; i < 150; i++) es.emit("log", { k: "voce", t: "x", x: "m" + i }); eq(els.chatLog.children.length <= 120, true, "chat limitado");
es.emit("flags", { status: status({ mode: "rest" }) }); eq(els.chatInput.disabled, true, "em repouso o chat desabilita"); eq(els.chatInput.placeholder.includes("Em repouso"), true, "explica por quê");
n2 = posts.length; typeAndSend("oi"); eq(posts.length, n2, "desabilitado não envia");
es.emit("flags", { status: status({ mode: "paused", mic_enabled: false, mic_active: false }) }); eq(els.chatInput.disabled, false, "chat funciona com o microfone desligado");
els.tAct.listeners.click(); eq(els.feed.style.display, "block", "aba atividade"); eq(els.chatView.style.display, "none", "esconde chat"); els.tChat.listeners.click(); eq(els.chatView.style.display, "flex", "aba chat");
run(20);
// ----- energia -----
es.emit("snapshot", { status: status(), metrics: {}, history: [] });
eq(els.rPow.textContent, "DESEMPENHO · AUTO · TOMADA", "energia na tomada"); eq(els.bPow.textContent, "ENERGIA: AUTO", "botão de energia");
els.bPow.listeners.click(); eq(JSON.parse(posts.at(-1).o.body).cmd, "power_eco", "auto -> economia");
es.emit("flags", { status: status({ power: { mode: "economia", pref: "economia", plugged: false, percent: 60 } }) });
eq(els.rPow.textContent, "ECONOMIA · MANUAL · BATERIA", "energia manual"); els.bPow.listeners.click(); eq(JSON.parse(posts.at(-1).o.body).cmd, "power_perf", "economia -> desempenho");
es.emit("flags", { status: status({ power: { mode: "desempenho", pref: "desempenho", plugged: true, percent: 90 } }) });
els.bPow.listeners.click(); eq(JSON.parse(posts.at(-1).o.body).cmd, "power_auto", "desempenho -> auto");

// ----- a animação não gasta bateria à toa: quadros por segundo conforme o estado, e zero quando a janela está escondida -----
const countDraws = (frames) => { const d0 = drawn; run(frames); return drawn - d0; };
es.emit("state", { state: "AGUARDANDO ATIVAÇÃO", status: status() }); run(10);
let d = countDraws(100); eq(d >= 24 && d <= 34, true, "espera: ~18 fps (desenhou " + d + ")");
es.emit("state", { state: "ESCUTANDO", status: status() }); run(10);
d = countDraws(100); eq(d >= 42 && d <= 54, true, "ativa: ~30 fps (desenhou " + d + ")");
es.emit("state", { state: "ESCUTANDO", status: status({ power: { mode: "economia", pref: "auto", plugged: false, percent: 50 } }) }); run(10);
d = countDraws(100); eq(d >= 14 && d <= 20, true, "economia: ~11 fps (desenhou " + d + ")");
document.hidden = true; d = countDraws(100); eq(d, 0, "janela escondida: não desenha"); document.hidden = false;
es.emit("state", { state: "FALANDO", status: status({ power: { mode: "economia", pref: "auto", plugged: false, percent: 50 } }) });
for (let i = 0; i < 4; i++) { es.emit("level", { v: 800 }); run(8); }                  // modo economia também roda sem erro
// ----- o desenho do modo economia é realmente mais leve (menos traços por quadro e sem partículas) -----
function perDraw(st, state) {
  es.emit("state", { state, status: st }); run(6);
  const b0 = ops.beginPath, f0 = ops.fillRect, d0 = drawn; run(80); const nd = drawn - d0;
  return { bp: (ops.beginPath - b0) / nd, fr: (ops.fillRect - f0) / nd };
}
const perf = perDraw(status(), "AGUARDANDO ATIVAÇÃO");
const eco = perDraw(status({ power: { mode: "economia", pref: "auto", plugged: false, percent: 50 } }), "AGUARDANDO ATIVAÇÃO");
eq(eco.bp < perf.bp * 0.7, true, "economia: menos traços por quadro (" + eco.bp.toFixed(0) + " vs " + perf.bp.toFixed(0) + ")");
eq(eco.fr, 0, "economia: sem partículas"); eq(perf.fr > 10, true, "desempenho: com partículas");
// ----- nada do desenho nem do texto sai da tela (janela larga OU estreita) -----
function measure(st, state) {
  geo.minX = geo.minY = 1e9; geo.maxX = geo.maxY = -1e9; texts.length = 0;
  es.emit("state", { state, status: st }); run(10);
  const w = (t) => t.length * 6.8;                                         // largura aproximada da fonte de 11 px
  for (const tx of texts) {
    const l = tx.align === "right" ? tx.x - w(tx.t) : tx.align === "center" ? tx.x - w(tx.t) / 2 : tx.x;
    const r = tx.align === "right" ? tx.x : tx.align === "center" ? tx.x + w(tx.t) / 2 : tx.x + w(tx.t);
    eq(l >= 0 && r <= CW && tx.y >= 0 && tx.y <= CH, true, `texto dentro da tela (${CW}x${CH}): "${tx.t}" ocupa ${l.toFixed(0)}..${r.toFixed(0)}`);
  }
  eq(geo.minX >= -2 && geo.maxX <= CW + 2 && geo.minY >= -2 && geo.maxY <= CH + 2, true,
     `desenho dentro da tela (${CW}x${CH}): x ${geo.minX.toFixed(0)}..${geo.maxX.toFixed(0)}, y ${geo.minY.toFixed(0)}..${geo.maxY.toFixed(0)}`);
  return texts.map(t => t.t);
}
const eco2 = { power: { mode: "economia", pref: "auto", plugged: false, percent: 50 } };
for (const st of ["AGUARDANDO ATIVAÇÃO", "ESCUTANDO", "FALANDO", "PROCESSANDO"]) {
  const normal = measure(status(), st), eco3 = measure(status(eco2), st);
  eq(normal.some(t => t.includes("ECONOMIA")), false, "sem marcador de economia na tomada");
  eq(eco3.some(t => t.includes("ECONOMIA")), true, "marcador de economia no canvas");
  eq(normal.some(t => t.startsWith("F.R.I.D.A.Y")), true, "rótulo do canto esquerdo");
}
console.log("OK");
