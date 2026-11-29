"""Detección automática del TWI (testigo de desgaste, 1,6 mm sobre el fondo del surco).

A lo largo de la línea central de cada surco, el TWI es un escalón local: el fondo se eleva
(más cerca -> profundidad inversa más alta) y, con luz frontal, suele verse como una barra clara.
Se localiza con la combinación de ambos residuos y se MIDE solo con la profundidad.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks, peak_widths

from .grooves import Groove, _z


def groove_center_profile(img_rect: np.ndarray, groove: Groove, half: int = 2) -> np.ndarray:
    """Mediana por fila de `img_rect` en la línea central (seguida) del surco ±half columnas."""
    H, W = img_rect.shape[:2]
    key = (id(img_rect), half)
    cache = groove.__dict__.setdefault("_prof_cache", {})
    if key in cache:
        return cache[key]
    xs = groove.xs_by_row if groove.xs_by_row is not None else np.full(H, groove.x)
    cols = np.clip(np.round(xs).astype(int)[:, None] + np.arange(-half, half + 1)[None, :], 0, W - 1)
    out = np.median(img_rect[np.arange(H)[:, None], cols].astype(float), axis=1)
    cache[key] = out
    return out


def _residual(p: np.ndarray, sigma: float = 40.0) -> np.ndarray:
    return p - gaussian_filter1d(p, sigma, mode="nearest")


def find_twi(depth_rect, gray_rect, groove: Groove, y_range=(0, None), search_px=60,
             min_sigma=2.5, len_px=(6, 60), w_intensity=0.5):
    """Busca el TWI dentro de las filas y_range. Devuelve un dict (found=False si no hay)."""
    H = depth_rect.shape[0]
    y0, y1 = int(y_range[0] or 0), int(y_range[1] or H)
    pd = groove_center_profile(depth_rect, groove)
    pg = groove_center_profile(gray_rect.astype(float), groove)
    rd, rg = _residual(pd), _residual(pg)
    seg = slice(y0, y1)
    zd, zg = _z(rd[seg]), _z(rg[seg])
    score = gaussian_filter1d((1 - w_intensity) * zd + w_intensity * zg, 1.5)
    res = {"groove_idx": groove.idx, "found": False, "y_rect": None, "sigma": 0.0,
           "depth_sigma": 0.0, "intensity_sigma": 0.0, "d_twi": None, "d_bottom": None,
           "delta": None, "length_px": None, "search_rows": [y0, y1]}
    if seg.stop - seg.start < 3 * len_px[0]:
        return res
    pk, pr = find_peaks(score, prominence=min_sigma * 0.5, width=(len_px[0] / 2, len_px[1]))
    if not len(pk):
        return res
    # el candidato debe ser elevado también en profundidad (si no, es una mancha clara)
    cand = sorted(zip(pr["prominences"], pk), reverse=True)
    for prom, p in cand:
        y = y0 + int(p)
        L = float(peak_widths(score, [p], rel_height=0.5)[0][0])
        dz, gz = float(zd[p]), float(zg[p])
        if prom < min_sigma or dz <= 0.5:
            continue
        half = max(2, int(L / 2))
        top = pd[max(0, y - half // 2):y + half // 2 + 1]
        lo = np.r_[pd[max(0, y - search_px):max(0, y - half - 4)], pd[min(H, y + half + 4):min(H, y + search_px)]]
        if lo.size < 8:
            continue
        d_twi, d_bot = float(np.median(top)), float(np.median(lo))
        delta = d_twi - d_bot
        if delta <= 0:
            continue
        res.update(found=True, y_rect=y, sigma=float(prom), depth_sigma=dz, intensity_sigma=gz,
                   d_twi=d_twi, d_bottom=d_bot, delta=delta, length_px=L)
        break
    res["_profiles"] = {"depth": pd, "gray": pg, "score": score, "offset": y0}
    return res
