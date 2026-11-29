"""Render del mapa de calor con la paleta del semáforo (degradado continuo)."""
from __future__ import annotations

import json

import cv2
import numpy as np

from ..config import CHANGE_MM, LEGAL_MIN_MM, NEW_TIRE_MM, PLAN_MM

# (mm, RGB): rojo < 1,6 · naranja ≤ 2,2 · amarillo ≤ 4 · verde > 4
STOPS = [(0.0, (150, 0, 0)), (LEGAL_MIN_MM, (230, 30, 30)), (CHANGE_MM, (255, 140, 0)),
         (PLAN_MM, (250, 220, 0)), (5.5, (90, 200, 60)), (NEW_TIRE_MM, (0, 140, 60))]


def colorize(mm: np.ndarray) -> np.ndarray:
    """mm (float, cualquier forma 2D) -> RGB uint8. NaN -> gris."""
    x = np.asarray(mm, float)
    ks = np.array([s[0] for s in STOPS])
    cs = np.array([s[1] for s in STOPS], float)
    xc = np.clip(np.nan_to_num(x, nan=0.0), ks[0], ks[-1])
    rgb = np.stack([np.interp(xc, ks, cs[:, i]) for i in range(3)], -1)
    rgb[~np.isfinite(x)] = (128, 128, 128)
    return rgb.astype(np.uint8)


def matplotlib_cmap():
    from matplotlib.colors import LinearSegmentedColormap

    ks = [s[0] / NEW_TIRE_MM for s in STOPS]
    return LinearSegmentedColormap.from_list("semaforo", [(k, np.array(c) / 255) for k, (_, c) in zip(ks, STOPS)])


def upsample(grid: np.ndarray, size_wh, keep_nan: bool = False) -> np.ndarray:
    """Rejilla -> tamaño de imagen. keep_nan=True: las celdas sin dato siguen sin dato (gris)."""
    g = grid.astype(np.float32)
    fin = np.isfinite(g)
    if not fin.all():
        g = np.where(fin, g, np.nanmedian(g) if fin.any() else 0)
    out = cv2.resize(g, tuple(size_wh), interpolation=cv2.INTER_CUBIC)
    if keep_nan and not fin.all():
        m = cv2.resize(fin.astype(np.uint8), tuple(size_wh), interpolation=cv2.INTER_NEAREST) > 0
        out[~m] = np.nan
    return out


def heatmap_rectified(grid, rect_bgr, grooves=None, near_from=None, alpha=0.65, legend=True) -> np.ndarray:
    """Imagen rectificada con el mapa encima (BGR) + surcos y leyenda."""
    H, W = rect_bgr.shape[:2]
    mm = upsample(grid, (W, H), keep_nan=True)
    heat = colorize(mm)[:, :, ::-1]
    gray = cv2.cvtColor(cv2.cvtColor(rect_bgr, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    out = cv2.addWeighted(heat, alpha, gray, 1 - alpha, 0)
    for g in grooves or []:
        xs = g.xs_by_row if g.xs_by_row is not None else np.full(H, g.x)
        pts = np.stack([xs, np.arange(H)], 1)[::10].astype(np.int32)
        cv2.polylines(out, [pts], False, (255, 255, 255), 1, cv2.LINE_AA)
    if near_from is not None:
        y = int(near_from)
        cv2.line(out, (0, y), (W, y), (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(out, "zona de medida", (6, y + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    if legend:
        out = np.hstack([out, legend_bar(H)])
    return out


def legend_bar(H: int, w: int = 70) -> np.ndarray:
    vals = np.linspace(NEW_TIRE_MM, 0, H)[:, None].repeat(22, 1)
    bar = colorize(vals)[:, :, ::-1]
    panel = np.full((H, w, 3), 255, np.uint8)
    panel[:, 4:26] = bar
    for v in (0, LEGAL_MIN_MM, CHANGE_MM, PLAN_MM, 6, NEW_TIRE_MM):
        y = int((1 - v / NEW_TIRE_MM) * (H - 1))
        cv2.line(panel, (4, y), (30, y), (0, 0, 0), 1)
        cv2.putText(panel, f"{v:g}", (32, min(H - 4, max(12, y + 4))), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 1, cv2.LINE_AA)
    return panel


def heatmap3d_json(grid, row_centers, col_centers, rect_wh, zones: dict, depth_by_zone: dict) -> dict:
    """Superficie para un visor 3D (plotly/three.js): z = mm."""
    W, H = rect_wh
    g = np.where(np.isfinite(grid), grid, None)
    return {
        "x": [round(float(c) / W, 4) for c in col_centers],       # fracción del ancho (0 = lado A)
        "y": [round(float(r) / H, 4) for r in row_centers],       # fracción de la banda (0 = arriba/lejos)
        "z": [[None if v is None else round(float(v), 2) for v in row] for row in g.tolist()],
        "units": {"x": "ancho (fracción)", "y": "banda (fracción, 1 = cerca)", "z": "mm"},
        "thresholds_mm": {"ilegal": LEGAL_MIN_MM, "cambiar": CHANGE_MM, "planificar": PLAN_MM, "nuevo": NEW_TIRE_MM},
        "colorscale": [[s[0] / NEW_TIRE_MM, "rgb(%d,%d,%d)" % s[1]] for s in STOPS],
        "zones": {k: [round(v[0] / W, 4), round(v[1] / W, 4)] for k, v in zones.items()},
        "depth_by_zone": depth_by_zone,
    }


def save_json(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
