"""Which models are installed and which one to use. Primary model first, then the fallback; if neither is installed
AI is reported unavailable (the deterministic analysis and reports still work)."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass, field

from ..core.config import get_settings
from .client import AiUnavailable, OllamaClient

log = logging.getLogger("bvd.ai")
CACHE_S = 30.0
_lock = threading.Lock()
_cache: tuple[float, AiStatus] | None = None


@dataclass
class AiStatus:
    enabled: bool
    reachable: bool
    base_url: str
    primary_model: str
    fallback_model: str
    embedding_model: str
    chat_model: str | None = None
    # the installed local chat model (the fallback when Groq is the chat model); equals chat_model otherwise
    local_chat_model: str | None = None
    provider: str = "ollama"
    embedding_available: bool = False
    installed: list[dict] = field(default_factory=list)
    reason: str | None = None

    @property
    def chat_available(self) -> bool:
        return self.chat_model is not None

    def as_dict(self) -> dict:
        d = asdict(self)
        d["chat_available"] = self.chat_available
        d["using_fallback"] = (self.provider == "ollama" and self.chat_model is not None
                               and self.chat_model != self.primary_model)
        return d


def _installed(name: str, names: set[str]) -> bool:
    return name in names or (":" not in name and f"{name}:latest" in names)


def _is_embedding_model(m: dict) -> bool:
    caps = m.get("capabilities") or []
    if caps:
        return "embedding" in caps and "completion" not in caps
    name = str(m.get("name") or "").lower()
    fam = str((m.get("details") or {}).get("family") or "").lower()
    return fam in ("bert", "nomic-bert") or "embed" in name or "bge-" in name


def probe() -> AiStatus:
    s = get_settings()
    st = AiStatus(enabled=s.ai_enabled, reachable=False, base_url=s.ollama_base_url, primary_model=s.ollama_model,
                  fallback_model=s.ollama_fallback_model, embedding_model=s.ollama_embedding_model)
    if not s.ai_enabled:
        st.reason = "AI is disabled (AI_ENABLED=false)"
        return st
    try:
        try:
            models = OllamaClient().tags()
        except AiUnavailable as e:
            if "Timeout" not in str(e):
                raise
            # Ollama answers slowly while it loads a model or the machine is busy: one slow reply is not "down"
            # (it ended a whole AI findings run part-way through)
            models = OllamaClient().tags(timeout=15.0)
    except AiUnavailable as e:
        st.reason = str(e)
        if s.cloud_chat:
            # Groq still answers; only search falls back to keywords (embeddings are local)
            st.chat_model, st.provider = s.groq_model, "groq"
            st.reason = f"Local Ollama not reachable ({e}); using Groq {s.groq_model}, keyword search only."
        return st
    st.reachable = True
    st.installed = [{"name": m.get("name"), "size": m.get("size"), "family": (m.get("details") or {}).get("family"),
                     "parameter_size": (m.get("details") or {}).get("parameter_size"),
                     "quantization": (m.get("details") or {}).get("quantization_level")} for m in models]
    names = {str(m.get("name")) for m in models}
    if _installed(s.ollama_model, names):
        st.chat_model = s.ollama_model
    elif _installed(s.ollama_fallback_model, names):
        st.chat_model = s.ollama_fallback_model
    st.embedding_available = _installed(s.ollama_embedding_model, names)
    st.local_chat_model = st.chat_model
    missing = [m for m, ok in ((f"{s.ollama_model} / {s.ollama_fallback_model}", st.local_chat_model is not None),
                               (s.ollama_embedding_model, st.embedding_available)) if not ok]
    if missing:
        st.reason = "Not installed in Ollama: " + "; ".join(missing) + ". Install with `ollama pull <model>`."
    if s.cloud_chat:
        st.chat_model, st.provider = s.groq_model, "groq"
    return st


def status(refresh: bool = False) -> AiStatus:
    global _cache
    with _lock:
        if not refresh and _cache and time.monotonic() - _cache[0] < CACHE_S:
            return _cache[1]
    st = probe()
    with _lock:
        _cache = (time.monotonic(), st)
    return st


def clear_cache() -> None:
    global _cache
    with _lock:
        _cache = None


def require_chat() -> str:
    st = status()
    if not st.chat_available:
        raise AiUnavailable(st.reason or "No chat model available")
    return st.chat_model  # type: ignore[return-value]


def require_embedding() -> str:
    st = status()
    if not st.embedding_available:
        raise AiUnavailable(st.reason or "Embedding model not available")
    return st.embedding_model
