"""Calibración del ÚNICO parámetro del método de sombras: la sombra propia del canto (f).

    c = f·w  (w = anchura del surco en px);  D se resuelve con measure.solve_depth

Un solo parámetro: con 3-5 medidas de profundímetro en surcos con TWI se ajusta por búsqueda directa.

    python -m src.analisis_stade.shadow.calibrate --gauge gauge.csv --results data/stade/results
gauge.csv: photo_id, groove_idx, gauge_mm  (la profundidad junto al TWI de ese surco)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from ..config import MODELS_DIR, TWI_HEIGHT_MM

CALIB_PATH = MODELS_DIR / "shadow_calib.json"
# valor por defecto ajustado con sintéticos (MAE 0,17 mm, 64 surcos, θ 42-55°, h0 = 1 mm): HAY que
# recalibrarlo con 3-5 medidas reales (el canto de un neumático real es distinto)
DEFAULT_EDGE_OFFSET = 0.048
_cache: dict = {}


def load_edge_offset() -> float:
    if "f" not in _cache:
        f = DEFAULT_EDGE_OFFSET
        if CALIB_PATH.is_file():
            try:
                f = float(json.loads(CALIB_PATH.read_text(encoding="utf-8"))["edge_offset_frac"])
            except Exception:
                pass
        _cache["f"] = f
    return _cache["f"]


def is_calibrated() -> bool:
    return CALIB_PATH.is_file()


def fit_edge_offset(points: list[dict], h0: float = 1.0) -> dict:
    """points: [{s_bottom, s_twi, w_px, gauge_mm}] -> f que minimiza el error absoluto medio."""
    from .measure import solve_depth

    sb = np.array([p["s_bottom"] for p in points], float)
    st = np.array([p["s_twi"] for p in points], float)
    w = np.array([p["w_px"] for p in points], float)
    y = np.array([p["gauge_mm"] for p in points], float)
    ok = (sb - st) > 0.3
    sb, st, w, y = sb[ok], st[ok], w[ok], y[ok]
    if y.size < 1:
        raise ValueError("sin puntos válidos")
    grid = np.arange(0.0, 0.2001, 0.001)
    maes = [np.nanmean(np.abs(solve_depth(sb, st, f * w, h0) - y)) for f in grid]
    f = float(grid[int(np.nanargmin(maes))])
    pred0 = solve_depth(sb, st, DEFAULT_EDGE_OFFSET * w, h0)
    pred = solve_depth(sb, st, f * w, h0)
    return {"edge_offset_frac": f, "edge_step_mm": h0, "n": int(y.size),
            "mae_default": float(np.nanmean(np.abs(pred0 - y))), "mae_calibrated": float(np.nanmean(np.abs(pred - y))),
            "residuals_mm": np.round(pred - y, 3).tolist()}


def points_from_results(gauge_csv: str | Path, results_dir: str | Path) -> list[dict]:
    import pandas as pd

    df = pd.read_csv(gauge_csv)
    if "gauge_mm" not in df.columns and "depth_gauge_mm" in df.columns:  # export de /api/gauge/export.csv
        df = df.rename(columns={"depth_gauge_mm": "gauge_mm"})
    df = df.dropna(subset=["groove_idx", "gauge_mm"])
    pts = []
    for _, r in df.iterrows():
        f = Path(results_dir) / str(r["photo_id"]) / "result.json"
        if not f.is_file():
            continue
        res = json.loads(f.read_text(encoding="utf-8"))
        for g in res.get("details", {}).get("grooves", []):
            if int(g["idx"]) != int(r["groove_idx"]):
                continue
            for side in g.get("by_light", {}).values():
                t = side.get("twi", {})
                if t.get("found") and not t.get("flush") and not t.get("saturated"):
                    pts.append({"s_bottom": t["s_bottom"], "s_twi": t["s_twi"], "w_px": t["w_px"],
                                "gauge_mm": float(r["gauge_mm"]), "photo_id": r["photo_id"]})
    return pts


def save(fit: dict, path: Path = CALIB_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fit, indent=1), encoding="utf-8")
    _cache.clear()


def main(argv=None):
    from ..config import RESULTS_DIR

    ap = argparse.ArgumentParser(description="Calibra el desplazamiento del canto (método de sombras)")
    ap.add_argument("--gauge", required=True)
    ap.add_argument("--results", default=str(RESULTS_DIR))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    fit = fit_edge_offset(points_from_results(a.gauge, a.results))
    print(json.dumps(fit, indent=1))
    if not a.dry_run:
        save(fit)


if __name__ == "__main__":
    main()
