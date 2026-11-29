"""Fusión de los análisis del estado de la banda en un veredicto único por rueda.

Entradas (todas opcionales):
  - silueta: salida de silhouette.analyze (muescas de la silueta superior; escala = ancho de sección)
  - sombra:  salida de pipeline_shadow.analyze_shadow (linterna lateral + TWI)
  - flanco:  lectura del flanco (medida -> ancho de sección; DOT -> antigüedad)
  - profundimetro: medida manual del técnico (manda sobre todo)

Reglas:
  1. Profundímetro -> manda.
  2. El TWI manda: si la sombra (verificada) ve el TWI a ras -> ilegal aunque los mm digan otra cosa.
  3. Silueta y sombra coinciden (|a−b| ≤ 2σ combinada) -> media ponderada por 1/σ².
     No coinciden -> la más baja + needs_review + motivo.
  4. Un solo método -> ese, indicado en `fuente`.
  5. Legal: CUMPLE / NO_CUMPLE / DUDOSO (si 1,6 mm cae dentro de ±2σ).
"""
from __future__ import annotations

import math

from .config import CHANGE_MM, LEGAL_MIN_MM, NEW_TIRE_MM, PLAN_MM, status_for

DEFAULT_SECTION_MM = 205.0
STATUS_TEXT = {"ilegal": "Sustituir de inmediato: por debajo del mínimo legal (1,6 mm)",
               "cambiar": "Cambiar el neumático pronto (≤ 2,2 mm)",
               "planificar": "Planificar el cambio (≤ 4 mm)",
               "correcto": "Dibujo en buen estado"}
WEAR_TEXT = {
    "desgaste_lateral_a": "Desgaste en un hombro (zona A): revisar alineación (caída/convergencia)",
    "desgaste_lateral_b": "Desgaste en un hombro (zona B): revisar alineación (caída/convergencia)",
    "presion_baja": "Los dos hombros más gastados: presión baja habitual",
    "presion_alta": "Centro más gastado: sobrepresión",
    "feathering": "Feathering (nervios en diente de sierra): revisar convergencia",
    "desgaste_irregular": "Desgaste irregular: revisar equilibrado, amortiguadores y frenos",
}


def flanco_info(lectura: dict | None) -> dict:
    """Ancho de sección y antigüedad a partir de lectura.json (o valores por defecto)."""
    out = {"medida": None, "ancho_mm": None, "ancho_fuente": "por_defecto", "ancho_nivel": None,
           "dot": None, "antiguedad_anios": None, "confirmado": False}
    if not lectura:
        return out
    campos = lectura.get("campos", {})
    med = campos.get("medida") or {}
    dot = campos.get("dot") or {}
    out["medida"] = med.get("valor")
    out["confirmado"] = bool(lectura.get("confirmado"))
    ancho = (med.get("extra") or {}).get("ancho_mm")
    if ancho:
        out["ancho_mm"] = float(ancho)
        out["ancho_fuente"] = "flanco"
        out["ancho_nivel"] = "alta" if out["confirmado"] else med.get("nivel")
    out["dot"] = dot.get("valor")
    out["antiguedad_anios"] = (dot.get("extra") or {}).get("antiguedad_anios")
    return out


def section_width(flanco: dict) -> tuple[float, float]:
    """(ancho_mm, error relativo de escala) para la silueta."""
    if flanco.get("ancho_mm"):
        rel = 0.04 if flanco.get("ancho_nivel") == "alta" else 0.07
        return flanco["ancho_mm"], rel
    return DEFAULT_SECTION_MM, 0.10


def silueta_summary(sil: dict | None, scale_rel: float) -> dict | None:
    if not sil:
        return None
    d = sil.get("depth_mm") or {}
    dmin = d.get("min")
    unc = d.get("uncertainty")
    out = {"min_mm": dmin, "mean_mm": d.get("mean"), "unc": None,
           "legal_status": (sil.get("classification") or {}).get("legal_status"),
           "confidence": sil.get("confidence"),
           "grooves_mm": [g.get("depth_mm") for g in sil.get("grooves", []) if g.get("main_groove_zone")]
           or [g.get("depth_mm") for g in sil.get("grooves", [])],
           "warnings": [w for w in sil.get("warnings", []) if "ancho de sección por defecto" not in w],
           "error": sil.get("error"), "usable": False}
    if dmin is not None and unc is not None:
        out["unc"] = round(math.sqrt(unc ** 2 + (scale_rel * dmin) ** 2), 2)  # + error de escala del ancho
        out["usable"] = (sil.get("confidence") or 0) >= 0.3
    return out


