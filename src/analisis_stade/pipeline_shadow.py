"""Pipeline B+E: profundidad con sombra lateral autocalibrada con el TWI + estado del TWI.

Entradas por posición de la rueda (una por TWI):
  - `lit`   (obligatoria): foto con la linterna a un lado, perpendicular a los surcos;
  - `ambient` (recomendada): misma foto sin linterna -> aísla la sombra de la linterna;
  - `lit2`  (opcional): linterna al otro lado -> segunda medida y detección de feathering.
No necesita conocer el ángulo de la linterna ni la escala: el TWI (1,6 mm) calibra cada foto.

`analyze_shadow()` -> (result_json, debug). `analyze_shadow_safe()` nunca lanza.
"""
from __future__ import annotations

import logging
import time
import traceback
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import config as C
from .config import status_for
from .geometry.grooves import assign_zones, detect_grooves, set_rib_columns, track_grooves, zone_columns
from .geometry.rectify import TreadRectifier, order_quad
from .heatmap import project, render
from .heatmap.grid import _interp_row
from .shadow.measure import (ShadowParams, align_to, detect_light_side, edge_offset_px, find_groove_twis,
                             k_by_groove, lateral_evidence, led_component, measure_groove)
from .twi_state import rules as R
from .wear_map import MSG, diagnose

log = logging.getLogger(__name__)
ZONES = ("zone_a", "center", "zone_b")
ZONE_LABEL = {"zone_a": "ZONA A", "center": "CENTRO", "zone_b": "ZONA B"}
MODEL_VERSION = "stade-shadow-0.1"
MSG_FEATHER = "Feathering (nervios en diente de sierra): revisar la convergencia (alineación)"


def _load(x):
    if x is None:
        return None
    if isinstance(x, (str, Path)):
        img = cv2.imread(str(x))
        if img is None:
            raise FileNotFoundError(f"no se puede leer la imagen {x}")
        return img
    return x


def _gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img


def _rect_size(width_px: float, P: ShadowParams):
    w = P.rect_w or int(np.clip(width_px, *P.rect_w_range))
    return int(w), int(P.rect_h or round(1.4 * w))


def _rect_from(mask_json, ref_bgr, P: ShadowParams, warnings):
    quad = (mask_json or {}).get("tread_quad_px")
    if quad is not None and len(quad) == 4:
        q = order_quad(quad)
        rw, rh = _rect_size(float(np.linalg.norm(q[2] - q[3])), P)
        return TreadRectifier.from_quad(q, 1, rw, rh), "mask_quad"
    from .depth import depth_anything as DA

    depth, _ = DA.predict(ref_bgr, 518)
    m = DA.tire_mask_from_depth(depth)
    if not (0.08 < m.mean() < 0.9):
        raise RuntimeError("no se encuentra la banda en la imagen (sin mask_json)")
    warnings.append("sin mask_json: banda detectada con Depth Anything (solo para segmentar)")
    cols = np.where(m[int(0.85 * m.shape[0])])[0]
    rw, rh = _rect_size(float(cols.max() - cols.min()) if cols.size else m.shape[1] * 0.6, P)
    return TreadRectifier.from_mask(m, P.n_strips, rw, rh, 0.04), "depth_segmentation"


# ---------------------------------------------------------------------------
def _side_measure(led_rect, grooves, side, P: ShadowParams, dark: float = 0.0):
    H = led_rect.shape[0]
    sh = [measure_groove(led_rect, g, side, P, dark) for g in grooves]
    yc, twis = find_groove_twis(sh, H, P)
    ks, ksrc = k_by_groove([g.x for g in grooves], twis)
    return {"side": side, "shadows": sh, "y_twi": yc, "twis": twis, "k": ks, "k_source": ksrc}


def _local_s(gs, yc, H, P, twi):
    """Sombra del fondo cerca del TWI (o de la zona de medida si no hay TWI en este surco)."""
    if twi is not None:
        return twi["s_bottom"]
    if yc is None:
        sel = gs.ys > 0.5 * H
    else:
        sel = (np.abs(gs.ys - yc) < P.local_frac * H + 0.03 * H) & (np.abs(gs.ys - yc) > 0.03 * H)
    v = gs.s[sel]
    v = v[np.isfinite(v)]
    return float(np.median(v)) if v.size >= 4 else None


