"""Cliente Gemini propio del módulo de vídeo (independiente de read_flanc/gemini.py).

- Clave: DAMAGE_GEMINI_API_KEY (proyecto aparte, así el vídeo no gasta la cuota de las ruedas);
  si no está, GEMINI_API_KEY.
- Un cliente nuevo por llamada: seguro con hilos (lo mismo que hace el parche del servidor).
- Salida estructurada (pydantic), caché por hash de imágenes + prompt + modelo en
  data/cache/gemini_damage/, y respaldo entre modelos: un 429 aparta ese modelo el tiempo que
  pide la API y se pasa al siguiente; 500/503/504 se reintentan.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import warnings
from typing import TypeVar

from pydantic import BaseModel

from . import config as C

log = logging.getLogger("rodi.damage")
T = TypeVar("T", bound=BaseModel)
CACHE_DIR = C.ROOT / "data" / "cache" / "gemini_damage"
_TRANSIENT = (500, 503, 504)
_mode: dict[str, str] = {}          # modelo -> cómo acepta el razonamiento: level | budget | none
_blocked: dict[str, float] = {}     # modelo -> hasta cuándo no tiene cuota
_lock = threading.Lock()


class NoQuota(RuntimeError):
    code = 429


def available() -> bool:
    return bool(C.GEMINI_KEY)


def _client(timeout_s: float):
    from google import genai
    from google.genai import types
    return genai.Client(api_key=C.GEMINI_KEY, http_options=types.HttpOptions(
        timeout=int(timeout_s * 1000),
        retry_options=types.HttpRetryOptions(attempts=2, initial_delay=1.0, max_delay=4.0,
                                             http_status_codes=list(_TRANSIENT))))


def _thinking(mode: str):
    from google.genai import types
    if mode == "level":
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return types.ThinkingConfig(thinking_level="low")
    if mode == "budget":
        return types.ThinkingConfig(thinking_budget=1024)
    return None


def _retry_delay(e: Exception) -> float:
    m = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"](\d+(?:\.\d+)?)s", str(getattr(e, "details", "")) + str(e))
    return float(m.group(1)) if m else 60.0


def _call(model: str, parts: list, schema: type[T], timeout_s: float):
    from google.genai import errors, types
    if (until := _blocked.get(model, 0)) > time.time():
        raise NoQuota(f"{model} sin cuota {until - time.time():.0f} s más")
    last = None
    for mode in ([_mode[model]] if model in _mode else ["level", "budget", "none"]):
        cfg = types.GenerateContentConfig(
            response_mime_type="application/json", response_schema=schema, temperature=0.0,
            max_output_tokens=2048, thinking_config=_thinking(mode),
            media_resolution="MEDIA_RESOLUTION_HIGH")
        try:
            resp = _client(timeout_s).models.generate_content(model=model, contents=parts, config=cfg)
        except errors.APIError as e:
            if e.code == 429:
                with _lock:
                    _blocked[model] = time.time() + _retry_delay(e)
                raise
            if e.code == 400 and model not in _mode:  # este modelo no acepta ese razonamiento
                last = e
                continue
            raise
        with _lock:
            _mode[model] = mode
        return resp
    raise last or RuntimeError(f"{model}: sin configuración válida")


def generate(images_jpeg: list[bytes], prompt: str, schema: type[T], models: list[str] | None = None,
             timeout_s: float = 40.0) -> tuple[T, str]:
    """Devuelve (respuesta validada, modelo que respondió). Lanza la última excepción si fallan todos."""
    import httpx
    from google.genai import errors, types
    models = models or [C.JUDGE_MODEL, C.JUDGE_MODEL_FALLBACK]
    h = hashlib.sha256()
    for b in images_jpeg:
        h.update(b)
    h.update(prompt.encode())
    h.update(json.dumps(schema.model_json_schema(), sort_keys=True).encode())
    key = h.hexdigest()[:32]
    for m in models:  # ¿ya respondió algún modelo a esto?
        p = CACHE_DIR / f"{key}_{m}.json"
        if p.is_file():
            return schema.model_validate_json(p.read_text(encoding="utf-8")), m
    parts = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in images_jpeg] + [prompt]
    last: Exception | None = None
    for m in models:
        try:
            resp = _call(m, parts, schema, timeout_s)
        except (errors.APIError, NoQuota, httpx.TimeoutException) as e:
            code = getattr(e, "code", None)
            if not isinstance(e, httpx.TimeoutException) and code not in (429, *_TRANSIENT):
                raise
            last = e
            continue
        out = resp.parsed if isinstance(resp.parsed, schema) else schema.model_validate_json(resp.text)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / f"{key}_{m}.json").write_text(out.model_dump_json(indent=1), encoding="utf-8")
        return out, m
    raise last or RuntimeError("sin modelos")
