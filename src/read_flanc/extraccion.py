"""Paso 3: extracción de marca, modelo, medida, índices y DOT con Gemini Flash.

Las fotos llegan ya validadas por la cámara (precheck: la máscara solo deja disparar cuando se
ve lo que toca). Por rueda se hace UNA llamada con todas sus fotos (`medida`, `dot` y, si
la hay, `rueda`, de donde a veces sale la marca), y se repite con otra variante de imagen:

    lectura 1: fotos originales
    lectura 2: fotos en clahe_limpio (bilateral + CLAHE)

Son dos lecturas independientes del mismo texto. Si coinciden, la confianza sube; si no, el
campo se marca para revisión (ver fusion.py). `EXTRACCION_LECTURAS=1` hace solo la primera.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import gemini
from .config import (EXTRACCION_LECTURAS, GEMINI_MODEL_EXTRACT, GEMINI_MODEL_FALLBACK, LLAMADA_EXTRACT,
                     PROCESADAS_DIR, Rol)
from .fusion import fusionar
from .imagen import a_jpeg, cargar, redimensionar, ruta_foto
from .preproceso import clahe_limpio
from .schemas import LecturaGemini, LecturaRueda

PROMPT_VERSION = "ext-v1"
VARIANTES = ("original", "clahe_limpio")
ORDEN = (Rol.MEDIDA, Rol.DOT, Rol.RUEDA)
ETIQUETAS = {
    Rol.MEDIDA: "Foto MEDIDA (primer plano del flanco con la medida):",
    Rol.DOT: "Foto DOT (primer plano del código DOT):",
    Rol.RUEDA: "Foto RUEDA (neumático entero; útil sobre todo para la marca y el modelo):",
}

PROMPT = f"""[{PROMPT_VERSION}] Eres un experto en neumáticos de un taller. Las fotos son del flanco de UN mismo
neumático. El texto es relieve negro sobre goma negra y puede estar girado o seguir la curva.

Extrae estos campos TRANSCRIBIENDO EXACTAMENTE lo que ves, carácter a carácter:
- marca: fabricante (NEXEN, GOODYEAR, MICHELIN...).
- modelo: nombre comercial (N'blue S, EfficientGrip Performance 2...).
- medida: solo "ancho/perfil construcción llanta", p.ej. 205/55R16 (sin índice ni velocidad).
- indice_carga: el número que va después de la medida (p.ej. 94).
- velocidad: la letra que va después del índice de carga (p.ej. V, W, H).
- dot: el código DOT completo, incluidos los 4 dígitos finales de semana y año (a menudo en un óvalo).

Reglas:
- NO corrijas ni completes: si un carácter es dudoso, escribe lo que ves y baja `confianza`.
- Si un campo no aparece en ninguna foto, `texto` = null y `confianza` = 0. NO lo deduzcas
  (p.ej. no pongas la marca a partir del modelo).
- `confianza` (0-1): 1 = todos los caracteres se leen sin ninguna duda; 0.5 = algún carácter dudoso.
- `foto`: en qué foto lo has leído (rueda, medida o dot).
- Ignora textos de advertencia (WARNING, TUBELESS, MAX LOAD, OUTSIDE...).
"""


def _jpeg(img: np.ndarray, variante: str) -> bytes:
    img = redimensionar(img, 2048)
    return a_jpeg(img if variante == "original" else clahe_limpio(img), lado_max=2048, calidad=92)


def leer(fotos: dict[Rol, np.ndarray], variante: str = "original", modelo: str = GEMINI_MODEL_EXTRACT,
         usar_cache: bool = True) -> tuple[LecturaGemini, str]:
    """Una lectura de Gemini con todas las fotos de la rueda -> (lectura, modelo que ha respondido)."""
    roles = [r for r in ORDEN if r in fotos]
    if not roles:
        raise ValueError("No hay fotos para leer")
    modelos = [modelo] + ([GEMINI_MODEL_FALLBACK] if GEMINI_MODEL_FALLBACK and GEMINI_MODEL_FALLBACK != modelo else [])
    return gemini.generar_con_respaldo([_jpeg(fotos[r], variante) for r in roles], PROMPT, LecturaGemini, modelos,
                                       usar_cache=usar_cache, etiquetas=[ETIQUETAS[r] for r in roles],
                                       llamada=LLAMADA_EXTRACT)


def leer_rueda(fotos: dict[Rol, np.ndarray], captura: str = "", posicion: str = "",
               n_lecturas: int = EXTRACCION_LECTURAS, modelo: str = GEMINI_MODEL_EXTRACT,
               rutas: dict[str, str] | None = None) -> LecturaRueda:
    """Fotos de una rueda -> ficha con valor, confianza y nivel por campo."""
    variantes = VARIANTES[:max(1, n_lecturas)]
    with ThreadPoolExecutor(max_workers=len(variantes)) as ex:  # las 2 lecturas a la vez, no una tras otra
        res = list(ex.map(lambda v: leer(fotos, v, modelo), variantes))
    usados = ", ".join(dict.fromkeys(m for _, m in res))  # p.ej. "gemini-flash-latest" o con respaldo
    return fusionar([l for l, _ in res], captura=captura, posicion=posicion, modelo=usados, fotos=rutas or {})


def leer_rueda_guardada(captura: str, posicion: str, guardar: bool = True, **kw) -> LecturaRueda:
    """Lee las fotos de data/wheels/info/<captura>/<posicion>/ y guarda lectura.json en processed/."""
    rutas = {r: ruta_foto(captura, posicion, r) for r in ORDEN}
    rutas = {r: p for r, p in rutas.items() if p is not None}
    if Rol.MEDIDA not in rutas and Rol.DOT not in rutas:
        raise FileNotFoundError(f"Faltan las fotos de medida y DOT de {captura}/{posicion}")
    res = leer_rueda({r: cargar(p) for r, p in rutas.items()}, captura, posicion,
                     rutas={r.value: str(p) for r, p in rutas.items()}, **kw)
    if guardar:
        guardar_lectura(res)
    return res


def ruta_lectura(captura: str, posicion: str) -> Path:
    return PROCESADAS_DIR / captura / posicion / "lectura.json"


def guardar_lectura(res: LecturaRueda) -> Path:
    p = ruta_lectura(res.captura, res.posicion)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(json.loads(res.model_dump_json()), indent=2, ensure_ascii=False), encoding="utf-8")
    return p