FLUSH_MM = 1.5  # valor que se usa para un TWI a ras (≤ 1,6 mm): solo para el mapa y combinar


def _k_others(m, i, xs):
    """mm/px estimado con los OTROS surcos (deja fuera el propio): segunda opinión independiente."""
    tw = [t if j != i else None for j, t in enumerate(m["twis"])]
    ks, _ = k_by_groove(xs, tw)
    return ks[i]


def _groove_depth(m, i, H, P, xs):
    """Profundidad local de un surco con una luz: (mm, sd, nota, cota).

    - TWI propio no a ras: D = k·(s_fondo − c)  (lo más preciso).
    - TWI propio a ras (≤ 1,6) y escala de otros surcos: combinación por varianza inversa de
      «≤ 1,6» y k_otros·(s_fondo − c). En la frontera 1,6-2 mm un escalón de 0,2-0,4 mm da 1-2 px de
      sombra: ninguna de las dos basta sola.
    - Sin TWI propio: k de los otros surcos.
    cota: '<=' si la evidencia es «TWI a ras» y el resultado queda por debajo de 1,6.
    """
    tw = m["twis"][i]
    gs = m["shadows"][i]
    c = edge_offset_px(gs, P)
    s_loc = _local_s(gs, m["y_twi"], H, P, tw)
    k2 = _k_others(m, i, xs)
    est2 = None
    if k2 is not None and s_loc is not None:
        d2 = k2 * max(0.0, s_loc - c)
        est2 = (d2, 0.12 * d2 + 0.1)
    if tw is not None and not tw["flush"] and tw.get("D") is not None:
        # control: k depende de la linterna, no del desgaste -> la escala de los otros surcos debe dar algo
        # parecido. Si discrepa mucho, el TWI propio está mal detectado (suciedad, piedra, lámina)
        if est2 is not None and abs(tw["D"] - est2[0]) > max(1.0, 0.3 * est2[0]):
            return est2[0], est2[1] + 0.2, "others(twi_inconsistent)", None
        return tw["D"], tw["D_sd"], ("twi_saturated" if tw["saturated"] else "twi"), (">=" if tw["saturated"] else None)
    if tw is not None and tw["flush"]:
        if est2 is None:
            return FLUSH_MM, 0.25, "twi_flush", "<="
        (d1, s1), (d2, s2) = (FLUSH_MM, 0.35), est2
        if d2 - d1 > max(1.0, 0.3 * d2):  # el fondo de este surco da sombra larga: no está gastado a ras
            return d2, s2 + 0.2, "others(twi_inconsistent)", None
        w1, w2 = 1 / s1 ** 2, 1 / s2 ** 2
        d = (w1 * d1 + w2 * d2) / (w1 + w2)
        return d, float(np.sqrt(1 / (w1 + w2))), "twi_flush+others", ("<=" if d < C.LEGAL_MIN_MM else None)
    if est2 is None:
        return None, None, "no_scale", None
    sat = s_loc >= P.saturation_frac * gs.width_px
    d = min(est2[0], k2 * (P.saturation_frac * gs.width_px - c)) if sat else est2[0]
    return d, est2[1], "others" + ("_saturated" if sat else ""), (">=" if sat else None)


def _profile_mm(m, i, H, P, twi_rows_pad=0.5):
    """d(y) = k · s(y) a lo largo del surco, sin las filas del TWI ni las láminas (mediana robusta)."""
    gs, k = m["shadows"][i], m["k"][i]
    if k is None:
        return gs.ys, np.full(len(gs.ys), np.nan)
    d = k * np.clip(gs.s - edge_offset_px(gs, P), 0, None)
    tw = m["twis"][i]
    yc = m["y_twi"]
    if tw is not None:
        L = tw["y1"] - tw["y0"]
        d[(gs.ys > tw["y0"] - twi_rows_pad * L) & (gs.ys < tw["y1"] + twi_rows_pad * L)] = np.nan
    elif yc is not None:
        d[np.abs(gs.ys - yc) < 0.03 * H] = np.nan
    return gs.ys, d


