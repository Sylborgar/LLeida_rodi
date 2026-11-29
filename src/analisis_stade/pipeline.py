"""Pipeline por foto: banda -> profundidad (mm) por zona + mapa de calor + diagnóstico.

`analyze()` devuelve (result_json, debug). `analyze_safe()` nunca lanza: ante cualquier fallo
devuelve el JSON con needs_review=true y `reason`.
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
from .config import Params, status_for
from .depth import depth_anything as DA
from .depth.scale import bottom_value, combine_scales, rib_value
from .geometry.grooves import assign_zones, detect_grooves, set_rib_columns, track_grooves, zone_columns
from .geometry.rectify import TreadRectifier, order_quad
from .geometry.twi import find_twi
from .heatmap import project, render
from .heatmap.grid import build_grid, zone_values
from .quality import roboflow_state as RF
from .wear_map import diagnose

log = logging.getLogger(__name__)
ZONES = ("zone_a", "center", "zone_b")
ZONE_LABEL = {"zone_a": "ZONA A", "center": "CENTRO", "zone_b": "ZONA B"}


# ---------------------------------------------------------------------------
def _parse_mask(mask_json: dict | None, img_shape):
    """tread_quad_px: 4 puntos. twi_band_px: [y0, y1] o 4 puntos. zone_dividers: [f0, f1] opcional."""
    if not mask_json:
        return None, None, None
    quad = mask_json.get("tread_quad_px")
    quad = order_quad(quad) if quad is not None and len(quad) == 4 else None
    band = mask_json.get("twi_band_px")
    if band is not None:
        b = np.asarray(band, float)
        band = b.reshape(-1, 2) if b.size >= 8 else b.ravel()[:2]
    div = mask_json.get("zone_dividers")
    return quad, band, (tuple(div) if div else None)


def _band_to_rect_rows(band, rect: TreadRectifier):
    if band is None:
        return None
    if band.ndim == 2:  # quad de puntos -> filas rectificadas
        r = rect.img_to_rect(band)
        ys = r[:, 1][np.isfinite(r[:, 1])]
        if ys.size == 0:
            return None
        return int(max(0, ys.min())), int(min(rect.H, ys.max()))
    # [y0, y1] en px de la imagen: se proyectan en la línea central del quad
    q = rect.outer_quad
    xc = 0.5 * (q[:, 0].min() + q[:, 0].max())
    r = rect.img_to_rect([[xc, band[0]], [xc, band[1]]])
    ys = r[:, 1][np.isfinite(r[:, 1])]
    return (int(max(0, ys.min())), int(min(rect.H, ys.max()))) if ys.size == 2 else None


def _contrast_mask(img):
    """Último recurso sin red ni profundidad: la goma es la región oscura grande y central."""
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (0, 0), 5)
    _, m = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    n, lab, st, _ = cv2.connectedComponentsWithStats((m > 0).astype(np.uint8))
    if n <= 1:
        return None
    i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    return cv2.morphologyEx((lab == i).astype(np.uint8), cv2.MORPH_OPEN, np.ones((25, 25), np.uint8)) > 0


def _zone_crops(img, rect: TreadRectifier, zcols, near_from):
    crops = {}
    for z, (x0, x1) in zcols.items():
        pts = rect.rect_to_img([[x0, near_from], [x1, near_from], [x1, rect.H - 1], [x0, rect.H - 1]])
        x, y, w, h = cv2.boundingRect(np.round(pts).astype(np.int32))
        crops[z] = img[max(0, y):y + h, max(0, x):x + w]
    return crops


def _rel(path: Path) -> str:
    try:
        return f"{C.DATA_URL_PREFIX}/{path.relative_to(C.DATA_DIR).as_posix()}"
    except ValueError:
        return str(path)


# ---------------------------------------------------------------------------
def analyze(img: np.ndarray, mask_json: dict | None = None, photo_id: str | None = None,
            tire_position: str | None = None, markers=None, params: Params | None = None,
            out_dir: str | Path | None = None, use_roboflow: bool = True, save: bool = True):
    P = params or Params()
    t_all = time.perf_counter()
    T: dict[str, float] = {}
    warnings: list[str] = []
    review: list[str] = []
    photo_id = photo_id or "local"
    H_img, W_img = img.shape[:2]

    # 0. máscara de captura
    quad, band, dividers = _parse_mask(mask_json, img.shape)

    # 1. Roboflow global (rápido, cacheado)
    t = time.perf_counter()
    rf_global = RF.infer(img) if use_roboflow else None
    T["roboflow_global"] = time.perf_counter() - t
    if use_roboflow and rf_global is None:
        warnings.append("Roboflow no disponible (sin ROBOFLOW_API_KEY o sin red): rf_state=null")

    # 3 (antes que 2: la profundidad también sirve para segmentar la rueda)
    depth, T["depth_anything"] = DA.predict(img, P.depth_input_size)

    # 2. geometría
    geometry_source = None
    rect = None
    tire_mask = None
    if quad is not None:
        rect = TreadRectifier.from_quad(quad, P.n_strips, P.rect_w, P.rect_h)
        geometry_source = "mask_quad"
    else:
        tire_mask = DA.tire_mask_from_depth(depth)
        frac = tire_mask.mean()
        if 0.08 < frac < 0.9:
            rect = TreadRectifier.from_mask(tire_mask, P.n_strips, P.rect_w, P.rect_h, P.quad_top_margin)
            geometry_source = "depth_segmentation"
        elif rf_global and rf_global.get("box_px"):
            x0, y0, x1, y1 = rf_global["box_px"]
            rect = TreadRectifier.from_quad([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], P.n_strips, P.rect_w, P.rect_h)
            geometry_source = "roboflow_box"
        else:
            cm = _contrast_mask(img)
            if cm is None or cm.mean() < 0.05:
                raise RuntimeError("no se encuentra la banda en la imagen")
            rect = TreadRectifier.from_mask(cm, P.n_strips, P.rect_w, P.rect_h, P.quad_top_margin)
            geometry_source = "contrast_segmentation"
            review.append("banda localizada solo por contraste")
        warnings.append(f"sin mask_json: banda detectada automáticamente ({geometry_source}); "
                        "la homografía sobre un cilindro es aproximada")
    q = rect.outer_quad
    if (q[1, 0] - q[0, 0]) < 0.15 * W_img:
        review.append("banda muy estrecha en la imagen (foto lejana o mal encuadrada)")

    rect_bgr = rect.rectify(img)
    rect_gray = cv2.cvtColor(rect_bgr, cv2.COLOR_BGR2GRAY)
    rect_depth = rect.rectify(depth)
    near_from = int(P.measure_from * P.rect_h)
    near = slice(near_from, P.rect_h)

    # 4. surcos
    grooves, prof = detect_grooves(rect_gray, rect_depth, near, P.n_grooves_expected, P.groove_min_dist_frac,
                                   P.groove_prominence, P.groove_edge_margin_frac, P.w_intensity)
    if dividers:
        assign_zones(grooves, P.rect_w, dividers)
    track_grooves(rect_gray, rect_depth, grooves, w_intensity=P.w_intensity)
    set_rib_columns(grooves, P.rect_w)
    if len(grooves) == 0:
        raise RuntimeError("no se detecta ningún surco longitudinal")
    if len(grooves) != P.n_grooves_expected:
        warnings.append(f"se detectan {len(grooves)} surcos (esperados {P.n_grooves_expected})")
    if len(grooves) < 3:
        review.append("menos de 3 surcos: no hay zona centro fiable")
    zcols = zone_columns(grooves, P.rect_w, dividers)

    # 1b. Roboflow por zona
    rf_state = None
    if rf_global is not None:
        t = time.perf_counter()
        rf_state = RF.state(img, _zone_crops(img, rect, zcols, near_from))
        T["roboflow_zones"] = time.perf_counter() - t

    # 4b. TWI
    band_rows = _band_to_rect_rows(band, rect)
    # sin banda de la máscara: solo la zona útil (arriba los surcos se ven en ángulo rasante)
    search = band_rows or (int(P.twi_search_from * P.rect_h), P.rect_h)
    twis = [find_twi(rect_depth, rect_gray, g, search, P.twi_search_px, P.twi_min_prominence_sigma, P.twi_len_px)
            for g in grooves]
    # consenso: los TWI de los distintos surcos están en la misma posición de la banda
    ys_found = [t_["y_rect"] for t_ in twis if t_["found"]]
    if len(ys_found) >= 2:
        if len(ys_found) >= 3:
            y_med = float(np.median(ys_found))
        else:  # con 2, manda el más prominente
            y_med = float(max((t_ for t_ in twis if t_["found"]), key=lambda t_: t_["sigma"])["y_rect"])
        tol = P.twi_consensus_px
        for i, (g, t_) in enumerate(zip(grooves, twis)):
            if not t_["found"] or abs(t_["y_rect"] - y_med) > tol:
                rng = (max(search[0], int(y_med - tol)), min(search[1], int(y_med + tol)))
                t2 = find_twi(rect_depth, rect_gray, g, rng, P.twi_search_px, P.twi_min_prominence_sigma * 0.8,
                              P.twi_len_px)
                t2["consensus_retry"] = True
                if t_["found"]:
                    warnings.append(f"TWI del surco {g.idx} descartado en y={t_['y_rect']} (fuera de consenso "
                                    f"y≈{y_med:.0f}; suciedad o piedra en el surco)")
                twis[i] = t2
    found = [t_ for t_ in twis if t_["found"]]

    # 5. escala con el TWI
    scales: dict[int, float] = {}
    local_mm: dict[int, float] = {}
    twi_rows: dict[int, tuple[int, int]] = {}
    for g, tw in zip(grooves, twis):
        if not tw["found"]:
            continue
        a = C.TWI_HEIGHT_MM / tw["delta"]
        scales[g.idx] = a
        y = tw["y_rect"]
        half = int(max(4, tw["length_px"]))
        twi_rows[g.idx] = (y - half, y + half)
        rows = (max(0, y - P.twi_search_px), min(P.rect_h, y + P.twi_search_px))
        d_rib = rib_value(rect_depth, g, rows, P.rib_patch)
        tw["d_rib"] = d_rib
        tw["a"] = a
        local_mm[g.idx] = tw["local_depth_mm"] = float(a * (d_rib - tw["d_bottom"]))
    a_mean, scale_cv = combine_scales(list(scales.values()))
    method = "twi_scale" if scales else None

    # puerta de validez: ¿Depth Anything resuelve los surcos? (nervio más cerca que el fondo)
    rel0 = build_grid(rect_depth, grooves, {g.idx: 1.0 for g in grooves}, twi_rows, P.grid_rows, P.grid_cols, 0,
                      P.rib_patch)
    rr = rel0["relief_rel"][rel0["row_centers"] >= near_from]
    relief_sign_ok = float(np.mean(rr[np.isfinite(rr)] > 0)) if np.isfinite(rr).any() else 0.0
    if relief_sign_ok < 0.7:
        warnings.append(f"el relieve nervio-fondo de Depth Anything tiene el signo esperado solo en el "
                        f"{relief_sign_ok:.0%} de las filas: la profundidad monocular no resuelve bien los surcos")
    if scales and relief_sign_ok < P.relief_min_ok:
        review.append(f"Depth Anything no resuelve los surcos (relieve válido en {relief_sign_ok:.0%} de las filas "
                      f"< {P.relief_min_ok:.0%}): escala del TWI descartada")
        scales, local_mm, twi_rows = {}, {}, {}
        a_mean, scale_cv, method = None, None, None
        for t_ in twis:
            t_["found"] = False
        found = []

    rough = RF.rough_mm(rf_state)
    if not scales and not any("escala del TWI descartada" in r for r in review):
        review.append("no se detecta ningún TWI: sin escala en mm")
    if scale_cv is not None and scale_cv > P.scale_cv_max:
        warnings.append(f"la escala del TWI varía mucho entre surcos (CV={scale_cv:.0%} > {P.scale_cv_max:.0%})")
    for g in grooves:
        if g.idx not in scales and a_mean is not None:
            scales[g.idx] = a_mean  # propagación

    # 6. rejilla
    anchor_note = None
    if a_mean is None:
        # sin TWI: forma relativa del desgaste anclada a la estimación grosera de Roboflow (si la hay)
        med = np.nanmedian(rel0["per_groove_mm"][rel0["row_centers"] >= near_from])
        if rough is not None and np.isfinite(med) and med > 0:
            k = rough / med
            method = "rf_fallback"
            anchor_note = f"mapa relativo anclado a la estimación de Roboflow ({rough} mm)"
        else:
            k = None
            method = "none"
        scales = {g.idx: (k if k is not None else np.nan) for g in grooves}
    anchor = [t_["y_rect"] for t_ in found]
    G = build_grid(rect_depth, grooves, scales, twi_rows, P.grid_rows, P.grid_cols, P.smooth_sigma, P.rib_patch,
                   row_normalize=P.row_normalize and bool(anchor), anchor_rows=anchor)
    # versión literal (sin normalizar por fila) para comparar en el notebook
    G_global = build_grid(rect_depth, grooves, scales, twi_rows, P.grid_rows, P.grid_cols, P.smooth_sigma,
                          P.rib_patch) if G["row_normalized"] else G
    gain_ratio = 1.0
    if G["row_normalized"]:
        gain = G["row_gain"][G["row_centers"] >= near_from]
        gain = gain[np.isfinite(gain)]
        gain_ratio = float(gain.max() / max(gain.min(), 1e-9)) if gain.size else 1.0
        if gain_ratio > 2:
            warnings.append(f"el relieve de Depth Anything cambia x{gain.max() / gain.min():.1f} entre filas cercanas "
                            "(resolución/ángulo, no desgaste): mapa normalizado por fila en las filas del TWI")
    grid = G["grid_mm"]
    depth_by_zone = zone_values(grid, G["col_centers"], G["row_centers"], zcols, near_from) \
        if method in ("twi_scale", "rf_fallback") else {z: None for z in ZONES}
    if method == "rf_fallback":  # la escala no es medida: se usa el valor grosero en todas las zonas
        depth_by_zone = {z: (round(v, 2) if v is not None else rough) for z, v in depth_by_zone.items()}
    if method == "none":
        depth_by_zone = {z: None for z in ZONES}
    lo, hi = P.mm_plausible
    bad = [z for z, v in depth_by_zone.items() if v is not None and not (lo <= v <= hi)]
    if bad:  # nunca se publica un valor imposible
        review.append(f"profundidad fuera de rango plausible ({lo}-{hi} mm) en {', '.join(bad)}: no se publica")
        depth_by_zone = {z: (None if z in bad else v) for z, v in depth_by_zone.items()}

    # fiabilidad -----------------------------------------------------------
    near_rows = G["row_centers"] >= near_from
    pg = G["per_groove_mm"][near_rows]
    row_std = float(np.nanmedian(np.nanstd(pg, 0))) if np.isfinite(pg).any() else np.nan
    vals = [v for v in depth_by_zone.values() if v is not None]
    D = float(np.mean(vals)) if vals else None
    if method == "twi_scale":
        u2 = 0.25 ** 2 + (row_std if np.isfinite(row_std) else 1.0) ** 2
        u2 += ((scale_cv or 0) * (D or 0)) ** 2 if len(found) > 1 else (0.25 * (D or 0)) ** 2
        uncertainty = float(np.sqrt(u2))
        conf = np.exp(-uncertainty / 1.5) * (0.5 + 0.5 * len(found) / max(1, len(grooves))) * (0.5 + 0.5 * relief_sign_ok)
        if len(found) == 1:
            warnings.append("solo 1 TWI detectado: la escala no se puede validar entre surcos")
    elif method == "rf_fallback":
        uncertainty, conf = 2.0, 0.2
    else:
        uncertainty, conf = None, 0.0
    if bad:
        conf *= 0.3
    if scale_cv is not None and scale_cv > P.scale_cv_max:
        conf *= 0.6
    # el relieve monocular no es métrico: cuanto más cambia entre filas cercanas, menos fiable
    conf /= 1 + 0.15 * max(0.0, gain_ratio - 1)

    # coherencia con Roboflow
    # (se compara el mínimo, que es el que decide el estado, no la media)
    if rf_state and vals and method == "twi_scale":
        cls = rf_state["global"]["class"]
        rf_conf = float(rf_state["global"].get("confidence") or 0)
        Dmin = float(min(vals))
        if (Dmin > C.PLAN_MM and cls == "BALD_Tyres") or (Dmin <= C.CHANGE_MM and cls == "NORMAL_Tyres"):
            review.append(f"incoherencia: mínimo {Dmin:.1f} mm frente a Roboflow {cls} (conf {rf_conf:.2f})")
            conf *= 0.5 if rf_conf >= 0.7 else 0.75
            if rf_conf < 0.7:
                warnings.append(f"Roboflow con confianza moderada ({rf_conf:.2f}): la incoherencia pesa menos")

    # 7. diagnóstico
    row_profile = np.nanmean(grid, 1)[near_rows].tolist() if method != "none" else []
    irregular_ok = method == "twi_scale" and not G["row_normalized"]
    if method == "twi_scale" and G["row_normalized"]:
        warnings.append("desgaste irregular a lo largo de la banda NO evaluable con una foto (mapa normalizado por fila)")
    diag = diagnose(depth_by_zone, row_profile if irregular_ok else None, markers,
                    P.wear_diff_mm, P.row_diff_mm)
    if not diag["tire_type"]["known"] and any(p.startswith("desgaste_lateral") for p in diag["wear_pattern"]):
        warnings.append("tipo de dibujo desconocido (no se ha leído OUTSIDE/INSIDE ni ROTATION)")
    status = status_for(min(vals)) if vals else None
    if conf < 0.4 and method == "twi_scale":
        review.append(f"confianza baja ({conf:.2f})")

    result: dict[str, Any] = {
        "photo_id": photo_id, "tire_position": tire_position,
        "depth_mm": depth_by_zone, "status": status,
        "uncertainty_mm": None if uncertainty is None else round(uncertainty, 2),
        "confidence": round(float(conf), 2), "method": method,
        "twi_detected": len(found), "scale_cv": None if scale_cv is None else round(scale_cv, 3),
        "rf_state": None if rf_state is None else {"global": rf_state["global"], "by_zone": rf_state.get("by_zone")},
        "wear_pattern": diag["wear_pattern"], "recommendations": diag["recommendations"],
        "needs_review": bool(review), "reason": "; ".join(review) or None,
        "warnings": warnings + ([anchor_note] if anchor_note else []),
        "artifacts": {}, "model_version": C.MODEL_VERSION,
        "details": {
            "geometry_source": geometry_source, "n_grooves": len(grooves),
            "grooves": [dict(g.to_json(), scale_a=scales.get(g.idx), twi=_twi_json(tw))
                        for g, tw in zip(grooves, twis)],
            "local_depth_at_twi_mm": {str(k): round(v, 2) for k, v in local_mm.items()},
            "row_std_mm": None if not np.isfinite(row_std) else round(row_std, 2),
            "relief_sign_ok": round(relief_sign_ok, 2), "tire_type": diag["tire_type"],
            "row_normalized": G["row_normalized"], "row_gain_ratio": round(gain_ratio, 2),
            "depth_mm_without_row_normalization": zone_values(G_global["grid_mm"], G["col_centers"], G["row_centers"],
                                                              zcols, near_from) if method == "twi_scale" else None,
            "depth_input_size": P.depth_input_size, "timings_s": {k: round(v, 3) for k, v in T.items()},
        },
    }
    debug = dict(img=img, depth=depth, tire_mask=tire_mask, rect=rect, rect_bgr=rect_bgr, rect_gray=rect_gray,
                 rect_depth=rect_depth, profiles=prof, grooves=grooves, twis=twis, grid=G, grid_global=G_global,
                 zone_cols=zcols,
                 near_from=near_from, params=P, rf_raw=rf_state)

    # calibración opcional (solo si existe un modelo activo que mejora el baseline)
    try:
        from .calib.train import apply_calibration

        cal = apply_calibration(result, debug)
        if cal:
            result["depth_mm_uncalibrated"] = result["depth_mm"]
            result["depth_mm"] = cal["depth_mm"]
            result["model_version"] = cal["model_version"]
            vals = [v for v in cal["depth_mm"].values() if v is not None]
            result["status"] = status_for(min(vals)) if vals else result["status"]
            d2 = diagnose(result["depth_mm"], None, markers, P.wear_diff_mm, P.row_diff_mm)
            result["wear_pattern"], result["recommendations"] = d2["wear_pattern"], d2["recommendations"]
    except Exception as e:  # la calibración nunca rompe el análisis
        log.debug("calibración no aplicada: %s", e)

    # 6b. artefactos
    if save:
        out = Path(out_dir) if out_dir else C.RESULTS_DIR / photo_id
        out.mkdir(parents=True, exist_ok=True)
        result["artifacts"] = save_artifacts(out, result, debug)
    T["total"] = time.perf_counter() - t_all
    result["details"]["timings_s"]["total"] = round(T["total"], 3)
    if save:
        render.save_json(result, Path(out) / "result.json")
    return result, debug


def _twi_json(tw):
    if not tw["found"]:
        return {"found": False}
    keys = ("y_rect", "sigma", "depth_sigma", "intensity_sigma", "delta", "length_px", "a", "local_depth_mm")
    return {"found": True, **{k: (round(float(tw[k]), 4) if tw.get(k) is not None else None) for k in keys}}


def zone_label_points(debug) -> dict:
    rect, zc, nf = debug["rect"], debug["zone_cols"], debug["near_from"]
    out = {}
    for z, (x0, x1) in zc.items():
        out[z] = rect.rect_to_img([[0.5 * (x0 + x1), 0.5 * (nf + rect.H)]])[0]
    return out


def save_artifacts(out: Path, result: dict, debug: dict) -> dict:
    G, rect, img = debug["grid"], debug["rect"], debug["img"]
    grid = G["grid_mm"]
    pts = zone_label_points(debug)
    labels = {ZONE_LABEL[z]: (pts[z], result["depth_mm"].get(z)) for z in ZONES}
    st = result["status"] or "sin medida"
    head = f"{result['tire_position'] or ''} {st.upper()} | conf {result['confidence']:.2f}"
    if result["needs_review"]:
        head += " | REVISAR"
    files = {}
    if result["method"] != "none":
        cv2.imwrite(str(out / "overlay.png"), project.overlay(img, grid, rect, debug["params"].overlay_alpha, labels,
                                                              status_text=head, near_from=debug["near_from"]))
        cv2.imwrite(str(out / "heatmap_rectified.png"),
                    render.heatmap_rectified(grid, debug["rect_bgr"], debug["grooves"], debug["near_from"]))
        render.save_json(render.heatmap3d_json(grid, G["row_centers"], G["col_centers"], (rect.W, rect.H),
                                               debug["zone_cols"], result["depth_mm"]), out / "heatmap3d.json")
        files.update(overlay=out / "overlay.png", heatmap=out / "heatmap_rectified.png", heatmap3d=out / "heatmap3d.json")
    grid_json = {
        "units": "mm" if result["method"] == "twi_scale" else ("mm_aprox" if result["method"] == "rf_fallback" else "none"),
        "grid_mm": np.where(np.isfinite(grid), np.round(grid, 2), None).tolist(),
        "row_centers_rect": G["row_centers"].tolist(), "col_centers_rect": G["col_centers"].tolist(),
        "per_groove_mm": np.where(np.isfinite(G["per_groove_mm"]), np.round(G["per_groove_mm"], 2), None).tolist(),
        "zone_cols_rect": debug["zone_cols"], "near_from_rect": debug["near_from"],
        "homography": rect.to_json(),
        "grooves_px": [{"idx": g.idx, "zone": g.zone,
                        "polyline_px": np.round(rect.rect_to_img(np.stack(
                            [g.xs_by_row[::20], np.arange(0, rect.H, 20)], 1)), 1).tolist()}
                       for g in debug["grooves"]],
    }
    render.save_json(grid_json, out / "grid.json")
    files["grid"] = out / "grid.json"
    cv2.imwrite(str(out / "quad_overlay.png"), project.quad_overlay(img, rect, debug["grooves"]))
    cv2.imwrite(str(out / "rect.png"), debug["rect_bgr"])
    np.save(out / "depth_rect.npy", debug["rect_depth"].astype(np.float32))
    files["quad_overlay"] = out / "quad_overlay.png"
    return {k: _rel(v) for k, v in files.items()}


def analyze_safe(img_or_path, **kw) -> dict:
    photo_id = kw.get("photo_id") or "local"
    try:
        img = img_or_path
        if isinstance(img_or_path, (str, Path)):
            img = cv2.imread(str(img_or_path))
            if img is None:
                raise FileNotFoundError(f"no se puede leer la imagen {img_or_path}")
        res, _ = analyze(img, **kw)
        return res
    except Exception as e:
        log.exception("análisis fallido")
        return {"photo_id": photo_id, "tire_position": kw.get("tire_position"),
                "depth_mm": {z: None for z in ZONES}, "status": None, "uncertainty_mm": None,
                "confidence": 0.0, "method": "error", "twi_detected": 0, "scale_cv": None, "rf_state": None,
                "wear_pattern": [], "recommendations": [], "needs_review": True,
                "reason": f"error: {type(e).__name__}: {e}", "warnings": [], "artifacts": {},
                "model_version": C.MODEL_VERSION, "details": {"traceback": traceback.format_exc(limit=3)}}
