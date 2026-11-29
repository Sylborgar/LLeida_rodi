"""Calibración opcional con regresión (cuando haya medidas del profundímetro).

    python -m src.analisis_stade.calib.train --csv reports/gauge_export.csv

- Características: calib/features.py. Objetivo: depth_gauge_mm.
- Modelos: Ridge (siempre) y XGBoost max_depth=2 (solo si hay > 100 puntos e xgboost instalado).
- Validación: leave-one-tire-out (con 1 sola rueda: leave-one-photo-out, y se avisa).
- Política: el modelo solo se activa si mejora el MAE del baseline (paso 5 sin regresión).
Salidas: reports/mae.png, reports/mae_by_zone.csv, reports/calib_metrics.json, DATA_DIR/models/calib.joblib
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging

import numpy as np

from .. import config as C
from .features import FEATURES, Ctx, point_features, px_to_rect, zone_features

log = logging.getLogger(__name__)
MODEL_FILE = C.MODELS_DIR / "calib.joblib"
_cached = None


def build_dataset(csv_path, results_dir=None):
    import pandas as pd

    df = pd.read_csv(csv_path)
    rows, ctxs = [], {}
    for _, m in df.iterrows():
        pid = str(m["photo_id"])
        try:
            ctx = ctxs.get(pid) or ctxs.setdefault(pid, Ctx.from_disk(pid, results_dir))
        except FileNotFoundError:
            log.warning("sin análisis para %s: se ignora", pid)
            continue
        x_r, y_r = px_to_rect(ctx, m["px_x"], m["px_y"])
        if not np.isfinite(y_r):
            continue
        gi = None if pd.isna(m.get("groove_idx")) else int(m["groove_idx"])
        f = point_features(ctx, gi, y_r, x_r)
        f.update(photo_id=pid, tire_id=str(m["tire_id"]), y=float(m["depth_gauge_mm"]),
                 zone=m.get("zone") if isinstance(m.get("zone"), str) else f["zone"])
        rows.append(f)
    return pd.DataFrame(rows)


def _models(n):
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import RidgeCV
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    ms = {"ridge": lambda: make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                                         RidgeCV(alphas=np.logspace(-2, 3, 20)))}
    if n > 100:
        try:
            from xgboost import XGBRegressor

            ms["xgb"] = lambda: XGBRegressor(max_depth=2, n_estimators=200, learning_rate=0.05, subsample=0.8)
        except ImportError:
            log.info("xgboost no instalado: solo Ridge")
    return ms


def evaluate(df):
    groups = df["tire_id"] if df["tire_id"].nunique() >= 2 else df["photo_id"]
    scheme = "leave-one-tire-out" if df["tire_id"].nunique() >= 2 else "leave-one-photo-out (solo 1 rueda)"
    X, y = df[FEATURES].to_numpy(float), df["y"].to_numpy(float)
    base = np.nan_to_num(df["depth_twi_mm"].to_numpy(float), nan=np.nanmedian(df["depth_twi_mm"]))
    preds = {"baseline": base}
    for name, mk in _models(len(df)).items():
        p = np.full(len(y), np.nan)
        for gval in groups.unique():
            te = (groups == gval).to_numpy()
            if te.all():
                continue
            m = mk()
            m.fit(X[~te], y[~te])
            p[te] = m.predict(X[te])
        preds[name] = p
    mae = {k: float(np.nanmean(np.abs(v - y))) for k, v in preds.items()}
    by_zone = {k: {z: float(np.nanmean(np.abs(v[(df["zone"] == z).to_numpy()] - y[(df["zone"] == z).to_numpy()])))
                   for z in ("zone_a", "center", "zone_b") if (df["zone"] == z).any()} for k, v in preds.items()}
    return {"scheme": scheme, "n": int(len(df)), "mae": mae, "mae_by_zone": by_zone}, preds


def plot(df, preds, metrics, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    y = df["y"].to_numpy()
    fig, ax = plt.subplots(figsize=(6, 6))
    lim = [0, max(9, float(np.nanmax(y)) + 1)]
    ax.fill_between(lim, [lim[0] - 0.5, lim[1] - 0.5], [lim[0] + 0.5, lim[1] + 0.5], color="g", alpha=0.15,
                    label="±0,5 mm")
    ax.plot(lim, lim, "k--", lw=1)
    for k, p in preds.items():
        ax.scatter(y, p, s=14, label=f"{k} (MAE {metrics['mae'][k]:.2f})", alpha=0.7)
    ax.set(xlim=lim, ylim=lim, xlabel="profundímetro (mm)", ylabel="predicho (mm)",
           title=f"Calibración · {metrics['scheme']} · n={metrics['n']}")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def train(csv_path, results_dir=None):
    import joblib
    import pandas as pd

    df = build_dataset(csv_path, results_dir)
    if len(df) < 10:
        raise ValueError(f"solo {len(df)} puntos válidos: hacen falta más medidas")
    metrics, preds = evaluate(df)
    best = min((k for k in metrics["mae"] if k != "baseline"), key=lambda k: metrics["mae"][k])
    active = metrics["mae"][best] < metrics["mae"]["baseline"]
    C.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    plot(df, preds, metrics, C.REPORTS_DIR / "mae.png")
    pd.DataFrame(metrics["mae_by_zone"]).to_csv(C.REPORTS_DIR / "mae_by_zone.csv")
    version = f"{C.MODEL_VERSION}+{best}-{dt.date.today():%Y%m%d}"
    model = _models(len(df))[best]()
    model.fit(df[FEATURES].to_numpy(float), df["y"].to_numpy(float))
    C.MODELS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "features": FEATURES, "model_version": version, "metrics": metrics,
                 "active": bool(active), "best": best}, MODEL_FILE)
    out = dict(metrics, best=best, active=bool(active), model_version=version)
    (C.REPORTS_DIR / "calib_metrics.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def apply_calibration(result: dict, debug: dict) -> dict | None:
    """Aplica el modelo si existe y está activo. Devuelve {depth_mm, model_version} o None."""
    global _cached
    if result.get("method") != "twi_scale" or not MODEL_FILE.is_file():
        return None
    if _cached is None:
        import joblib

        _cached = joblib.load(MODEL_FILE)
    if not _cached.get("active"):
        return None
    ctx = Ctx.from_debug(result, debug)
    out = {}
    for z in ("zone_a", "center", "zone_b"):
        f = zone_features(ctx, z, debug["near_from"])
        out[z] = None if f is None else round(float(_cached["model"].predict(
            np.array([[f[k] for k in _cached["features"]]], float))[0]), 2)
    return {"depth_mm": out, "model_version": _cached["model_version"]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(C.REPORTS_DIR / "gauge_export.csv"))
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(train(a.csv), indent=1))
