"""Rejilla de profundidad en mm (filas a lo largo de la banda × columnas a lo ancho)."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter

from ..depth.scale import bottom_value, rib_value


def _interp_row(xs_g: np.ndarray, v_g: np.ndarray, xc: np.ndarray) -> np.ndarray:
    ok = np.isfinite(v_g)
    xs_g, v_g = xs_g[ok], v_g[ok]
    if xs_g.size == 0:
        return np.full_like(xc, np.nan)
    if xs_g.size == 1:
        return np.full_like(xc, v_g[0])
    out = np.interp(xc, xs_g, v_g)
    # extrapolación suave en los hombros: media pendiente del tramo exterior, acotada
    lo, hi = v_g.min() - 1.0, v_g.max() + 1.0
    sl = (v_g[1] - v_g[0]) / (xs_g[1] - xs_g[0])
    sr = (v_g[-1] - v_g[-2]) / (xs_g[-1] - xs_g[-2])
    L, R = xc < xs_g[0], xc > xs_g[-1]
    out[L] = np.clip(v_g[0] + 0.5 * sl * (xc[L] - xs_g[0]), lo, hi)
    out[R] = np.clip(v_g[-1] + 0.5 * sr * (xc[R] - xs_g[-1]), lo, hi)
    return out


def _fill_nan_rows(g: np.ndarray) -> np.ndarray:
    g = g.copy()
    ok = np.isfinite(g).all(1)
    if not ok.any():
        return g
    idx = np.where(ok)[0]
    for j in np.where(~ok)[0]:
        g[j] = g[idx[np.argmin(np.abs(idx - j))]]
    return g


def build_grid(depth_rect, grooves, scales: dict[int, float], twi_rows: dict[int, tuple[int, int]] | None = None,
               rows: int = 24, cols: int = 60, smooth_sigma: float = 1.0, rib_patch: int = 9,
               row_normalize: bool = False, anchor_rows: list[float] | None = None):
    """Profundidad (mm) por surco y fila, interpolada a lo ancho y suavizada.

    scales: {groove_idx: a} (escala de cada surco; los que no tienen TWI usan la media).
    twi_rows: filas a excluir del fondo de cada surco (el propio TWI).
    row_normalize: Depth Anything resuelve peor los surcos lejanos (menos píxeles, ángulo rasante),
        así que la escala `a` del TWI solo vale en las filas del TWI. Con True, cada fila se reescala
        para que su relieve medio coincida con el de las filas del TWI (`anchor_rows`): se conserva el
        patrón A/CENTRO/B pero se pierde la variación a lo largo de la banda (no evaluable).
    """
    H, W = depth_rect.shape[:2]
    edges = np.linspace(0, H, rows + 1).astype(int)
    row_c = 0.5 * (edges[:-1] + edges[1:])
    col_c = (np.arange(cols) + 0.5) * W / cols
    twi_rows = twi_rows or {}
    per_groove = np.full((rows, len(grooves)), np.nan)
    rel = np.full((rows, len(grooves)), np.nan)
    for j in range(rows):
        r = (edges[j], edges[j + 1])
        for k, g in enumerate(grooves):
            a = scales.get(g.idx)
            d_rib = rib_value(depth_rect, g, r, rib_patch)
            d_bot = bottom_value(depth_rect, g, r, twi_rows.get(g.idx))
            rel[j, k] = d_rib - d_bot
            if a is not None and np.isfinite(d_rib) and np.isfinite(d_bot):
                per_groove[j, k] = a * (d_rib - d_bot)
    row_gain = np.ones(rows)
    if row_normalize and anchor_rows and len(grooves):
        rbar = np.nanmean(rel, 1)
        ok = np.isfinite(rbar)
        if ok.sum() >= 3:
            from scipy.ndimage import gaussian_filter1d

            rs = np.interp(np.arange(rows), np.where(ok)[0], rbar[ok])
            rs = gaussian_filter1d(rs, 1.0, mode="nearest")
            ref = float(np.mean(np.interp(anchor_rows, row_c, rs)))
            # ganancia acotada: filas sin relieve fiable (≤ 0 o 5 veces distinto) quedan sin dato
            ok_rows = (rs > 0.2 * ref) & (rs < 5 * ref) if ref > 0 else np.zeros(rows, bool)
            row_gain = np.where(ok_rows, ref / np.where(ok_rows, rs, 1.0), np.nan)
            per_groove = per_groove * row_gain[:, None]
    xs_g = np.array([g.x for g in grooves], float)
    grid = np.vstack([_interp_row(xs_g, per_groove[j], col_c) for j in range(rows)]) if len(grooves) else \
        np.full((rows, cols), np.nan)
    grid_raw = grid.copy()
    grid = _fill_nan_rows(grid)
    if np.isfinite(grid).all() and smooth_sigma > 0:
        grid = gaussian_filter(grid, smooth_sigma, mode="nearest")
    return {"grid_mm": grid, "grid_raw_mm": grid_raw, "per_groove_mm": per_groove, "relief_rel": rel,
            "row_gain": row_gain, "row_normalized": bool(row_normalize and anchor_rows),
            "row_edges": edges, "row_centers": row_c, "col_centers": col_c}


def zone_values(grid: np.ndarray, col_centers: np.ndarray, row_centers: np.ndarray, zone_cols: dict,
                from_row: float) -> dict[str, float | None]:
    """Mediana de las celdas de cada zona, solo en las filas >= from_row (mitad cercana)."""
    rsel = row_centers >= from_row
    out = {}
    for z, (x0, x1) in zone_cols.items():
        csel = (col_centers >= x0) & (col_centers < x1)
        v = grid[np.ix_(rsel, csel)]
        v = v[np.isfinite(v)]
        out[z] = round(float(np.median(v)), 2) if v.size else None
    return out
