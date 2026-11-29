"""Detección de surcos longitudinales y nervios en la banda rectificada (sin entrenamiento).

En la imagen rectificada los surcos son columnas oscuras (sombra) y más lejanas (profundidad
inversa más baja). Se combinan ambos perfiles por columna (z-score) y se buscan picos.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import gaussian_filter1d, uniform_filter1d
from scipy.signal import find_peaks, peak_widths


def _z(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, float)
    med = np.median(v)
    mad = np.median(np.abs(v - med)) * 1.4826 + 1e-9
    return (v - med) / mad


def highpass(depth_rect: np.ndarray, sigma: float = 15.0) -> np.ndarray:
    """Quita la forma global del cilindro: deja solo el relieve local (surcos/nervios)."""
    import cv2

    return depth_rect - cv2.GaussianBlur(depth_rect, (0, 0), sigma)


@dataclass
class Groove:
    idx: int
    x: float                      # columna media en el espacio rectificado
    width: float                  # anchura (px rectificados, a media prominencia)
    prominence: float
    zone: str = "center"
    xs_by_row: np.ndarray | None = field(default=None, repr=False)  # columna por fila (seguimiento)
    rib_left: float | None = None   # columna de muestreo del nervio izquierdo
    rib_right: float | None = None  # columna de muestreo del nervio derecho

    def to_json(self) -> dict:
        return {"idx": self.idx, "x_rect": round(float(self.x), 1), "width_rect": round(float(self.width), 1),
                "prominence": round(float(self.prominence), 2), "zone": self.zone,
                "rib_left": None if self.rib_left is None else round(float(self.rib_left), 1),
                "rib_right": None if self.rib_right is None else round(float(self.rib_right), 1)}


def column_profiles(gray_rect, depth_rect, rows: slice, w_intensity=0.6):
    """Perfiles por columna (en las filas `rows`): oscuridad, lejanía y su combinación."""
    g = gaussian_filter1d(gray_rect[rows].astype(float).mean(0), 2)
    d = gaussian_filter1d(highpass(depth_rect)[rows].mean(0), 2)
    dark = _z(-g)
    far = _z(-d)
    comb = w_intensity * dark + (1 - w_intensity) * far
    return {"intensity": g, "depth_hp": d, "dark_z": dark, "far_z": far, "combined": comb}


def detect_grooves(gray_rect, depth_rect, rows: slice, n_expected=4, min_dist_frac=0.08,
                   prominence=0.6, edge_margin_frac=0.06, w_intensity=0.6, max_grooves=6):
    prof = column_profiles(gray_rect, depth_rect, rows, w_intensity)
    comb = prof["combined"]
    W = len(comb)
    pk, pr = find_peaks(comb, prominence=prominence, distance=max(3, int(min_dist_frac * W)))
    m = int(edge_margin_frac * W)
    keep = (pk > m) & (pk < W - m)
    pk, prom = pk[keep], pr["prominences"][keep]
    if len(pk):
        strong = prom >= 0.35 * prom.max()
        pk, prom = pk[strong], prom[strong]
    if len(pk) > max_grooves:
        best = np.sort(np.argsort(prom)[::-1][:max_grooves])
        pk, prom = pk[best], prom[best]
    widths = peak_widths(comb, pk, rel_height=0.5)[0] if len(pk) else np.array([])
    grooves = [Groove(i, float(x), float(w), float(p)) for i, (x, w, p) in enumerate(zip(pk, widths, prom))]
    assign_zones(grooves, W)
    set_rib_columns(grooves, W)
    return grooves, prof


def assign_zones(grooves, W, dividers: tuple[float, float] | None = None):
    """Exterior izquierdo -> zone_a, centrales -> center, exterior derecho -> zone_b.

    Si la máscara trae divisores (fracciones del ancho), se usan en su lugar.
    """
    n = len(grooves)
    for i, g in enumerate(grooves):
        if dividers is not None:
            f = g.x / W
            g.zone = "zone_a" if f < dividers[0] else ("zone_b" if f > dividers[1] else "center")
        elif n == 1:
            g.zone = "center"
        elif i == 0:
            g.zone = "zone_a"
        elif i == n - 1:
            g.zone = "zone_b"
        else:
            g.zone = "center"


def set_rib_columns(grooves, W):
    """Columna de muestreo de los nervios a cada lado: cerca del surco pero fuera de su pared."""
    xs = [g.x for g in grooves]
    for i, g in enumerate(grooves):
        gap_l = (xs[i] - xs[i - 1]) if i > 0 else min(xs[i], 0.12 * W)
        gap_r = (xs[i + 1] - xs[i]) if i < len(xs) - 1 else min(W - xs[i], 0.12 * W)
        off_l = max(1.5 * g.width, 0.3 * gap_l)
        off_r = max(1.5 * g.width, 0.3 * gap_r)
        g.rib_left = float(np.clip(g.x - min(off_l, 0.5 * gap_l), 4, W - 5))
        g.rib_right = float(np.clip(g.x + min(off_r, 0.5 * gap_r), 4, W - 5))


def zone_columns(grooves, W, dividers=None) -> dict[str, tuple[int, int]]:
    """Rango de columnas [x0, x1) de cada zona en el espacio rectificado."""
    if dividers is not None:
        c0, c1 = int(dividers[0] * W), int(dividers[1] * W)
    elif len(grooves) >= 3:
        c0 = int(0.5 * (grooves[0].x + grooves[1].x))
        c1 = int(0.5 * (grooves[-2].x + grooves[-1].x))
    else:
        c0, c1 = int(W / 3), int(2 * W / 3)
    return {"zone_a": (0, c0), "center": (c0, c1), "zone_b": (c1, W)}


def track_grooves(gray_rect, depth_rect, grooves, band=40, search_frac=0.6, w_intensity=0.6):
    """Sigue cada surco fila a fila (la rectificación no es perfecta): columna por fila."""
    H, W = gray_rect.shape[:2]
    dhp = highpass(depth_rect)
    g = gray_rect.astype(float)
    for gr in grooves:
        rad = max(4, int(search_frac * max(gr.width, 8)))
        xs = np.full(H, gr.x)
        for y0 in range(0, H, band // 2):
            y1 = min(H, y0 + band)
            lo, hi = int(max(0, gr.x - rad)), int(min(W, gr.x + rad + 1))
            seg = w_intensity * _z(-g[y0:y1, lo:hi].mean(0)) + (1 - w_intensity) * _z(-dhp[y0:y1, lo:hi].mean(0))
            xs[y0:y1] = lo + float(np.argmax(gaussian_filter1d(seg, 1.5)))
        gr.xs_by_row = uniform_filter1d(xs, band, mode="nearest")
    return grooves