def sombra_summary(sh: dict | None) -> dict | None:
    if not sh:
        return None
    zones = sh.get("depth_mm") or {}
    vals = [v for v in zones.values() if v is not None]
    twi = sh.get("twi_state") or {}
    bounds = sh.get("depth_bound") or {}
    verified = sh.get("status") is not None and sh.get("method") not in ("none", "error", "shadow_unverified")
    return {"min_mm": round(min(vals), 2) if vals else None, "zones_mm": zones,
            "unc": sh.get("uncertainty_mm"), "twi_state": twi.get("class"), "twi_text": twi.get("text"),
            "twi_flush": any(b == "<=" for b in bounds.values()) or twi.get("class") == "a_ras",
            "status": sh.get("status"), "status_estimate": sh.get("status_estimate"),
            "verified": verified, "wear_pattern": sh.get("wear_pattern", []),
            "confidence": sh.get("confidence"), "reason": sh.get("reason"), "method": sh.get("method"),
            "usable": verified and bool(vals)}


def fuse(silueta: dict | None = None, sombra: dict | None = None, flanco: dict | None = None,
         profundimetro_mm: float | None = None) -> dict:
    """Veredicto único. `silueta`/`sombra` son las salidas en bruto de cada análisis."""
    flanco = flanco or flanco_info(None)
    _, scale_rel = section_width(flanco)
    S = silueta_summary(silueta, scale_rel)
    W = sombra_summary(sombra)
    motivos, fuente = [], []
    review = False
    D = U = None

    if profundimetro_mm is not None:
        D, U, fuente = float(profundimetro_mm), 0.1, ["profundimetro"]
    else:
        cands = []
        if S and S["usable"]:
            cands.append(("silueta", S["min_mm"], max(S["unc"], 0.1)))
        if W and W["usable"]:
            cands.append(("sombra", W["min_mm"], max(W["unc"] or 0.3, 0.1)))
        if len(cands) == 2:
            (n1, a, ua), (n2, b, ub) = cands
            sc = math.sqrt(ua ** 2 + ub ** 2)
            if abs(a - b) <= 2 * sc:
                w1, w2 = 1 / ua ** 2, 1 / ub ** 2
                D, U = (w1 * a + w2 * b) / (w1 + w2), math.sqrt(1 / (w1 + w2))
            else:
                (n, D, U) = min(cands, key=lambda c: c[1])
                review = True
                motivos.append(f"la silueta da {a:.1f} mm y la sombra {b:.1f} mm: se toma la más baja ({n})")
            fuente = [n1, n2]
        elif len(cands) == 1:
            fuente = [cands[0][0]]
            D, U = cands[0][1], cands[0][2]
        if S and not S["usable"] and silueta:
            motivos.append("silueta sin medida fiable" + (f" ({S['error']})" if S.get("error") else ""))
        if W and not W["usable"] and sombra:
            motivos.append("sombra sin verificar: " + (W["reason"] or "sin medida"))

    status = status_for(D) if D is not None else None
    # el TWI manda (solo si la sombra está verificada: es una evidencia directa del límite legal)
    if profundimetro_mm is None and W and W["verified"] and W["twi_flush"]:
        if status != "ilegal":
            motivos.append("el TWI está a ras del nervio: ilegal aunque los mm digan otra cosa")
            review = True
        status = "ilegal"
        fuente = sorted(set(fuente + ["twi"]))

    legal = None
    if D is not None:
        if status == "ilegal" and W and W["verified"] and W["twi_flush"] and profundimetro_mm is None:
            legal = "NO_CUMPLE"
        elif abs(D - LEGAL_MIN_MM) <= 2 * (U or 0):
            legal = "DUDOSO"
            review = True
            motivos.append(f"margen < 2σ sobre 1,6 mm ({D:.2f} ± {U:.2f})")
        else:
            legal = "CUMPLE" if D >= LEGAL_MIN_MM else "NO_CUMPLE"
    if fuente == ["silueta"] and flanco.get("ancho_fuente") == "por_defecto":
        motivos.append("sin lectura de la medida del flanco: escala con 205 mm (±10 %)")
    if D is None:
        review = True
        if not motivos:
            motivos.append("sin análisis todavía: falta la foto de la banda o la foto con linterna")

    recs = []
    if status:
        recs.append(STATUS_TEXT[status])
    for p in (W or {}).get("wear_pattern", []) if W and W["verified"] else []:
        if p in WEAR_TEXT:
            recs.append(WEAR_TEXT[p])
    age = flanco.get("antiguedad_anios")
    if age is not None:
        if age >= 10:
            recs.append(f"Neumático de {age:.0f} años: sustituir por antigüedad aunque tenga dibujo")
        elif age >= 6:
            recs.append(f"Neumático de {age:.0f} años: revisar grietas y endurecimiento de la goma")
    vida = None if D is None else round(100 * max(0.0, min(1.0, (D - LEGAL_MIN_MM) / (NEW_TIRE_MM - LEGAL_MIN_MM))), 1)
    return {
        "silueta": S, "sombra": W, "flanco": flanco,
        "fusion": {"min_mm": None if D is None else round(D, 2), "unc": None if U is None else round(U, 2),
                   "status": status, "legal": legal, "fuente": fuente, "needs_review": review,
                   "motivos": motivos, "recomendaciones": recs, "vida_util_pct": vida,
                   "umbrales_mm": {"legal": LEGAL_MIN_MM, "cambiar": CHANGE_MM, "planificar": PLAN_MM,
                                   "nuevo": NEW_TIRE_MM}},
    }