def _grid(profiles, grooves, H, W, rows_sel, P: ShadowParams):
    edges = np.linspace(0, H, P.grid_rows + 1)
    rc = 0.5 * (edges[:-1] + edges[1:])
    cc = (np.arange(P.grid_cols) + 0.5) * W / P.grid_cols
    per = np.full((P.grid_rows, len(grooves)), np.nan)
    for k, (ys, d) in enumerate(profiles):
        for j in range(P.grid_rows):
            if not rows_sel(rc[j]):
                continue
            v = d[(ys >= edges[j]) & (ys < edges[j + 1])]
            v = v[np.isfinite(v)]
            if v.size >= 3:
                per[j, k] = float(np.median(v))
    # filas del TWI y láminas sin dato dentro de la zona de medida: interpolación a lo largo del surco
    inside = np.array([rows_sel(y) for y in rc])
    for k in range(per.shape[1]):
        col = per[:, k]
        ok = np.isfinite(col)
        if ok.sum() >= 2:
            fill = inside & ~ok & (np.arange(len(col)) > np.where(ok)[0].min()) & (np.arange(len(col)) < np.where(ok)[0].max())
            col[fill] = np.interp(np.where(fill)[0], np.where(ok)[0], col[ok])
    xs = np.array([g.x for g in grooves], float)
    grid = np.vstack([_interp_row(xs, per[j], cc) if np.isfinite(per[j]).any() else np.full(len(cc), np.nan)
                      for j in range(P.grid_rows)])
    return {"grid_mm": grid, "per_groove_mm": per, "row_centers": rc, "col_centers": cc, "row_edges": edges}


