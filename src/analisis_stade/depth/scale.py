"""Paso de profundidad relativa a mm con el TWI como regla (mm = a·d + b).

Dos puntos por surco: fondo del surco junto al TWI -> 0 mm; cima del TWI -> 1,6 mm.
La profundidad del surco es mm(nervio adyacente) = a·(d_nervio − d_fondo).
Es invariante al signo y a la escala/desplazamiento de `d` (sirve para profundidad o inversa).
"""
from __future__ import annotations

import numpy as np

from ..config import TWI_HEIGHT_MM
from ..geometry.grooves import Groove


def fit_two_point(d_bottom: float, d_twi: float, h_mm: float = TWI_HEIGHT_MM) -> tuple[float, float]:
    delta = d_twi - d_bottom
    if delta == 0 or not np.isfinite(delta):
        raise ValueError("TWI sin relieve: no se puede escalar")
    a = h_mm / delta
    return a, -a * d_bottom


def to_mm(d, a: float, b: float):
    return a * np.asarray(d, float) + b


def patch_median(img: np.ndarray, x: float, y: float, k: int = 9) -> float:
    H, W = img.shape[:2]
    r = k // 2
    x, y = int(round(x)), int(round(y))
    return float(np.median(img[max(0, y - r):min(H, y + r + 1), max(0, x - r):min(W, x + r + 1)]))


def rib_value(depth_rect: np.ndarray, g: Groove, rows, k: int = 9, step: int | None = None) -> float:
    """Mediana de parches k×k sobre los nervios de los dos lados del surco en las filas `rows`."""
    ys = np.arange(rows[0], rows[1], step or k)
    vals = []
    for y in ys:
        xc = g.xs_by_row[y] if g.xs_by_row is not None else g.x
        for rx in (g.rib_left, g.rib_right):
            if rx is not None:
                vals.append(patch_median(depth_rect, xc + (rx - g.x), y, k))
    return float(np.median(vals)) if vals else float("nan")


def bottom_value(depth_rect: np.ndarray, g: Groove, rows, exclude: tuple[int, int] | None = None) -> float:
    from ..geometry.twi import groove_center_profile

    p = groove_center_profile(depth_rect, g)[rows[0]:rows[1]]
    if exclude is not None:
        ys = np.arange(rows[0], rows[1])
        p = p[(ys < exclude[0]) | (ys > exclude[1])]
    return float(np.median(p)) if p.size else float("nan")


def combine_scales(scales: list[float]) -> tuple[float | None, float | None]:
    """Escala media y coeficiente de variación entre surcos con TWI."""
    s = np.array([x for x in scales if x is not None and np.isfinite(x)], float)
    if s.size == 0:
        return None, None
    mean = float(np.mean(s))
    cv = float(np.std(s) / abs(mean)) if s.size > 1 and mean != 0 else 0.0
    return mean, cv


def depth_from_profile(d_rib: float, d_bottom: float, d_twi: float, h_mm: float = TWI_HEIGHT_MM) -> float:
    """Atajo: profundidad del surco en mm a partir de los 3 niveles relativos."""
    a, b = fit_two_point(d_bottom, d_twi, h_mm)
    return float(to_mm(d_rib, a, b))
