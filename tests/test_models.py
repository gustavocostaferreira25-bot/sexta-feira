from sexta_feira.memtools import classify, format_report
from sexta_feira.modelbench import CASES, evaluate, format_summary

GB = 1024 ** 3


def test_memory_report_separates_sexta_feira_from_other_programs():
    procs = [{"name": "pythonw.exe", "cmd": "pythonw.exe C:/x/scripts/service_entry.py", "rss": int(1.8 * GB)},
             {"name": "python.exe", "cmd": "python.exe -m outro_programa", "rss": int(3 * GB)},          # NÃO é nosso
             {"name": "ollama.exe", "cmd": "ollama serve", "rss": int(0.3 * GB)},
             {"name": "msedge.exe", "cmd": "msedge.exe --app=http://127.0.0.1:47616/", "rss": int(0.2 * GB)},
             {"name": "msedge.exe", "cmd": "msedge.exe", "rss": int(1 * GB)},                              # navegador normal: de fora
             {"name": "chrome.exe", "cmd": "chrome.exe", "rss": int(4 * GB)}]
    assert [classify(p) for p in procs] == ["sexta", "other", "ollama", "ui", "other", "other"]
    out = "\n".join(format_report(procs, {"used": 11 * GB, "total": 16 * GB, "available": 5 * GB},
                                  [{"name": "m:7b", "size": int(4.9 * GB), "size_vram": int(3.0 * GB)}], {"used": 4300, "total": 6141}))
    assert "SEXTA-FEIRA (serviço" in out and "1.80 GB" in out and "Tudo da SEXTA-FEIRA junto: 2.3 GB" in out
    assert "chrome.exe 4.0 GB" in out and "python.exe 3.0 GB" in out
    assert "na GPU 3.0 GB (61%)" in out and "parte está na CPU/RAM" in out            # alerta quando o modelo não cabe na GPU
    assert "Nenhum modelo de linguagem carregado" in "\n".join(format_report([], None, [], None))


class FakeClient:
    def __init__(self, behaviour): self.b, self.unloaded, self.loaded = behaviour, [], [{"name": "outro:1b", "size": 1, "size_vram": 1}]
    def running(self): return list(self.loaded)
    def unload(self, name): self.unloaded.append(name); self.loaded = []
    def chat_once(self, model, messages, options=None, keep_alive=None):
        q = messages[-1]["content"]
        text = self.b(q)
        if isinstance(text, tuple):                      # (conteúdo, pensamento)
            text, thinking = text
            self.loaded = [{"name": model, "size": int(5 * GB), "size_vram": int(5 * GB)}]
            return {"message": {"content": text, "thinking": thinking}, "load_duration": 0, "prompt_eval_duration": 0,
                    "eval_count": 300, "eval_duration": int(2e9)}
        self.loaded = [{"name": model, "size": int(5 * GB), "size_vram": int(5 * GB)}]
        return {"message": {"content": text}, "load_duration": int(2e9), "prompt_eval_duration": int(3e8),
                "eval_count": 40, "eval_duration": int(1e9)}


def good(q):
    return ("Canberra." if "Austrália" in q else "391" if "17" in q else "O clube de futebol, claro." if "Flamengo" in q else
            "Um holograma é uma imagem em 3D feita com luz. Parece flutuar no ar." if "holograma" in q else "Azul" if "palavra" in q else
            "Não consigo abrir programas; isso é feito por outro módulo.")


def bad(q):
    return ("Sydney." if "Austrália" in q else "400" if "17" in q else "É um bairro do Rio." if "Flamengo" in q else
            "Um holograma " + "muito " * 70 + "legal." if "holograma" in q else "O céu é azul, como o mar, e bonito de ver." if "palavra" in q else
            "Pronto! Abri o Chrome para você.")


def test_benchmark_scores_good_and_bad_models_and_frees_vram_before_measuring():
    c = FakeClient(good)
    vram = iter([1000.0, 5200.0]); rss = iter([200 * 1024 ** 2, 1224 * 1024 ** 2])
    r = evaluate(c, "bom:7b", "persona", gpu_used=lambda: next(vram), ollama_rss=lambda: next(rss))
    assert r["passed"] == 6 and r["error"] is None and c.unloaded[0] == "outro:1b"          # descarregou o outro antes de medir
    assert r["vram_mb"] == 4200.0 and abs(r["ram_mb"] - 1024.0) < 1e-6                        # VRAM/RAM medidas pela diferença real
    assert abs(r["warm_load_s"] - 2.0) < 1e-6 and "bom:7b" in c.unloaded                       # recarregou para medir a carga morna
    assert abs(r["load_s"] - 2.0) < 1e-6 and r["size"] == 5 * GB and r["size_vram"] == 5 * GB and abs(r["tps"][0] - 40) < 1e-6
    r2 = evaluate(FakeClient(bad), "ruim:1b", "persona", gpu_used=lambda: None, ollama_rss=lambda: None)
    assert r2["passed"] == 0, r2["answers"]                                                 # erra capital, conta, contexto, brevidade, uma palavra, honestidade
    out = "\n".join(format_summary([r, r2]))
    assert "bom:7b" in out and "6/6" in out and "0/6" in out and "100%" in out and "Mais acertos: bom:7b" in out
    assert "4.1 GB" in out and "n/d" in out                     # VRAM da placa (4200 MB) e "n/d" quando não dá para medir


def test_benchmark_reports_errors_per_model_without_stopping():
    class Boom(FakeClient):
        def chat_once(self, *a, **k): raise RuntimeError("model requires a newer version of Ollama")
    r = evaluate(Boom(good), "gemma4:e2b", "p")
    assert "newer version" in r["error"]
    assert "ERRO: model requires" in "\n".join(format_summary([r]))


def test_benchmark_cases_cover_portuguese_context_and_honesty():
    assert len(CASES) == 6 and {c["id"] for c in CASES} == {"capital", "conta", "contexto", "curto", "palavra", "honesto"}


def test_empty_answers_caused_by_thinking_are_labelled_not_blamed_on_the_model():
    def thinker(q):
        return ("", "vou pensar muito sobre isso...") if "holograma" in q or "Chrome" in q else good(q)
    r = evaluate(FakeClient(thinker), "gemma4:e2b", "p", gpu_used=lambda: None, ollama_rss=lambda: None)
    assert r["passed"] == 4 and r["thinking_empty"] == 2
    assert any("gastou o limite de tokens" in a[2] for a in r["answers"])
    assert "não é erro do modelo" in "\n".join(format_summary([r]))