# ---------------------------------------------------------------------------
def analyze_shadow(lit, ambient=None, lit2=None, light: str = "auto", light2: str | None = None,
                   mask_json: dict | None = None, photo_id: str | None = None, tire_position: str | None = None,
                   markers=None, params: ShadowParams | None = None, out_dir=None, save: bool = True,
                   use_model: bool = True, position: int | None = None):
    P = params or ShadowParams()
    t0 = time.perf_counter()
    warnings: list[str] = []
    review: list[str] = []
    photo_id = photo_id or "local"
    lit, amb, lit2 = _load(lit), _load(ambient), _load(lit2)
    ref = amb if amb is not None else lit

    # 0. alineación (fotos a pulso: la cámara se mueve un poco entre la foto ambiente y la de linterna)
    aligned_ok = True
    if amb is not None:
        lit_a, ok1, _ = align_to(_gray(amb), _gray(lit), lit)
        lit = lit_a
        aligned_ok &= ok1
        if lit2 is not None:
            lit2_a, ok2, _ = align_to(_gray(amb), _gray(lit2), lit2)
            lit2 = lit2_a
            aligned_ok &= ok2
        if not aligned_ok:
            warnings.append("no se pudo alinear la foto con linterna con la ambiente: se usa sin alinear")

    # 1. geometría
    rect, geometry_source = _rect_from(mask_json, ref, P, warnings)
    W, H = rect.W, rect.H
    ref_r = _gray(rect.rectify(ref)).astype(np.float32)
    lit_r = _gray(rect.rectify(lit)).astype(np.float32)
    lit2_r = _gray(rect.rectify(lit2)).astype(np.float32) if lit2 is not None else None
    amb_r = ref_r if amb is not None else None
    led1 = led_component(lit_r, amb_r)
    led2 = led_component(lit2_r, amb_r) if lit2_r is not None else None

    # 2. surcos (en la foto ambiente; sin ella, en la media de las fotos con linterna)
    zero = np.zeros_like(ref_r)
    det = ref_r if amb is not None else (0.5 * (lit_r + lit2_r) if lit2_r is not None else lit_r)
    det_rows = slice(int(0.3 * H), H)
    grooves, _ = detect_grooves(det, zero, det_rows, P.n_grooves_expected, 0.08, 0.6, 0.04, 1.0)
    if not grooves:
        raise RuntimeError("no se detecta ningún surco longitudinal")
    track_grooves(det, zero, grooves, w_intensity=1.0)
    set_rib_columns(grooves, W)
    if len(grooves) != P.n_grooves_expected:
        warnings.append(f"se detectan {len(grooves)} surcos (esperados {P.n_grooves_expected})")
    zcols = zone_columns(grooves, W)

    # 3. sombras por luz
    lights = []
    # referencia: la otra luz (sombra al lado contrario) o, si no hay, la foto ambiente
    ref_side = lit2_r if lit2_r is not None else amb_r
    s1 = light if light in ("left", "right") else detect_light_side(lit_r, grooves, det_rows, ref_side)
    lights.append((led1, s1))
    if led2 is not None:
        s2 = light2 if light2 in ("left", "right") else ("right" if s1 == "left" else "left")
        if s2 == s1:
            warnings.append("las dos fotos con linterna tienen la luz en el mismo lado")
        lights.append((led2, s2))
    # nivel de sombra total: 0 si se ha restado la foto ambiente; si no, lo más oscuro de la banda
    dark = 0.0 if amb_r is not None else float(np.percentile(led1[int(0.3 * H):], 1))
    meas = [_side_measure(img, grooves, side, P, dark) for img, side in lights]
    # ¿hay de verdad una sombra lateral de linterna? (una foto normal también tiene surcos oscuros)
    if ref_side is not None:
        lat = lateral_evidence(lit_r, ref_side, grooves, det_rows, s1)
        verified = lat["ok"]
        if not verified:
            review.append(f"la foto con linterna no muestra una sombra lateral clara (desplazamiento "
                          f"{lat['median_shift']:.2f}, coherente en {lat['consistent']:.0%} de los surcos): "
                          "¿linterna frontal, apagada o luz ambiente fuerte?")
    else:
        lat = None
        verified = False
        review.append("solo hay una foto con linterna: sin foto ambiente ni otra linterna no se puede comprobar que "
                      "la sombra sea de la linterna -> no se publica estado (ver status_estimate)")
    contrast = float(np.nanmedian(np.concatenate([[g.contrast[g.contrast > 0].mean() if (g.contrast > 0).any() else 0
                                                     for g in m["shadows"]] for m in meas])))
    if contrast < 0.35:
        review.append(f"contraste de sombra bajo ({contrast:.2f}): ¿linterna apagada, luz frontal o mucha luz ambiente?")
    yts = [m["y_twi"] for m in meas if m["y_twi"] is not None]
    y_twi = float(np.median(yts)) if yts else None
    if len(yts) == 2 and abs(yts[0] - yts[1]) > P.twi_consensus_frac * H:
        warnings.append("las dos luces no coinciden en la fila del TWI")

    # 4. profundidad por surco (por luz y combinada) + estado del TWI
    per_groove = []
    states = []
    model = None
    if use_model:
        from .twi_state import classifier as CL

        model = CL.load_model()
    xs_g = [g.x for g in grooves]
    for i, g in enumerate(grooves):
        sides = {}
        for m in meas:
            d, sd, note, bound = _groove_depth(m, i, H, P, xs_g)
            sides[m["side"]] = {"mm": None if d is None else round(float(d), 2),
                                "sd": None if sd is None else round(float(sd), 2), "source": note, "bound": bound,
                                "k_mm_px": None if m["k"][i] is None else round(float(m["k"][i]), 4),
                                "twi": _twi_json(m["twis"][i])}
        # entre luces: si alguna mide con su propio TWI, mandan esas medidas (las de «a ras» suelen ser
        # una sombra perdida en esa luz); si no, varianza inversa de todo lo disponible
        own = [v for v in sides.values() if v["source"] in ("twi", "twi_saturated")]
        if any("inconsistent" in v["source"] for v in sides.values()):
            warnings.append(f"surco {g.idx}: su TWI no cuadra con la escala de los otros surcos (¿suciedad o piedra?); "
                            "se usa la escala de los otros")
        use = own or [v for v in sides.values() if v["mm"] is not None]
        if use:
            w = np.array([1 / max(v["sd"] or 0.3, 0.05) ** 2 for v in use])
            D = float(np.sum(w * [v["mm"] for v in use]) / w.sum())
            sd_comb = float(np.sqrt(1 / w.sum()))
            u = float(np.sqrt(P.model_floor_mm ** 2 + sd_comb ** 2))
        else:
            D, u = None, None
        bounds = {v["bound"] for v in use}
        bound = "<=" if (use and bounds == {"<="}) else (">=" if (use and bounds == {">="}) else None)
        feather = (sides["left"]["mm"] - sides["right"]["mm"]) if (
            "left" in sides and "right" in sides and sides["left"]["source"] == "twi"
            and sides["right"]["source"] == "twi") else None
        flush = bool(use) and all(v["source"].startswith("twi_flush") for v in use)
        saturated = bound == ">="
        # E: estado del TWI (reglas + clasificador opcional)
        tw_list = [m["twis"][i] for m in meas if m["twis"][i] is not None]
        st = None
        if tw_list:
            merged = dict(tw_list[0])
            if len(tw_list) > 1:
                merged["D_samples"] = np.concatenate([t["D_samples"] for t in tw_list])
                merged["flush"] = all(t["flush"] for t in tw_list)
                merged["ratio"] = float(np.mean([t["ratio"] for t in tw_list]))
                if not merged["flush"]:
                    Ds = [t["D"] for t in tw_list if t.get("D") is not None]
                    merged["D"] = float(np.mean(Ds)) if Ds else None
            st = R.rule_state(merged)
            if model is not None:
                from .twi_state import classifier as CL

                feats = CL.features(meas[0]["shadows"][i], meas[0]["twis"][i], lights[0][0], g, H) \
                    if meas[0]["twis"][i] is not None else None
                if feats is not None:
                    st = R.fuse(st, CL.predict_proba(model, feats), model["w_model"])
        states.append(st)
        per_groove.append({"idx": g.idx, "zone": g.zone, "x_rect": round(g.x, 1), "width_rect": round(g.width, 1),
                           "depth_mm": None if D is None else round(D, 2), "uncertainty_mm": None if u is None else round(u, 2),
                           "feather_mm": None if feather is None else round(feather, 2), "twi_flush": flush,
                           "lower_bound": saturated, "bound": bound,
                           "by_light": sides, "twi_state": st})
    tire_st = R.tire_state(states)

    # 5. zonas
    depth_by_zone, unc_by_zone, bound_by_zone = {}, {}, {}
    for z in ZONES:
        gz = [p for p in per_groove if p["zone"] == z]
        v = [p["depth_mm"] for p in gz if p["depth_mm"] is not None]
        uu = [p["uncertainty_mm"] for p in gz if p["uncertainty_mm"] is not None]
        depth_by_zone[z] = round(float(np.mean(v)), 2) if v else None
        unc_by_zone[z] = round(float(np.sqrt(np.mean(np.square(uu)))), 2) if uu else None
        bz = {p["bound"] for p in gz if p["depth_mm"] is not None}
        bound_by_zone[z] = "<=" if bz == {"<="} else (">=" if bz == {">="} else None)
    lo, hi = P.mm_plausible
    bad = [z for z, v in depth_by_zone.items() if v is not None and not (lo <= v <= hi)]
    if bad:
        review.append(f"profundidad fuera de rango plausible en {', '.join(bad)}: no se publica")
        depth_by_zone = {z: (None if z in bad else v) for z, v in depth_by_zone.items()}

    n_twi = sum(1 for p in per_groove if any(v["twi"]["found"] for v in p["by_light"].values()))
    any_flush = any(p["bound"] == "<=" for p in per_groove)
    if n_twi == 0:
        method = "none"
        review.append("no se detecta ningún TWI en la sombra: sin escala (pon un TWI en la parte baja de la foto)")
    elif all(p["twi_flush"] or p["depth_mm"] is None for p in per_groove):
        method = "twi_flush"
    else:
        method = "shadow_twi"
    if method != "none" and not verified:
        method = "shadow_unverified"

    # 6. estado: el mínimo; un TWI a ras sin otra evidencia en contra -> ilegal
    vals = [v for v in depth_by_zone.values() if v is not None]
    status = status_for(min(vals)) if vals else None
    if any_flush:
        status = "ilegal"
        warnings.append("TWI a ras del nervio en algún surco: profundidad ≤ 1,6 mm")
    # frontera legal: entre ~1,4 y 2,0 mm un TWI a ras y uno que sobresale 0,2-0,4 mm se distinguen por
    # menos de 1-2 px de sombra -> no se decide solo con la foto
    if vals and P.frontier_mm[0] <= min(vals) <= P.frontier_mm[1]:
        alt = "cambiar" if status == "ilegal" else "ilegal"
        review.append(f"frontera legal ({min(vals):.1f} mm): puede ser {status} o {alt}; confirmar con profundímetro")
        result_alt = alt
    else:
        result_alt = None
    if tire_st:
        ce = R.CLASSES.index(tire_st["class"])
        cs = R.CLASSES.index(R.STATUS_CLASS[status]) if status else None
        if cs is not None and abs(ce - cs) >= 2:
            review.append(f"incoherencia: mm -> {status}, estado del TWI -> {tire_st['status']}")
        elif status is None:
            status = tire_st["status"]

    # 7. fiabilidad
    us = [p["uncertainty_mm"] for p in per_groove if p["uncertainty_mm"] is not None]
    u_max = max(us) if us else None
    frac = n_twi / max(1, len(grooves))
    ks = [m["k"] for m in meas]
    k_cv = None
    kk = [k for kl in ks for k in kl if k is not None]
    if len(kk) >= 2:
        k_cv = float(np.std(kk) / np.mean(kk))
    conf = 0.0
    if method != "none":
        conf = float(np.exp(-(u_max or 1.0) / 0.8)) * (0.5 + 0.5 * frac) * (1.0 if len(meas) == 2 else 0.85)
        conf *= 1.0 if aligned_ok else 0.7
        conf *= 1.0 if contrast >= 0.35 else 0.5
        if k_cv is not None and k_cv > 0.35:
            conf *= 0.7
            warnings.append(f"la escala (mm/px) varía mucho entre surcos (CV {k_cv:.0%}): linterna muy cerca o surcos mal detectados")
    steps = [t["s_bottom"] - t["s_twi"] for m in meas for t in m["twis"] if t and not t["flush"]]
    if steps and np.median(steps) < P.min_twi_step_px:
        review.append(f"la sombra del TWI es muy corta ({np.median(steps):.1f} px < {P.min_twi_step_px:.0f}): "
                      "baja la linterna (≈ 45°) o acerca el móvil")
        conf *= 0.6
    sat = [p["idx"] for p in per_groove if p["lower_bound"]]
    if sat:
        warnings.append(f"sombra saturada en surcos {sat} (llega a la otra pared): la profundidad es una cota "
                        "inferior; sube un poco la linterna para medir neumáticos casi nuevos")
    if not verified:
        conf = min(conf, 0.3)
    if u_max is not None and u_max > 0.5:
        review.append(f"incertidumbre alta ({u_max:.2f} mm > 0,5)")
    if method != "none" and conf < 0.5:
        review.append(f"confianza baja ({conf:.2f})")
    if len(meas) == 1:
        warnings.append("una sola linterna: sin segunda medida ni detección de feathering")

    # 8. mapa (zona de medida: TWI ± measure_half) y diagnóstico
    yc = y_twi if y_twi is not None else 0.75 * H
    half = P.measure_half_frac * H
    in_meas = lambda y: abs(y - yc) <= half
    profs = []
    for i in range(len(grooves)):
        ys_all, ds = None, []
        for m in meas:
            ys, d = _profile_mm(m, i, H, P)
            ys_all = ys
            ds.append(d)
        pr = np.nanmean(np.vstack(ds), 0) if len(ds) > 1 else ds[0]
        dg = per_groove[i]["depth_mm"]
        if not np.isfinite(pr).any() and dg is not None:  # sin escala propia (TWI a ras): valor constante
            pr = np.where(np.abs(ys_all - yc) <= half, dg, np.nan)
        profs.append((ys_all, pr))
    G = _grid(profs, grooves, H, W, in_meas, P)
    rp = np.nanmean(G["grid_mm"], 1)
    row_profile = [float(v) for v in rp if np.isfinite(v)]
    diag = diagnose(depth_by_zone, row_profile if method == "shadow_twi" else None, markers, P.wear_diff_mm, 1.0)
    patterns, recs = list(diag["wear_pattern"]), list(diag["recommendations"])
    fe = [p["feather_mm"] for p in per_groove if p["feather_mm"] is not None]
    if len(fe) >= 2 and abs(np.median(fe)) >= P.feather_mm and np.all(np.sign(fe) == np.sign(np.median(fe))):
        patterns.append("feathering")
        recs.append(MSG_FEATHER)
    if status == "ilegal" and MSG["ilegal"] not in recs:
        recs = [r for r in recs if r not in (MSG["cambiar"], MSG["planificar"])]
        recs.insert(0, MSG["ilegal"])

    result: dict[str, Any] = {
        "photo_id": photo_id, "tire_position": tire_position, "position": position,
        "depth_mm": depth_by_zone, "depth_bound": bound_by_zone,
        "status": status if verified else None, "status_estimate": status, "status_alternative": result_alt,
        "uncertainty_mm": None if u_max is None else round(u_max, 2), "uncertainty_by_zone": unc_by_zone,
        "confidence": round(conf, 2), "method": method, "twi_detected": n_twi,
        "scale_cv": None if k_cv is None else round(k_cv, 3), "rf_state": None,
        "twi_state": tire_st, "wear_pattern": patterns, "recommendations": recs,
        "needs_review": bool(review), "reason": "; ".join(review) or None, "warnings": warnings,
        "artifacts": {}, "model_version": MODEL_VERSION,
        "details": {"geometry_source": geometry_source, "lights": [m["side"] for m in meas],
                    "shadow_contrast": round(contrast, 3), "aligned": aligned_ok, "lateral_light": lat,
                    "y_twi_rect": None if y_twi is None else round(y_twi, 1),
                    "measure_rows_rect": [round(max(0, yc - half), 1), round(min(H, yc + half), 1)],
                    "n_grooves": len(grooves), "grooves": per_groove, "tire_type": diag["tire_type"],
                    "timings_s": {}},
    }
    debug = dict(rect=rect, img=ref, lit=lit, ref_r=ref_r, leds=[l for l, _ in lights], meas=meas, grooves=grooves,
                 grid=G, zone_cols=zcols, y_twi=y_twi, measure=(yc - half, yc + half), params=P, profiles=profs)
    if save:
        out = Path(out_dir) if out_dir else C.RESULTS_DIR / photo_id
        out.mkdir(parents=True, exist_ok=True)
        result["artifacts"] = save_artifacts(out, result, debug)
    result["details"]["timings_s"]["total"] = round(time.perf_counter() - t0, 3)
    if save:
        render.save_json(_jsonable(result), Path(out) / "result.json")
    return _jsonable(result), debug


