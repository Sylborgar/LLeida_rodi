"""Diagnóstico del patrón de desgaste y recomendaciones (alineación, presión, rotación)."""
from __future__ import annotations

from typing import Iterable

import numpy as np

from .config import status_for

MSG = {
    "alineacion": "Revisar alineación (convergencia/caída)",
    "presion_baja": "Revisar presión: los dos hombros más gastados apuntan a presión baja habitual",
    "presion_alta": "Revisar presión: el centro más gastado apunta a sobrepresión",
    "irregular": "Desgaste irregular a lo largo de la banda: revisar equilibrado, amortiguadores y frenos (posibles planos de frenada)",
    "ilegal": "Sustituir de inmediato: por debajo del mínimo legal (1,6 mm)",
    "cambiar": "Cambiar el neumático pronto (≤ 2,2 mm)",
    "planificar": "Planificar el cambio (≤ 4 mm)",
}


def tire_type(markers: Iterable[str] | str | None) -> dict:
    """Tipo de dibujo a partir de lo leído en el flanco (nivel 2): OUTSIDE/INSIDE, ROTATION."""
    if markers is None:
        return {"known": False, "asymmetric": None, "directional": None}
    if isinstance(markers, str):
        markers = [m for m in markers.replace(";", ",").split(",")]
    ms = {m.strip().upper() for m in markers if m and m.strip()}
    if not ms or ms == {"UNKNOWN"}:
        return {"known": False, "asymmetric": None, "directional": None}
    return {"known": True, "asymmetric": bool(ms & {"OUTSIDE", "INSIDE"}), "directional": "ROTATION" in ms}


def rotation_advice(tt: dict) -> str:
    if not tt["known"]:
        return ("Rotar o cruzar la rueda para igualar el desgaste. Atención: no se sabe si es direccional "
                "(ROTATION) o asimétrica (OUTSIDE/INSIDE); comprobar el flanco antes de cruzarla")
    if tt["directional"] and tt["asymmetric"]:
        return "Direccional y asimétrica: solo se puede rotar delante↔detrás en el mismo lado (sin cruzar ni dar la vuelta en la llanta)"
    if tt["directional"]:
        return "Direccional (ROTATION): rotar delante↔detrás en el mismo lado; no cambiarla de lado"
    if tt["asymmetric"]:
        return "Asimétrica (OUTSIDE/INSIDE): se puede rotar o cruzar, pero sin darle la vuelta en la llanta (OUTSIDE siempre hacia fuera)"
    return "Rotar o cruzar la rueda para igualar el desgaste"


def diagnose(depth_by_zone: dict, row_profile_mm: Iterable[float] | None = None, markers=None,
             diff_mm: float = 1.0, row_diff_mm: float = 1.0) -> dict:
    a, c, b = (depth_by_zone.get(k) for k in ("zone_a", "center", "zone_b"))
    patterns, recs = [], []
    tt = tire_type(markers)
    if None not in (a, c, b):
        low_a, low_b = a <= c - diff_mm, b <= c - diff_mm
        if low_a and low_b:
            patterns.append("presion_baja")
            recs.append(MSG["presion_baja"])
        if a <= c - diff_mm and a <= b - diff_mm:
            patterns.append("desgaste_lateral_a")
        elif b <= c - diff_mm and b <= a - diff_mm:
            patterns.append("desgaste_lateral_b")
        if c <= a - diff_mm and c <= b - diff_mm:
            patterns.append("presion_alta")
            recs.append(MSG["presion_alta"])
        if any(p.startswith("desgaste_lateral") for p in patterns):
            recs += [MSG["alineacion"], rotation_advice(tt)]
    rows = np.array([r for r in (row_profile_mm or []) if r is not None and np.isfinite(r)], float)
    if rows.size >= 3 and rows.max() - rows.min() > row_diff_mm:
        patterns.append("desgaste_irregular")
        recs.append(MSG["irregular"])
    vals = [v for v in (a, c, b) if v is not None]
    st = status_for(min(vals)) if vals else None
    if st in ("ilegal", "cambiar", "planificar"):
        recs.insert(0, MSG[st])
    return {"wear_pattern": patterns, "recommendations": recs, "tire_type": tt, "status": st}
