"""Daño -> pieza del coche (con modelo de piezas o, si no hay, heurística por azimut/altura)."""
from __future__ import annotations

import numpy as np

from . import config as C


def _sector(az: float) -> str:
    az %= 360
    if az < 45 or az >= 315:
        return "front"
    if az < 135:
        return "right"
    if az < 225:
        return "back"
    return "left"


def heuristic_part(bbox: list[float], shape, azimuth: float) -> tuple[str, str]:
    """Fallback sin modelo de piezas: sector por azimut + franja de altura del bbox.

    El lado izq/der sale del azimut por tiempo, que supone vuelta completa a velocidad
    constante empezando por delante: poco fiable (se avisa en warnings).
    """
    h = shape[0]
    yc = (bbox[1] + bbox[3]) / 2 / h  # 0 = arriba
    sec = _sector(azimuth)
    zone = "low" if yc > 0.66 else "mid" if yc > 0.4 else "high"
    if sec == "front":
        return ({"low": "front_bumper", "mid": "front_bumper", "high": "hood"}[zone]), "heuristic"
    if sec == "back":
        return ({"low": "back_bumper", "mid": "back_bumper", "high": "trunk"}[zone]), "heuristic"
    part = {"low": f"{sec}_rocker_panel", "mid": f"front_{sec}_door", "high": f"front_{sec}_window"}[zone]
    return part, "heuristic"


def assign_part(dmg: dict, parts: list[dict], shape, azimuth: float) -> tuple[str, float, str]:
    """Devuelve (pieza, solape, método). Método: overlap | nearest | heuristic."""
    if not parts:
        p, how = heuristic_part(dmg["bbox"], shape, azimuth)
        return p, 0.0, how
    mk = dmg["mask"]
    a = max(1, int(mk.sum()))
    best, frac = None, 0.0
    for p in parts:
        f = np.logical_and(mk, p["mask"]).sum() / a
        if f > frac:
            best, frac = p, float(f)
    if best is not None and frac > 0.05:
        return best["part"], frac, "overlap"
    x1, y1, x2, y2 = dmg["bbox"]
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    near = min(parts, key=lambda p: (p["centroid"][0] - cx) ** 2 + (p["centroid"][1] - cy) ** 2)
    return near["part"], 0.0, "nearest"


def check_class(cls: str, conf: float, part: str) -> tuple[str | None, float, str | None]:
    """Coherencia clase <-> zona de la pieza. Devuelve (clase o None si se descarta, conf, clase original)."""
    if part in ("unknown", "side_panel"):
        return cls, conf, None
    area = C.part_area(part)
    if cls in C.AREA_CLASSES[area]:
        return cls, conf, None
    new = C.RELABEL.get((area, cls), cls)
    return (new, conf * C.RELABEL_PENALTY, cls) if new else (None, 0.0, cls)


def near_plate(dmg: dict, parts: list[dict], margin: float = C.PLATE_MARGIN) -> bool:
    """¿Centro del daño junto a la matrícula (dentro del bbox ampliado margin alturas)?"""
    x1, y1, x2, y2 = dmg["bbox"]
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    for p in parts:
        if p["part"] != "license_plate":
            continue
        a, b, c, d = p["bbox"]
        m = (d - b) * margin
        if a - m <= cx <= c + m and b - m <= cy <= d + m:
            return True
    return False