def _twi_json(t):
    if t is None:
        return {"found": False}
    keys = ("y", "y0", "y1", "s_twi", "s_bottom", "ratio", "k", "D", "D_sd", "score", "c_px", "w_px")
    return {"found": True, "flush": bool(t["flush"]), "saturated": bool(t.get("saturated")),
            **{k: (round(float(t[k]), 4) if t.get(k) is not None else None) for k in keys}}


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return _jsonable(o.tolist())
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, float) and not np.isfinite(o):
        return None
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


# ---------------------------------------------------------------------------
def shadow_debug_image(debug, result) -> np.ndarray:
    """Imagen rectificada (componente de la linterna) con bordes de sombra, TWI y mm por surco."""
    led = debug["leds"][0]
    v = np.clip(led / max(np.percentile(led, 99), 1e-6) * 230, 0, 255).astype(np.uint8)
    out = cv2.cvtColor(v, cv2.COLOR_GRAY2BGR)
    m = debug["meas"][0]
    H, W = led.shape
    for gs, tw, g in zip(m["shadows"], m["twis"], debug["grooves"]):
        for y, a, b in zip(gs.ys[::2], gs.xl[::2], gs.xs[::2]):
            if np.isfinite(a) and np.isfinite(b):
                cv2.line(out, (int(a), int(y)), (int(b), int(y)), (0, 140, 255), 1)
        if tw:
            col = (0, 0, 255) if tw["flush"] else (0, 255, 0)
            x0, x1 = int(g.x - g.width), int(g.x + g.width)
            cv2.rectangle(out, (x0, int(tw["y0"])), (x1, int(tw["y1"])), col, 2)
            txt = "a ras" if tw["flush"] else f"{tw['D']:.1f}mm" if tw.get("D") else "?"
            cv2.putText(out, txt, (x0, int(tw["y0"]) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2, cv2.LINE_AA)
    y0, y1 = debug["measure"]
    for y in (y0, y1):
        cv2.line(out, (0, int(y)), (W, int(y)), (255, 255, 255), 1)
    cv2.putText(out, f"luz: {m['side']}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 0), 2, cv2.LINE_AA)
    return out


def save_artifacts(out: Path, result: dict, debug: dict) -> dict:
    G, rect, img = debug["grid"], debug["rect"], debug["img"]
    grid = G["grid_mm"]
    zc = debug["zone_cols"]
    y0, y1 = debug["measure"]
    ym = 0.5 * (max(0, y0) + min(rect.H, y1))
    pts = {z: rect.rect_to_img([[0.5 * (a + b), ym]])[0] for z, (a, b) in zc.items()}
    labels = {ZONE_LABEL[z]: (pts[z], result["depth_mm"].get(z)) for z in ZONES}
    st = result["status"] or "sin medida"
    head = f"{result['tire_position'] or ''} {st.upper()} | conf {result['confidence']:.2f}"
    if result.get("twi_state"):
        head += f" | TWI: {result['twi_state']['class']}"
    if result["needs_review"]:
        head += " | REVISAR"
    files = {}
    if np.isfinite(grid).any():
        cv2.imwrite(str(out / "overlay.png"), project.overlay(img, grid, rect, debug["params"].overlay_alpha, labels,
                                                              status_text=head, near_from=max(0, y0)))
        cv2.imwrite(str(out / "heatmap_rectified.png"),
                    render.heatmap_rectified(grid, cv2.cvtColor(debug["ref_r"].astype(np.uint8), cv2.COLOR_GRAY2BGR),
                                             debug["grooves"], max(0, y0)))
        render.save_json(render.heatmap3d_json(np.where(np.isfinite(grid), grid, np.nan), G["row_centers"],
                                               G["col_centers"], (rect.W, rect.H), zc, result["depth_mm"]),
                         out / "heatmap3d.json")
        files.update(overlay=out / "overlay.png", heatmap=out / "heatmap_rectified.png", heatmap3d=out / "heatmap3d.json")
    cv2.imwrite(str(out / "shadow_debug.png"), shadow_debug_image(debug, result))
    files["shadow_debug"] = out / "shadow_debug.png"
    grid_json = {"units": "mm", "grid_mm": np.where(np.isfinite(grid), np.round(grid, 2), None).tolist(),
                 "row_centers_rect": G["row_centers"].tolist(), "col_centers_rect": G["col_centers"].tolist(),
                 "zone_cols_rect": zc, "measure_rows_rect": [float(y0), float(y1)], "homography": rect.to_json(),
                 "grooves_px": [{"idx": g.idx, "zone": g.zone,
                                 "polyline_px": np.round(rect.rect_to_img(np.stack(
                                     [g.xs_by_row[::20], np.arange(0, rect.H, 20)], 1)), 1).tolist()}
                                for g in debug["grooves"]]}
    render.save_json(grid_json, out / "grid.json")
    files["grid"] = out / "grid.json"

    def rel(p):
        try:
            return f"{C.DATA_URL_PREFIX}/{p.relative_to(C.DATA_DIR).as_posix()}"
        except ValueError:
            return str(p)
    return {k: rel(v) for k, v in files.items()}


def analyze_shadow_safe(lit, **kw) -> dict:
    photo_id = kw.get("photo_id") or "local"
    try:
        res, _ = analyze_shadow(lit, **kw)
        return res
    except Exception as e:
        log.exception("análisis por sombra fallido")
        return {"photo_id": photo_id, "tire_position": kw.get("tire_position"), "position": kw.get("position"),
                "depth_mm": {z: None for z in ZONES}, "status": None, "uncertainty_mm": None, "confidence": 0.0,
                "method": "error", "twi_detected": 0, "scale_cv": None, "rf_state": None, "twi_state": None,
                "wear_pattern": [], "recommendations": [], "needs_review": True,
                "reason": f"error: {type(e).__name__}: {e}", "warnings": [], "artifacts": {},
                "model_version": MODEL_VERSION, "details": {"traceback": traceback.format_exc(limit=3)}}
