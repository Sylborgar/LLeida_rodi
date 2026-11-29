"""Carga perezosa (una sola vez por proceso) de los tres modelos YOLO."""
from __future__ import annotations

import logging
import threading
from pathlib import Path

from . import config as C

log = logging.getLogger("rodi.damage")
_lock = threading.Lock()
_cache: dict[str, object] = {}


def _load(key: str, path: Path):
    with _lock:
        if key not in _cache:
            if not path.is_file():
                _cache[key] = None
            else:
                from ultralytics import YOLO

                _cache[key] = YOLO(str(path), task="segment")
                log.info("modelo %s cargado: %s", key, path.name)
        return _cache[key]


def damage_model():
    """Modelo de daños (obligatorio)."""
    m = _load("damage", C.DAMAGE_WEIGHTS)
    if m is None:
        raise FileNotFoundError(f"Falta {C.DAMAGE_WEIGHTS}: ejecuta python scripts/download_damage_weights.py")
    return m


def parts_model():
    """Modelo de piezas o None (se usará el fallback heurístico)."""
    m = _load("parts", C.PARTS_WEIGHTS)
    if m is None:
        log.warning("Sin modelo de piezas (%s): se usa la heurística por azimut/altura", C.PARTS_WEIGHTS)
    return m


def car_model():
    """Modelo COCO para la máscara del coche o None."""
    for name in C.CAR_MODEL_CANDIDATES:
        p = C.MODELS_DIR / name
        if p.is_file():
            return _load("car", p)
    log.warning("Sin modelo COCO en %s: no se filtran daños fuera del coche", C.MODELS_DIR)
    return None


def names() -> dict:
    """Nombres de los modelos para damages.json."""
    car = next((n for n in C.CAR_MODEL_CANDIDATES if (C.MODELS_DIR / n).is_file()), "none")
    return {"damage": C.DAMAGE_WEIGHTS.name,
            "parts": C.PARTS_WEIGHTS.name if C.PARTS_WEIGHTS.is_file() else "heuristic",
            "car": car}
