"""Cliente Gemini (Flash / Flash-Lite) con salida estructurada, configurado para ir rápido.

Qué hace que las llamadas sean rápidas (parámetros en config.LLAMADA_CHECK / LLAMADA_EXTRACT):
  - Razonamiento desactivado: thinking_level="minimal" (Gemini 3.x) o thinking_budget=0 (2.5).
    Se detecta solo cuál acepta cada modelo y se recuerda.
  - Resolución de imagen por tarea: "medium" para el check y "high" para leer caracteres.
  - Timeout por intento y reintentos solo para 500/503/504.
  - Un 429 (cuota agotada) no se reintenta: el modelo se aparta el tiempo que pide la API y
    generar_con_respaldo pasa al siguiente sin esperar.

La caché (hash de imagen + modelo + prompt) evita gastar cuota al re-ejecutar el notebook.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import warnings
from functools import lru_cache
from typing import TypeVar

from pydantic import BaseModel

from .config import (CACHE_DIR, GEMINI_API_KEY, GEMINI_MODEL_CHECK, GEMINI_REINTENTOS, LLAMADA_CHECK,
                     LlamadaGemini)

T = TypeVar("T", bound=BaseModel)
CODIGOS_TRANSITORIOS = (500, 503, 504)


class GeminiNoDisponible(RuntimeError):
    pass


def disponible() -> bool:
    return bool(GEMINI_API_KEY)


def _cliente(timeout_s: float):
    # Cliente NUEVO por llamada: el SDK reconstruye (y cierra) el cliente HTTP
    # interno cuando la petición lleva http_options; compartido entre llamadas
    # paralelas, una cerraba el cliente de la otra ("client has been closed").
    if not GEMINI_API_KEY:
        raise GeminiNoDisponible("Falta GEMINI_API_KEY (ponla en .env en la raíz del repo)")
    from google import genai
    from google.genai import types
    return genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(
            api_version="v1beta",  # el modo JSON (response_schema) solo existe en v1beta
            timeout=int(timeout_s * 1000),  # timeout por intento; cada llamada usa el suyo
            retry_options=types.HttpRetryOptions(attempts=GEMINI_REINTENTOS, initial_delay=1.0, max_delay=4.0,
                                                 http_status_codes=list(CODIGOS_TRANSITORIOS)),
        ),
    )


# --- Razonamiento: cada generación de modelos lo desactiva de una forma ------------------
_modo_razonamiento: dict[str, str] = {}  # modelo -> "level" | "budget" | "nada" (lo que ha aceptado)
_bloqueado_hasta: dict[str, float] = {}  # modelo -> time.time() hasta el que no tiene cuota
_lock = threading.Lock()


def _thinking_config(razonamiento: str, modo: str):
    from google.genai import types
    if razonamiento == "default" or modo == "nada":
        return None
    if modo == "level":
        with warnings.catch_warnings():  # el enum del SDK no incluye "minimal", pero la API sí lo acepta
            warnings.simplefilter("ignore")
            return types.ThinkingConfig(thinking_level=razonamiento)
    # Gemini 2.5: no tiene niveles; "minimal" = presupuesto 0, "low" = poco, "high" = dinámico
    return types.ThinkingConfig(thinking_budget={"minimal": 0, "low": 1024}.get(razonamiento, -1))


def _modos(modelo: str) -> list[str]:
    conocido = _modo_razonamiento.get(modelo)
    return [conocido] if conocido else ["level", "budget", "nada"]


def _segundos_reintento(e: Exception) -> float:
    """Lee el RetryInfo.retryDelay del error 429 (p.ej. '54526s' si es la cuota diaria)."""
    m = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"](\d+(?:\.\d+)?)s", str(getattr(e, "details", "")) + str(e))
    return float(m.group(1)) if m else 60.0


class ModeloSinCuota(RuntimeError):
    def __init__(self, modelo: str, segundos: float):
        super().__init__(f"{modelo} sin cuota durante {segundos / 60:.0f} min más")
        self.modelo, self.segundos, self.code = modelo, segundos, 429


def _llamar(modelo: str, contenidos: list, esquema: type[BaseModel], ll: LlamadaGemini):
    from google.genai import errors, types
    if (hasta := _bloqueado_hasta.get(modelo, 0)) > time.time():
        raise ModeloSinCuota(modelo, hasta - time.time())
    ultimo: Exception | None = None
    for modo in _modos(modelo):
        cfg = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=esquema,
            temperature=ll.temperatura,
            max_output_tokens=ll.max_tokens,
            thinking_config=_thinking_config(ll.razonamiento, modo),
            media_resolution=f"MEDIA_RESOLUTION_{ll.resolucion.upper()}",
        )
        try:
            cliente = _cliente(ll.timeout_s)
            resp = cliente.models.generate_content(model=modelo, contents=contenidos, config=cfg)
        except errors.APIError as e:
            if e.code == 429:
                with _lock:
                    _bloqueado_hasta[modelo] = time.time() + _segundos_reintento(e)
                raise
            if e.code == 400 and modelo not in _modo_razonamiento:  # este modelo no acepta ese modo
                ultimo = e
                continue
            raise
        with _lock:
            _modo_razonamiento[modelo] = modo
        return resp
    raise ultimo or RuntimeError(f"{modelo}: ninguna configuración de razonamiento aceptada")


def generar(imagenes_jpeg: list[bytes], prompt: str, esquema: type[T], modelo: str = GEMINI_MODEL_CHECK,
            usar_cache: bool = True, etiquetas: list[str] | None = None, solo_cache: bool = False,
            llamada: LlamadaGemini = LLAMADA_CHECK) -> T | None:
    """Llama a Gemini con 1..n imágenes y devuelve una instancia validada de `esquema`.

    `etiquetas`: texto que se pone justo antes de cada imagen ("Foto 1 (rueda completa):"...),
    para que el prompt pueda referirse a cada foto.
    `llamada`: razonamiento, resolución y timeout (config.LLAMADA_CHECK o LLAMADA_EXTRACT).
    """
    etiquetas = etiquetas or [""] * len(imagenes_jpeg)
    h = hashlib.sha256()
    h.update("|".join(etiquetas).encode())
    for b in imagenes_jpeg:
        h.update(b)
    h.update(modelo.encode())
    h.update(prompt.encode())
    h.update(json.dumps(esquema.model_json_schema(), sort_keys=True).encode())
    ruta_cache = CACHE_DIR / f"{h.hexdigest()[:32]}.json"
    if usar_cache and ruta_cache.exists():
        return esquema.model_validate_json(ruta_cache.read_text(encoding="utf-8"))
    if solo_cache:
        return None

    from google.genai import types
    partes = []
    for et, b in zip(etiquetas, imagenes_jpeg):
        if et:
            partes.append(et)
        partes.append(types.Part.from_bytes(data=b, mime_type="image/jpeg"))
    resp = _llamar(modelo, [*partes, prompt], esquema, llamada)
    if resp.parsed is None:
        raise ValueError(f"Gemini no devolvió JSON válido: {resp.text!r}")
    out = resp.parsed if isinstance(resp.parsed, esquema) else esquema.model_validate(resp.parsed)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ruta_cache.write_text(out.model_dump_json(indent=2), encoding="utf-8")
    return out


def generar_con_respaldo(imagenes_jpeg: list[bytes], prompt: str, esquema: type[T], modelos: list[str],
                         **kw) -> tuple[T, str]:
    """Prueba los modelos en orden (p.ej. Flash y luego Flash-Lite) si el primero está saturado
    (500/503/504 tras los reintentos) o sin cuota (429, sin esperar). Devuelve (respuesta, modelo)."""
    import httpx
    from google.genai import errors
    # 1) ¿alguno de los modelos ya respondió a esto? (evita volver a llamar a un modelo saturado)
    if kw.get("usar_cache", True):
        for m in modelos:
            hit = generar(imagenes_jpeg, prompt, esquema, modelo=m, solo_cache=True, **kw)
            if hit is not None:
                return hit, m
    ultimo: Exception | None = None
    for m in modelos:
        try:
            return generar(imagenes_jpeg, prompt, esquema, modelo=m, **kw), m
        except (errors.APIError, ModeloSinCuota, httpx.TimeoutException) as e:
            if not isinstance(e, httpx.TimeoutException) and getattr(e, "code", None) not in (429, *CODIGOS_TRANSITORIOS):
                raise
            ultimo = e
    raise ultimo or RuntimeError("Sin modelos")
