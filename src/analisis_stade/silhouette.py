"""Profundidad del dibujo por la silueta superior (método clásico, sin modelos).

Con la rueda de pie y la foto frontal, el borde superior de la banda se ve de perfil contra el
fondo. En ese borde la línea de visión es tangente a la rueda y va a lo largo de las ranuras
longitudinales, así que cada ranura aparece como una muesca en la silueta y la altura de la muesca
es la profundidad real de la ranura (sin escorzo).

    foto ─► localización: borde superior (gradiente vertical) + ancho de la rueda (croma Lab)
         ─► recorte de la parte superior (×4)
         ─► máscara binaria: umbral por columna a medio camino entre fondo y goma
         ─► borde superior por columna (subpíxel) ─► línea base robusta de la corona
         ─► residuo = muescas ─► find_peaks ─► profundidad en px
         ─► escala mm/px = ancho de sección (mm) / ancho de la rueda (px)
         ─► mínimo legal (1,6 mm en ranuras principales) ─► JSON

Uso:
    python -m src.analisis_stade.silhouette --image foto.jpg [--section-width 205] [--out r.json] \
        [--debug d.png] [--crop c.png]
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import find_peaks

from .config import CHANGE_MM, LEGAL_MIN_MM, NEW_TIRE_MM, PLAN_MM, status_for

LEGAL_REF = {
    "min_mm": LEGAL_MIN_MM,
    "where": "ranuras principales, 3/4 centrales de la banda (turismos M1, N1, O1, O2)",
    "norma": "Reglamento General de Vehículos, anexo VII (RD 2822/1998) · Directiva 89/459/CEE",
    "recomendado_mm": 3.0,
}


@dataclass
class SilParams:
    section_width_mm: float = 205.0   # de la medida del flanco (p. ej. 205/55 R16); define la escala
    chroma_max: float = 5.5           # croma Lab máxima de la goma (negra/gris neutro)
    min_format_score: float = 0.7     # rueda de pie y frontal: ancho regular de arriba abajo
    edge_sys_px: float = 0.5          # incertidumbre sistemática de la definición del borde (px)
    min_groove_px: float = 9.0        # muesca más estrecha (px) → la borrosidad la hace menos profunda
    width_rows: tuple = (0.10, 0.25)  # filas (fracción de H bajo el borde) donde se mide el ancho
    crop_above_frac: float = 0.06     # recorte: por encima del borde (fracción del ancho de la rueda)
    crop_below_frac: float = 0.08     # recorte: por debajo del borde
    upscale: int = 4                  # reescalado del recorte para el borde subpíxel
    min_contrast: float = 30.0        # diferencia fondo-goma mínima (niveles de gris) para fiarse
    min_depth_px: float = 1.0         # en px de la imagen original
    crown_drop_frac: float = 0.06     # la corona acaba donde el borde baja más que esto (× ancho)
    min_groove_gap_mm: float = 18.0   # dos muescas más cercanas son la misma ranura (labio del nervio)
    groove_width_mm: tuple = (3.5, 20.0)   # ancho de la muesca a media altura
    central_frac: float = 0.75        # zona legal: 3/4 centrales de la banda


# ---------------------------------------------------------------------------------------------
def _run_through(row: np.ndarray, xc: int) -> tuple[int, int] | None:
    """Tramo contiguo de True que contiene la columna xc."""
    if not row[xc]:
        return None
    nz = np.flatnonzero(~row)
    left = nz[nz < xc]
    right = nz[nz > xc]
    return (int(left[-1]) + 1 if left.size else 0, int(right[0]) - 1 if right.size else len(row) - 1)


def _locate(img: np.ndarray, p: SilParams) -> tuple[int, int, int, int]:
    """Borde superior aproximado (fila) y extremos x de la rueda, en px de la imagen.

    - Borde: mayor salto claro→oscuro al bajar por las columnas centrales (fondo detrás de la corona).
    - Ancho: la goma es casi acromática (croma Lab baja); se toma el tramo contiguo que pasa por el
      centro en varias filas y la mediana, para no sumar objetos del fondo.
    """
    H, W = img.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (0, 0), 3).astype(np.float32)
    xc = W // 2
    band = gray[: int(0.7 * H), xc - W // 12: xc + W // 12]
    prof = band.mean(axis=1)
    step = 6
    jump = prof[:-step] - prof[step:]                # positivo = se oscurece al bajar
    y_top = int(np.argmax(jump)) + step // 2

    lab = cv2.cvtColor(cv2.GaussianBlur(img, (0, 0), 5), cv2.COLOR_BGR2LAB).astype(np.float32)
    chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
    neutral = median_filter(chroma, size=(1, 9)) <= p.chroma_max
    runs = []
    for y in np.linspace(y_top + p.width_rows[0] * H, y_top + p.width_rows[1] * H, 15).astype(int):
        if y >= H:
            break
        rr = _run_through(neutral[y], xc)
        if rr:
            runs.append(rr)
    if not runs:
        raise ValueError("no se encuentra la rueda (croma)")
    x_l = int(np.median([r[0] for r in runs]))
    x_r = int(np.median([r[1] for r in runs]))
    # control de formato: en la foto frontal la goma ocupa el centro con un ancho regular hasta abajo
    # (rueda de lado → agujero en el centro; foto del flanco → ancho irregular)
    w0 = x_r - x_l
    ws = []
    for y in np.linspace(y_top + 0.05 * H, 0.9 * H, 40).astype(int):
        rr = _run_through(neutral[min(y, H - 1)], xc)
        ws.append(0 if rr is None else rr[1] - rr[0])
    score = float(np.mean(np.abs(np.array(ws) - w0) < 0.25 * w0))
    return y_top, x_l, x_r, len(runs), score


def _mask_edge_pass(g: np.ndarray, thr: np.ndarray, bg: np.ndarray, up: int):
    """Máscara (g < umbral de su columna), limpieza y borde superior subpíxel."""
    h, w = g.shape
    mask = (g < thr[None, :]).astype(np.uint8)
    # limpieza: quita islas del fondo y se queda con la goma (componente mayor)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((up, up), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask)
    if n > 1:
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        mask = (lab == keep).astype(np.uint8)

    edge = np.full(w, np.nan)
    local = np.full(w, np.nan)        # contraste en el propio borde: fondo − goma justo debajo
    for x in range(w):
        col = np.flatnonzero(mask[:, x])
        if col.size == 0:
            continue
        y = int(col[0])
        if y == 0:
            continue
        a, b = g[y - 1, x] - thr[x], g[y, x] - thr[x]   # cruce del umbral entre y-1 (fondo) e y (goma)
        frac = a / (a - b) if a != b else 0.5
        edge[x] = (y - 1) + float(np.clip(frac, 0, 1)) + 0.5
        under = g[y + up // 2: y + 2 * up, x]
        if under.size:
            local[x] = bg[x] - float(np.median(under))
    return mask, edge, local


def _binary_mask_and_edge(cg: np.ndarray, y_guess: int, up: int):
    """Máscara binaria de la goma en el recorte y borde superior subpíxel por columna.

    Umbral por columna = punto medio entre el fondo (encima del borde) y la goma (debajo), así el
    fondo puede cambiar a lo ancho (hormigón, marco, cristal). Dos pasadas: la 1.ª toma la goma en
    una franja fija y da un borde aproximado; la 2.ª mide la goma justo bajo ese borde (en los lados
    de la corona, que bajan, la franja fija todavía es fondo y desplazaría el umbral).
    """
    h, w = cg.shape
    g = cv2.GaussianBlur(cg.astype(np.float32), (0, 0), 0.8 * up)
    bg = median_filter(np.median(g[: max(4, y_guess - 4 * up)], axis=0), size=15 * up)
    fg = median_filter(np.percentile(g[min(h - 4, y_guess + 6 * up):], 25, axis=0), size=15 * up)
    mask, edge, local = _mask_edge_pass(g, (bg + fg) / 2, bg, up)

    e = np.where(np.isfinite(edge), edge, np.nanmedian(edge))
    e = median_filter(e, size=15 * up).astype(int)            # borde sin muescas (aprox.)
    fg2 = np.array([np.median(g[min(h - 2, e[x] + 2 * up): min(h - 1, e[x] + 8 * up) + 1, x])
                    for x in range(w)])
    fg2 = median_filter(fg2, size=15 * up)
    mask, edge, local = _mask_edge_pass(g, (bg + fg2) / 2, bg, up)
    return mask, _refine_gradient(g, edge, up), local


def _refine_gradient(g: np.ndarray, edge: np.ndarray, up: int, win: float = 1.5) -> np.ndarray:
    """Lleva el borde al máximo del salto claro→oscuro (vértice de parábola) cerca del borde del umbral.

    El máximo del gradiente no depende de los niveles estimados de fondo y goma.
    """
    h, w = g.shape
    gy = np.zeros_like(g)
    gy[1:-1] = (g[:-2] - g[2:]) / 2                         # positivo = se oscurece al bajar
    out = edge.copy()
    r = int(round(win * up))
    for x in np.flatnonzero(np.isfinite(edge)):
        y0 = int(edge[x])
        a, b = max(1, y0 - r), min(h - 2, y0 + r)
        seg = gy[a:b + 1, x]
        if seg.size < 3:
            continue
        k = int(np.argmax(seg))
        if 0 < k < seg.size - 1:
            den = seg[k - 1] - 2 * seg[k] + seg[k + 1]
            off = 0.5 * (seg[k - 1] - seg[k + 1]) / den if den < 0 else 0.0
            out[x] = a + k + float(np.clip(off, -0.5, 0.5)) + 0.5
    return out


def _robust_baseline(x: np.ndarray, y: np.ndarray, deg: int = 4, iters: int = 10) -> np.ndarray:
    """Curva de la corona: ajuste polinómico que ignora las muescas (residuo positivo = hacia abajo)."""
    ok = np.isfinite(y)
    xs = (x - x.mean()) / (x.std() + 1e-9)
    w = ok.astype(float)
    c = None
    for _ in range(iters):
        c = np.polyfit(xs[ok & (w > 0)], y[ok & (w > 0)], deg, w=w[ok & (w > 0)])
        r = y - np.polyval(c, xs)
        s = 1.4826 * np.median(np.abs(r[ok & (w > 0)])) + 1e-6
        w = np.where(r > 1.5 * s, 0.0, np.clip(1 - (r / (4 * s)) ** 2, 0, 1) ** 2) * ok
    return np.polyval(c, xs)


# ---------------------------------------------------------------------------------------------
def analyze(image_path: str | Path, p: SilParams | None = None, debug_path: str | Path | None = None,
            crop_path: str | Path | None = None, trace: dict | None = None) -> dict:
    """Analiza una foto. Si se pasa `trace` (dict), se rellena con los pasos intermedios (notebook)."""
    p = p or SilParams()
    img = cv2.imread(str(image_path))
    if img is None:
        raise FileNotFoundError(image_path)
    H, W = img.shape[:2]

    y_top, x_l, x_r, n_rows, fmt = _locate(img, p)
    if fmt < p.min_format_score:
        raise ValueError(f"la foto no tiene el formato esperado (rueda de pie, foto frontal de la banda): "
                         f"format_score={fmt:.2f} < {p.min_format_score}")
    tire_w_px = float(x_r - x_l + 1)
    mm_per_px = p.section_width_mm / tire_w_px

    # 1) recorte de la parte superior (solo la silueta de la corona)
    cy0 = max(0, y_top - int(p.crop_above_frac * tire_w_px))
    cy1 = min(H, y_top + int(p.crop_below_frac * tire_w_px))
    cx0, cx1 = max(0, x_l), min(W, x_r + 1)
    crop = img[cy0:cy1, cx0:cx1]
    up = p.upscale
    crop_up = cv2.resize(crop, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
    cg = cv2.cvtColor(crop_up, cv2.COLOR_BGR2GRAY)
    if crop_path:
        cv2.imwrite(str(crop_path), crop_up)

    # 2-3) máscara binaria + borde superior
    cmask, edge, contrast = _binary_mask_and_edge(cg, (y_top - cy0) * up, up)
    xs = np.arange(cg.shape[1], dtype=float)

    # solo la corona: columnas con buen contraste fondo/goma y borde cerca de la parte más alta
    # (fuera quedan los hombros redondeados y los tramos con fondo oscuro detrás)
    e_med = median_filter(np.where(np.isfinite(edge), edge, np.nanmax(edge)), size=9 * up)
    con_s = median_filter(np.nan_to_num(contrast), size=9 * up)
    valid = np.isfinite(edge) & (con_s >= p.min_contrast)
    if not valid.any():
        raise ValueError("sin contraste entre la silueta y el fondo")
    top_y = float(np.min(e_med[valid]))
    crown = valid & (e_med < top_y + p.crown_drop_frac * tire_w_px * up)
    gap = int(15 / mm_per_px * up)                          # tolera huecos de hasta 15 mm (ranuras)
    crown = cv2.morphologyEx(crown.astype(np.uint8).reshape(1, -1), cv2.MORPH_CLOSE,
                             np.ones((1, gap), np.uint8)).ravel() > 0
    n, lab, stats, _ = cv2.connectedComponentsWithStats(crown.astype(np.uint8).reshape(1, -1))
    if n <= 1:
        raise ValueError("no se aísla la corona en el recorte")
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_WIDTH]))
    c_lo = int(stats[k, cv2.CC_STAT_LEFT])
    c_hi = c_lo + int(stats[k, cv2.CC_STAT_WIDTH]) - 1
    if c_hi - c_lo < 20 * up:
        raise ValueError("corona demasiado estrecha en el recorte")
    sel = np.zeros_like(crown)
    sel[c_lo:c_hi + 1] = True
    sel &= np.isfinite(edge)

    base = _robust_baseline(xs[sel], edge[sel])
    r = np.zeros_like(xs)
    r[sel] = (edge[sel] - base) / up                        # px de la imagen original
    r_s = cv2.GaussianBlur(r.reshape(1, -1).astype(np.float32), (0, 0), 0.75 * up).ravel()
    flat = r_s[sel][r_s[sel] < np.percentile(r_s[sel], 70)]
    noise_px = float(1.4826 * np.median(np.abs(flat - np.median(flat)))) if flat.size else 0.5

    # 4) muescas = ranuras
    wmin = p.groove_width_mm[0] / mm_per_px * up
    wmax = p.groove_width_mm[1] / mm_per_px * up
    pk, props = find_peaks(r_s, height=max(p.min_depth_px, 4 * noise_px), width=(wmin, wmax),
                           distance=max(2 * wmin, p.min_groove_gap_mm / mm_per_px * up), prominence=p.min_depth_px, rel_height=0.5)

    crown_w = c_hi - c_lo
    c_center = (c_lo + c_hi) / 2
    grooves = []
    for i, x in enumerate(pk):
        lw, rw = int(props["left_ips"][i]), int(props["right_ips"][i]) + 1
        core = r[lw:rw]
        depth_px = float(np.median(core)) if core.size else float(r_s[x])
        con = float(np.nanmedian(contrast[lw:rw]))
        depth_mm = depth_px * mm_per_px
        width_px = float(props["widths"][i]) / up
        # borde (ruido + sistemático) y escala ±6 %; las muescas estrechas en px se subestiman
        unc = float(np.sqrt(max(noise_px, 0.35) ** 2 + p.edge_sys_px ** 2 + (0.06 * depth_px) ** 2) * mm_per_px)
        if width_px < p.min_groove_px:
            unc *= 1.5
        central = abs(x - c_center) <= p.central_frac * crown_w / 2
        grooves.append({
            "id": len(grooves) + 1,
            "x_px": round(cx0 + x / up, 1),
            "pos_frac": round((x - c_lo) / max(crown_w, 1), 3),
            "width_mm": round(width_px * mm_per_px, 1),
            "width_px": round(width_px, 1),
            "depth_px": round(depth_px, 2),
            "depth_mm": round(depth_mm, 2),
            "uncertainty_mm": round(unc, 2),
            "contrast": round(con, 1),
            "reliable": bool(con >= p.min_contrast),
            "main_groove_zone": bool(central),
            "status": status_for(depth_mm),
        })

    # 5) clasificación legal: ranuras principales fiables en los 3/4 centrales
    legal = [g for g in grooves if g["main_groove_zone"] and g["reliable"]] or \
            [g for g in grooves if g["main_groove_zone"]] or grooves
    warnings = []
    if not grooves:
        warnings.append("no se detectan muescas en la silueta: revisar encuadre o fondo")
    if any(not g["reliable"] for g in grooves):
        warnings.append("hay ranuras con poco contraste con el fondo")
    if p.section_width_mm == SilParams.section_width_mm:
        warnings.append("ancho de sección por defecto (205 mm): pasar la medida del flanco para afinar la escala")
    warnings.append("escala por ancho de sección: error típico ±5-10 %; validar con profundímetro")
    low_res = any(g["width_px"] < p.min_groove_px for g in legal)
    if low_res:
        warnings.append(f"resolución baja: ranuras de menos de {p.min_groove_px:.0f} px de ancho; "
                        "la profundidad tiende a subestimarse (acercar la cámara o más resolución)")

    if legal:
        depths = [g["depth_mm"] for g in legal]
        dmin, dmean = min(depths), float(np.mean(depths))
        unc = max(g["uncertainty_mm"] for g in legal)
        status = status_for(dmin)
        cumple = dmin >= LEGAL_MIN_MM
        if abs(dmin - LEGAL_MIN_MM) <= unc:          # el intervalo cruza 1,6 mm
            veredicto = "DUDOSO"
        else:
            veredicto = "CUMPLE" if cumple else "NO_CUMPLE"
        vida = float(np.clip((dmin - LEGAL_MIN_MM) / (NEW_TIRE_MM - LEGAL_MIN_MM), 0, 1))
        spread = max(depths) - min(depths)
        frac_rel = float(np.mean([g["reliable"] for g in legal]))
        snr = min(1.0, (dmin / mm_per_px) / (6 * max(noise_px, 0.2)))
        n_ok = min(1.0, len(legal) / 3)
        confidence = round(0.4 * frac_rel + 0.4 * snr + 0.2 * n_ok, 2)
        if low_res:
            confidence = round(confidence * 0.7, 2)
    else:
        dmin = dmean = unc = spread = vida = None
        status, cumple, veredicto, confidence = None, None, "SIN_MEDIDA", 0.0

    calidad = {None: None, "ilegal": "MUY_MALA", "cambiar": "MALA", "planificar": "REGULAR",
               "correcto": "BUENA"}[status]
    out = {
        "image": str(image_path),
        "method": "silhouette_profile",
        "classification": {
            "legal_status": veredicto,              # CUMPLE / NO_CUMPLE / DUDOSO / SIN_MEDIDA
            "meets_legal_minimum": cumple,
            "status": status,                       # ilegal / cambiar / planificar / correcto
            "quality": calidad,                     # MUY_MALA / MALA / REGULAR / BUENA
            "remaining_life_pct": None if vida is None else round(100 * vida, 1),
            "needs_review": bool(low_res or veredicto in ("DUDOSO", "SIN_MEDIDA") or confidence < 0.5
                                 or (dmin is not None and abs(dmin - LEGAL_MIN_MM) <= 2 * unc)),
        },
        "depth_mm": {
            "min": None if dmin is None else round(dmin, 2),
            "mean": None if dmean is None else round(dmean, 2),
            "uncertainty": None if unc is None else round(unc, 2),
            "spread_between_grooves": None if spread is None else round(spread, 2),
        },
        "confidence": confidence,
        "thresholds_mm": {"legal_min": LEGAL_MIN_MM, "change": CHANGE_MM, "plan": PLAN_MM,
                          "new_tire": NEW_TIRE_MM},
        "legal_reference": LEGAL_REF,
        "grooves": grooves,
        "format_score": round(fmt, 2),
        "scale": {"mm_per_px": round(mm_per_px, 4), "tire_width_px": tire_w_px,
                  "section_width_mm": p.section_width_mm, "width_rows_used": n_rows},
        "crop_px": {"x0": cx0, "y0": cy0, "x1": cx1, "y1": cy1, "upscale": up},
        "edge_noise_px": round(noise_px, 3),
        "warnings": warnings,
    }

    if debug_path:
        _render_debug(crop_up, cmask, edge, base, sel, xs, r_s, pk, grooves, debug_path)
    if trace is not None:
        trace.update(img=img, y_top=y_top, x_l=x_l, x_r=x_r, crop_up=crop_up, mask=cmask, edge=edge,
                     contrast=contrast, sel=sel, crown=(c_lo, c_hi), baseline=base, resid=r, resid_s=r_s,
                     peaks=pk, peak_props=props, noise_px=noise_px, mm_per_px=mm_per_px, up=up)
    return out


def _render_debug(crop_up, cmask, edge, base, sel, xs, r_s, pk, grooves, path):
    vis = crop_up.copy()
    tint = np.zeros_like(vis)
    tint[cmask > 0] = (0, 140, 0)
    vis = cv2.addWeighted(vis, 1.0, tint, 0.35, 0)
    for x, yb in zip(xs[sel].astype(int), base):
        cv2.circle(vis, (int(x), int(round(yb))), 1, (255, 200, 0), -1)
    for x in range(len(edge)):
        if np.isfinite(edge[x]):
            cv2.circle(vis, (x, int(round(edge[x]))), 1, (0, 0, 255), -1)
    for x, g in zip(pk, grooves):
        col = {"ilegal": (0, 0, 255), "cambiar": (0, 140, 255), "planificar": (0, 220, 255)}.get(
            g["status"], (0, 200, 0))
        cv2.line(vis, (int(x), 0), (int(x), vis.shape[0] - 1), col, 2)
        cv2.putText(vis, f'{g["depth_mm"]:.1f}mm', (int(x) - 40, vis.shape[0] - 12),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 2, cv2.LINE_AA)
    gh = 180
    graph = np.full((gh, vis.shape[1], 3), 255, np.uint8)
    rmax = max(1e-6, float(r_s.max()))
    pts = [(int(x), int(gh - 10 - (gh - 30) * max(0.0, r_s[x]) / rmax)) for x in range(len(r_s))]
    cv2.polylines(graph, [np.array(pts, np.int32)], False, (60, 60, 60), 2)
    cv2.putText(graph, f"profundidad de la muesca (px), max {rmax:.1f}", (8, 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.imwrite(str(path), np.vstack([vis, graph]))


def analyze_safe(image_path: str | Path, p: SilParams | None = None, **kw) -> dict:
    """Como `analyze`, pero nunca lanza excepción: si la foto no sirve, devuelve un JSON SIN_MEDIDA."""
    try:
        return analyze(image_path, p, **kw)
    except Exception as e:                                  # noqa: BLE001
        return {
            "image": str(image_path),
            "method": "silhouette_profile",
            "classification": {"legal_status": "SIN_MEDIDA", "meets_legal_minimum": None, "status": None,
                               "quality": None, "remaining_life_pct": None, "needs_review": True},
            "depth_mm": {"min": None, "mean": None, "uncertainty": None, "spread_between_grooves": None},
            "confidence": 0.0,
            "legal_reference": LEGAL_REF,
            "grooves": [],
            "error": str(e),
            "warnings": [f"no se pudo medir: {e}"],
        }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True)
    ap.add_argument("--section-width", type=float, default=SilParams.section_width_mm)
    ap.add_argument("--out")
    ap.add_argument("--debug")
    ap.add_argument("--crop")
    a = ap.parse_args()
    res = analyze_safe(a.image, SilParams(section_width_mm=a.section_width), debug_path=a.debug,
                       crop_path=a.crop)
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(txt, encoding="utf-8")
    print(txt)


if __name__ == "__main__":
    main()
