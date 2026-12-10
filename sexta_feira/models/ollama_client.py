"""Cliente mínimo do Ollama (stdlib). Streaming NDJSON."""
from __future__ import annotations
import json, urllib.request, urllib.error
from typing import Iterator


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, host: str, timeout: int = 120, keep_alive: str = "5m"):
        self.host, self.timeout, self.keep_alive = host.rstrip("/"), timeout, keep_alive

    def _req(self, path: str, payload: dict | None = None, timeout: int | None = None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.host + path, data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            return urllib.request.urlopen(req, timeout=timeout or self.timeout)
        except (urllib.error.URLError, OSError) as e:
            raise OllamaError(f"Ollama indisponível em {self.host}: {e}") from e

    def is_available(self) -> bool:
        try:
            with self._req("/api/tags", timeout=3):
                return True
        except OllamaError:
            return False

    def list_models(self) -> list[str]:
        with self._req("/api/tags") as r:
            return [m["name"] for m in json.loads(r.read()).get("models", [])]

    def _chat_request(self, payload: dict, timeout: int | None = None):
        """POST /api/chat com think=false (modelos que 'pensam' antes de responder gastariam o limite de tokens e
        devolveriam resposta vazia). Se o modelo recusar o parâmetro, tenta de novo sem ele."""
        payload = {**payload, "think": False}
        try:
            return self._req("/api/chat", payload, timeout=timeout)
        except OllamaError as e:
            if "400" in str(e):
                payload.pop("think")
                return self._req("/api/chat", payload, timeout=timeout)
            raise

    def chat_stream(self, model: str, messages: list[dict], temperature: float = 0.6) -> Iterator[str]:
        payload = {"model": model, "messages": messages, "stream": True,
                   "keep_alive": self.keep_alive, "options": {"temperature": temperature, "num_ctx": 4096, "num_predict": 300}}
        with self._chat_request(payload) as r:
            for line in r:
                if not line.strip():
                    continue
                obj = json.loads(line)
                if "error" in obj:
                    raise OllamaError(obj["error"])
                chunk = obj.get("message", {}).get("content", "")
                if chunk:
                    yield chunk
                if obj.get("done"):
                    break

    def running(self) -> list[dict]:
        """Modelos carregados agora (nome, tamanho total e quanto está na GPU)."""
        with self._req("/api/ps", timeout=5) as r:
            return json.loads(r.read()).get("models", [])

    def chat_once(self, model: str, messages: list[dict], options: dict | None = None, keep_alive: str | None = None) -> dict:
        """Uma resposta completa, com as métricas do Ollama (tempos em ns, tokens)."""
        payload = {"model": model, "messages": messages, "stream": False, "keep_alive": keep_alive or self.keep_alive,
                   "options": {"num_ctx": 4096, **(options or {})}}
        with self._chat_request(payload, timeout=600) as r:
            return json.loads(r.read())

    def load(self, model: str) -> None:
        """Pré-carrega o modelo na GPU (prompt vazio) e o mantém pelo keep_alive."""
        with self._req("/api/generate", {"model": model, "keep_alive": self.keep_alive}, timeout=180):
            pass

    def unload(self, model: str) -> None:
        """Libera a VRAM imediatamente (keep_alive=0)."""
        with self._req("/api/generate", {"model": model, "keep_alive": 0}):
            pass
