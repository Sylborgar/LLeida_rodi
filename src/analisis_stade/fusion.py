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


def _zona(frac: float | None) -> str | None:
    """Sección de la banda a partir de la posición de la ranura (0 = un hombro, 1 = el otro)."""
    if frac is None:
        return None
    return "zona A" if frac < 1 / 3 else ("centro" if frac <= 2 / 3 else "zona B")


def _frac_rueda(g: dict, sil: dict) -> float | None:
    """Posición de la ranura en el ancho de toda la rueda (no solo de la corona medida)."""
    tp = sil.get("tire_px") or {}
    if g.get("x_px") is None or not tp.get("x_r"):
        return g.get("pos_frac")
    return (g["x_px"] - tp["x_l"]) / max(1, tp["x_r"] - tp["x_l"])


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
           "error": sil.get("error"), "usable": False,
           # para dibujar en la web: perfil de la corona en mm y cada ranura medida
           "perfil": sil.get("profile"),
           "ranuras": [{"id": g.get("id"), "x_mm": g.get("x_mm"), "mm": g.get("depth_mm"),
                        "unc": g.get("uncertainty_mm"), "status": g.get("status"),
                        "principal": g.get("main_groove_zone"),
                        "zona": _zona(_frac_rueda(g, sil))} for g in sil.get("grooves", [])],
           "escala_mm_px": (sil.get("scale") or {}).get("mm_per_px"),
           "ancho_seccion_mm": (sil.get("scale") or {}).get("section_width_mm")}
    if dmin is not None and unc is not None:
        out["unc"] = round(math.sqrt(unc ** 2 + (scale_rel * dmin) ** 2), 2)  # + error de escala del ancho
        out["usable"] = (sil.get("confidence") or 0) >= 0.3

    # Sin ranuras medidas pero con perfil de la corona: estimacion por el punto mas
    # profundo del perfil (tolerancia alta de demo; marcar para revision).
    if not out["usable"]:
        # el analisis guarda el perfil como "profile" (la API lo traduce a "perfil" para la ui)
        prof = sil.get("profile") or sil.get("perfil") or {}
        prof_ys = prof.get("depth_mm") or []
        if len(prof_ys) >= 30:
            ys = sorted(prof_ys)
            out["min_mm"] = round(ys[-1], 2)          # muesca mas profunda = menos dibujo
            out["unc"] = round(max(0.5, (ys[-1] - ys[len(ys) // 2]) * 0.5), 2)
            out["usable"] = True
            out["estimado_por_perfil"] = True
            out["warnings"] = ["sin muescas aisladas: estimacion por el perfil de la corona (vision clasica); validar con profundimetro"]
    out["warnings"] = out.get("warnings", [])[:2]     # ui: menos texto saturado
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
    fusion = {"min_mm": None if D is None else round(D, 2), "unc": None if U is None else round(U, 2),
              "status": status, "legal": legal, "fuente": fuente, "needs_review": review,
              "motivos": motivos, "recomendaciones": recs, "vida_util_pct": vida,
              "umbrales_mm": {"legal": LEGAL_MIN_MM, "cambiar": CHANGE_MM, "planificar": PLAN_MM,
                              "nuevo": NEW_TIRE_MM}}
    fusion["confianza"] = _confianza(fusion, S, W, flanco, profundimetro_mm)
    fusion["cambiar"] = CAMBIAR_TEXTO.get(status)
    fusion["conclusion"] = conclusion(fusion, S, W, flanco, profundimetro_mm)
    return {"silueta": S, "sombra": W, "flanco": flanco, "fusion": fusion}


CAMBIAR_TEXTO = {"ilegal": "Sí, ya", "cambiar": "Sí, pronto", "planificar": "Planificar", "correcto": "No"}


def _confianza(fu: dict, S: dict | None, W: dict | None, flanco: dict, gauge: float | None) -> float | None:
    """Confianza 0-1 de la profundidad final: la del método que la da, rebajada si la escala es por defecto
    o si 1,6 mm cae dentro del margen de error. Profundímetro = 1."""
    if fu["min_mm"] is None:
        return None
    if gauge is not None:
        return 1.0
    cs = []
    if "silueta" in fu["fuente"] and S:
        cs.append(S.get("confidence") or 0)
    if "sombra" in fu["fuente"] and W:
        cs.append(W.get("confidence") or 0)
    c = max(cs) if cs else 0.3
    if fu["fuente"] == ["silueta"] and flanco.get("ancho_fuente") != "flanco":
        c *= 0.8                                           # escala con 205 mm por defecto
    if fu["legal"] == "DUDOSO":
        c *= 0.8
    return round(min(c, 0.95), 2)


ESTADO_TITULO = {"ilegal": "ILEGAL: sustituir de inmediato", "cambiar": "CAMBIAR PRONTO",
                 "planificar": "PLANIFICAR EL CAMBIO", "correcto": "EN BUEN ESTADO"}
TRAMO_TEXTO = {
    "ilegal": "Está por debajo de 1,6 mm, el mínimo legal (RGV, anexo VII): no puede circular así.",
    "cambiar": "Está entre 1,6 y 2,2 mm: todavía es legal, pero queda muy poco margen y en mojado frena peor.",
    "planificar": "Está entre 2,2 y 4 mm: es legal y seguro, pero conviene prever el cambio en los próximos meses.",
    "correcto": "Está por encima de 4 mm: el dibujo está en buen estado.",
}


def _mm(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}".replace(".", ",")


def conclusion(fu: dict, S: dict | None, W: dict | None, flanco: dict, gauge: float | None) -> dict:
    """Conclusión en texto para el cliente y el técnico: estado, predicción, recomendación y motivo."""
    st, D, U = fu["status"], fu["min_mm"], fu["unc"]
    if D is None:
        return {"estado": None, "titulo": "SIN PREDICCIÓN",
                "prediccion": "No hay medida de la profundidad del dibujo.",
                "recomendacion": "Repetir la foto de la banda (rueda de pie, de frente y con fondo claro detrás de la "
                                 "parte de arriba) o medir con el profundímetro.",
                "motivo": " ".join(fu["motivos"]) or "Falta la foto de la banda."}
    pred = f"Profundidad mínima estimada: {_mm(D)} ± {_mm(U)} mm"
    if fu.get("vida_util_pct") is not None:
        pred += f" (le queda aproximadamente un {fu['vida_util_pct']:.0f} % de vida útil del dibujo)"
    pred += "."
    m = []
    fuente = fu["fuente"]
    if gauge is not None:
        m.append(f"El técnico ha medido {_mm(gauge)} mm con el profundímetro; esa medida manda sobre los análisis.")
    elif "silueta" in fuente and S:
        rr = [r for r in S.get("ranuras", []) if r.get("mm") is not None]
        txt = "Medido por visión clásica en la silueta superior de la rueda, donde cada ranura se ve como una muesca"
        if rr:
            peor = min(rr, key=lambda r: r["mm"])
            txt += (f": se han medido {len(rr)} ranuras ({' · '.join(_mm(r['mm']) for r in rr)} mm) y la más gastada "
                    f"es la #{peor['id']}")
        m.append(txt + ".")
        if "sombra" in fuente:
            m.append("La medida con la sombra de la linterna (usando el TWI de 1,6 mm como regla) coincide, así que "
                     "se combinan las dos.")
        if flanco.get("ancho_fuente") == "flanco":
            m.append(f"La escala en mm sale del ancho de sección leído en el flanco ({flanco['ancho_mm']:.0f} mm).")
        else:
            m.append("La escala en mm se ha calculado con un ancho de sección estándar de 205 mm, porque aún no se ha "
                     "leído la medida del flanco (±10 %).")
    elif "sombra" in fuente:
        m.append("Medido con la sombra de una linterna lateral, usando el testigo de desgaste (TWI, 1,6 mm) como regla.")
    if "twi" in fuente:
        m.append("El testigo de desgaste (TWI) está a ras del dibujo, lo que por sí solo indica que no cumple.")
    m.append(TRAMO_TEXTO[st])
    if fu["legal"] == "DUDOSO":
        m.append("El mínimo legal de 1,6 mm queda dentro del margen de error de la medida, así que no se puede "
                 "asegurar que cumpla: hay que confirmarlo con el profundímetro.")
    elif fu["needs_review"]:
        m.append("Conviene que el técnico lo revise: " + "; ".join(fu["motivos"]) + ".")
    rec = " ".join(r.rstrip(".") + "." for r in fu["recomendaciones"])
    if fu["legal"] == "DUDOSO" and gauge is None:
        rec += " Antes de entregar el coche, medir con el profundímetro."
    return {"estado": st, "titulo": ESTADO_TITULO[st], "prediccion": pred, "recomendacion": rec.strip(),
            "motivo": " ".join(m)}
