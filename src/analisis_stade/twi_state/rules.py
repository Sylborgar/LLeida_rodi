"""Estado del TWI sin entrenamiento (opción E, nivel 0).

La relación r = s_TWI / s_fondo de las sombras dice cuánto sobresale el nervio por encima del TWI:
    r ≈ 0     -> TWI a ras del nervio (≤ 1,6 mm, ilegal)
    r = 0,27  -> 2,2 mm ;  r = 0,47 -> 3 mm ;  r = 0,6 -> 4 mm
Las probabilidades salen del Monte Carlo de la medida (ruido de las sombras).
"""
from __future__ import annotations

import numpy as np

from ..config import CHANGE_MM, LEGAL_MIN_MM, PLAN_MM, status_for

CLASSES = ("a_ras", "casi", "visible", "hundido")
CLASS_STATUS = {"a_ras": "ilegal", "casi": "cambiar", "visible": "planificar", "hundido": "correcto"}
CLASS_TEXT = {"a_ras": "TWI a ras del nervio (< 1,6 mm)", "casi": "TWI casi a ras (1,6-2,2 mm)",
              "visible": "TWI por debajo del nervio (2,2-4 mm)", "hundido": "TWI muy por debajo (> 4 mm)"}
BOUNDS = (LEGAL_MIN_MM, CHANGE_MM, PLAN_MM)


STATUS_CLASS = {v: k for k, v in CLASS_STATUS.items()}


def class_of_mm(mm: float | None) -> str | None:
    if mm is None or not np.isfinite(mm):
        return None
    return STATUS_CLASS[status_for(float(mm))]


def probs_from_samples(samples: np.ndarray) -> dict:
    s = np.asarray(samples, float)
    s = s[np.isfinite(s)]
    if s.size == 0:
        return {c: 0.25 for c in CLASSES}
    idx = np.searchsorted(BOUNDS, s, side="left")
    p = np.bincount(idx, minlength=4).astype(float) + 0.5  # suavizado
    p /= p.sum()
    return {c: round(float(v), 3) for c, v in zip(CLASSES, p)}


def rule_state(twi: dict | None) -> dict | None:
    """Estado de un TWI medido con sombras (salida de measure.twi_ratio)."""
    if not twi:
        return None
    if twi.get("flush"):
        p = {"a_ras": 0.7, "casi": 0.25, "visible": 0.04, "hundido": 0.01}  # frontera 1,6-2 mm poco resoluble
        mm = None
    else:
        p = probs_from_samples(twi.get("D_samples", []))
        mm = twi.get("D")
    cls = max(p, key=p.get)
    return {"class": cls, "status": CLASS_STATUS[cls], "probs": p, "ratio": round(float(twi["ratio"]), 3),
            "mm_from_ratio": None if mm is None else round(float(mm), 2), "source": "rules"}


def fuse(rule: dict | None, model_probs: dict | None, w_model: float) -> dict | None:
    """Combina reglas y clasificador (media ponderada de probabilidades)."""
    if rule is None and model_probs is None:
        return None
    if model_probs is None or w_model <= 0:
        return rule
    if rule is None:
        p = model_probs
        src = "model"
    else:
        p = {c: (1 - w_model) * rule["probs"][c] + w_model * model_probs[c] for c in CLASSES}
        src = f"rules+model(w={w_model:.2f})"
    cls = max(p, key=p.get)
    out = dict(rule or {})
    out.update({"class": cls, "status": CLASS_STATUS[cls], "probs": {c: round(float(v), 3) for c, v in p.items()},
                "source": src, "model_probs": model_probs})
    return out


def tire_state(states: list[dict | None]) -> dict | None:
    """Estado del neumático = el peor TWI con probabilidad suficiente (la ley mira el mínimo)."""
    st = [s for s in states if s]
    if not st:
        return None
    # probabilidad de que el PEOR surco esté en cada clase (aprox.: máximo por clase acumulada)
    worst = None
    for c in CLASSES:  # de peor a mejor
        pc = max(s["probs"][c] for s in st)
        if pc >= 0.5:
            worst = c
            break
    if worst is None:
        worst = min((s["class"] for s in st), key=CLASSES.index)
    return {"class": worst, "status": CLASS_STATUS[worst], "text": CLASS_TEXT[worst],
            "n_twi": len(st), "by_groove": [s["class"] if s else None for s in states]}
