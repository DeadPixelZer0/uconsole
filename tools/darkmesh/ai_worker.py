"""SHADOW AI — Offline Ollama LLM Mesh Responder & Local Neural Console for DARKMESH."""

from __future__ import annotations

import json
import queue
import shutil
import subprocess
import time
import urllib.request
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal


DEFAULT_SYSTEM_PROMPT = (
    "You are SHADOW AI, a concise off-grid tactical radio assistant running locally on a ClockworkPi uConsole "
    "over Meshtastic LoRa. Reply in plain text ONLY (no markdown, no asterisks, no emojis). "
    "CRITICAL: Keep every reply under 175 characters (1 to 2 crisp sentences max) so it fits in a single LoRa packet."
)


def list_ollama_models(base_url: str = "http://127.0.0.1:11434") -> tuple[bool, list[str]]:
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags", headers={"User-Agent": "DARKMESH/3.1"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        names = [str(m.get("name") or m.get("model")) for m in (data.get("models") or []) if m.get("name") or m.get("model")]
        return True, names
    except Exception:
        return False, []


def ensure_ollama_running(base_url: str = "http://127.0.0.1:11434") -> bool:
    ok, _ = list_ollama_models(base_url)
    if ok:
        return True
    ollama_bin = shutil.which("ollama") or "/home/kali/.local/bin/ollama"
    try:
        subprocess.Popen(
            [ollama_bin, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(15):
            time.sleep(0.3)
            ok, _ = list_ollama_models(base_url)
            if ok:
                return True
    except Exception:
        pass
    return False


def _clean_lora_reply(text: str, max_chars: int = 195) -> str:
    clean = " ".join(text.replace("*", "").replace("`", "").replace("#", "").split()).strip()
    if len(clean) <= max_chars:
        return clean
    cut = clean[: max_chars - 1].rsplit(" ", 1)[0]
    return (cut if len(cut) > 40 else clean[: max_chars - 1]) + "…"


class ShadowAiWorker(QThread):
    status_changed = pyqtSignal(bool, list)  # (online, model_names)
    thinking_changed = pyqtSignal(bool, str)  # (is_thinking, label)
    reply_ready = pyqtSignal(dict)  # {source, prompt, reply, elapsed, destination, channel, sender_name, broadcast_mesh}
    log_event = pyqtSignal(str, str)  # (level, text)

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen2.5:0.5b",
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    ) -> None:
        super().__init__()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self._running = True
        self._q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=12)
        self._last_sender_ts: dict[str, float] = {}
        self.cooldown_secs = 15.0

    def configure(self, base_url: str, model: str, system_prompt: str, cooldown_secs: float = 15.0) -> None:
        self.base_url = (base_url or "http://127.0.0.1:11434").rstrip("/")
        if model:
            self.model = model
        if system_prompt.strip():
            self.system_prompt = system_prompt.strip()
        self.cooldown_secs = max(3.0, float(cooldown_secs))

    def request_probe(self) -> None:
        try:
            self._q.put_nowait({"action": "probe"})
        except queue.Full:
            pass

    def submit_prompt(
        self,
        prompt: str,
        source: str = "local",
        sender_id: str = "LOCAL",
        sender_name: str = "LOCAL",
        destination: str = "^all",
        channel: int = 0,
        broadcast_mesh: bool = False,
        context_note: str = "",
    ) -> bool:
        now = time.time()
        if source == "mesh":
            last = self._last_sender_ts.get(sender_id, 0.0)
            if now - last < self.cooldown_secs:
                self.log_event.emit("warn", f"Cooldown active for {sender_name} ({int(self.cooldown_secs - (now - last))}s left)")
                return False
            self._last_sender_ts[sender_id] = now
        try:
            self._q.put_nowait(
                {
                    "action": "generate",
                    "prompt": prompt.strip(),
                    "source": source,
                    "sender_id": sender_id,
                    "sender_name": sender_name,
                    "destination": destination,
                    "channel": channel,
                    "broadcast_mesh": broadcast_mesh,
                    "context_note": context_note,
                }
            )
            return True
        except queue.Full:
            self.log_event.emit("warn", "SHADOW AI queue full — dropping request")
            return False

    def stop(self) -> None:
        self._running = False
        try:
            self._q.put_nowait({"action": "_stop"})
        except Exception:
            pass

    def run(self) -> None:
        self._probe_once()
        while self._running:
            try:
                job = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            act = job.get("action")
            if act == "_stop":
                break
            if act == "probe":
                self._probe_once()
            elif act == "generate":
                self._run_generate(job)

    def _probe_once(self) -> None:
        ok, models = list_ollama_models(self.base_url)
        if not ok and ("127.0.0.1" in self.base_url or "localhost" in self.base_url):
            ensure_ollama_running(self.base_url)
            ok, models = list_ollama_models(self.base_url)
        if ok and models and self.model not in models:
            self.model = models[0]
        self.status_changed.emit(ok, models)

    def _run_generate(self, job: dict[str, Any]) -> None:
        prompt = job["prompt"]
        sender = job["sender_name"]
        self.thinking_changed.emit(True, f"THINKING ({self.model}) ◂ {sender}")
        t0 = time.time()
        try:
            sys_p = self.system_prompt
            if job.get("context_note"):
                sys_p = f"{sys_p}\nLive node context: {job['context_note']}"

            payload = json.dumps(
                {
                    "model": self.model,
                    "system": sys_p,
                    "prompt": prompt,
                    "stream": False,
                    "keep_alive": "10m",
                    "options": {
                        "num_ctx": 1024,
                        "num_predict": 64,
                        "temperature": 0.4,
                    },
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{self.base_url}/api/generate",
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "DARKMESH/3.1"},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            raw_reply = str(data.get("response") or "").strip()
            reply = _clean_lora_reply(raw_reply, max_chars=195) if raw_reply else "No response generated."
            elapsed = time.time() - t0
            self.reply_ready.emit(
                {
                    "source": job["source"],
                    "prompt": prompt,
                    "reply": reply,
                    "elapsed": elapsed,
                    "sender_id": job["sender_id"],
                    "sender_name": sender,
                    "destination": job["destination"],
                    "channel": job["channel"],
                    "broadcast_mesh": job["broadcast_mesh"],
                }
            )
        except Exception as exc:
            self.log_event.emit("err", f"SHADOW AI error: {exc}")
            self._probe_once()
        finally:
            self.thinking_changed.emit(False, "STANDBY")
