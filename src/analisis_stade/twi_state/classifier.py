"""Clasificador del estado del TWI para POCOS datos (opción E, nivel 1).

- Características pequeñas e interpretables (perfiles de sombra normalizados), no píxeles: así un
  modelo lineal aprende con decenas de ejemplos y se puede entrenar con sintéticos.
- Entrenamiento: sintéticos (muchos, gratis) + reales (pocos, pesan más). Etiqueta real = clase del
  profundímetro si hay mm; si no, la clase visual anotada (p. ej. por Claude a partir de las fotos).
- El peso del modelo frente a las reglas crece con el nº de etiquetas reales (`w_model`).

    python -m src.analisis_stade.twi_state.classifier --synth 60 [--labels data/stade/twi_crops/labels.csv]
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import numpy as np

from ..config import CACHE_DIR, MODELS_DIR, REPORTS_DIR
from .rules import CLASSES, class_of_mm

log = logging.getLogger(__name__)
MODEL_PATH = MODELS_DIR / "twi_state.joblib"
N_BINS = 16


def _resample(v, n=N_BINS):
    v = np.asarray(v, float)
    ok = np.isfinite(v)
    if ok.sum() < 2:
        return np.zeros(n)
    v = np.interp(np.arange(len(v)), np.where(ok)[0], v[ok])
    return np.interp(np.linspace(0, len(v) - 1, n), np.arange(len(v)), v)


def features(gs, twi, led_rect, groove, H) -> np.ndarray | None:
    """Vector de características de un TWI (a partir de la medida de sombras de un surco)."""
    if twi is None:
        return None
    y0, y1 = twi["y0"], twi["y1"]
    L = max(y1 - y0, 3)
    sb = max(twi["s_bottom"], 1e-3)
    w = max(gs.width_px, 1.0)
    sel = (gs.ys >= y0 - 1.5 * L) & (gs.ys <= y1 + 1.5 * L)
    along = _resample(gs.s[sel] / sb)
    Wd = led_rect.shape[1]
    x = int(groove.x)
    lo, hi = max(0, int(x - 1.3 * w)), min(Wd, int(x + 1.3 * w))

    def across(ya, yb):
        ya, yb = int(max(0, ya)), int(min(H, yb))
        if yb - ya < 2 or hi - lo < 4:
            return np.zeros(N_BINS)
        p = led_rect[ya:yb, lo:hi].mean(0)
        if gs.side == "right":
            p = p[::-1]
        return _resample(p / max(np.percentile(p, 80), 1e-6))
    a_twi = across(y0 + 0.2 * L, y1 - 0.2 * L)
    a_bot = across(y1 + 0.5 * L, y1 + 2.0 * L)
    con = gs.contrast[sel]
    sc = [twi["ratio"], float(twi["flush"]), sb / w, twi["s_twi"] / w, L / w,
          float(np.nanmedian(con)) if con.size else 0.0, float(np.clip(twi["s_bottom"] - twi["s_twi"], 0, None) / w)]
    return np.concatenate([sc, along, a_twi, a_bot]).astype(np.float32)


def load_model(path: Path = MODEL_PATH):
    if not Path(path).is_file():
        return None
    try:
        import joblib

        return joblib.load(path)
    except Exception as e:
        log.warning("modelo del TWI no cargado: %s", e)
        return None


def predict_proba(model, feats) -> dict:
    p = model["model"].predict_proba(np.asarray(feats, float)[None])[0]
    out = {c: 0.0 for c in CLASSES}
    for c, v in zip(model["model"].classes_, p):
        out[str(c)] = float(v)
    return out


# ---------------------------------------------------------------------------
def synth_dataset(n_tires: int = 60, seed: int = 0, cache: bool = True):
    """Muchos neumáticos sintéticos aleatorios -> (X, y, grupos, mm). Cacheado en disco."""
    f = CACHE_DIR / f"twi_synth_{n_tires}_{seed}.npz"
    if cache and f.is_file():
        d = np.load(f)
        return d["X"], d["y"], d["g"], d["mm"]
    from ..pipeline_shadow import analyze_shadow
    from ..shadow import synth as S

    rng = np.random.default_rng(seed)
    X, Y, Gs, MM = [], [], [], []
    for t in range(n_tires):
        base = rng.uniform(0.9, 8.0)
        depth = tuple(float(np.clip(base + rng.normal(0, 0.5), 0.6, 8.5)) for _ in range(4))
        side = "left" if rng.random() < 0.5 else "right"
        shot = S.ShotSpec(theta_deg=rng.uniform(40, 65), curvature_deg=rng.uniform(0, 35), noise=rng.uniform(1, 4),
                          point_light_mm=None if rng.random() < 0.5 else rng.uniform(150, 400))
        spec = S.TreadSpec(depth_mm=depth, seed=int(seed * 1000 + t), dirt=int(rng.integers(0, 3)),
                           twi_v=rng.uniform(0.6, 0.8), groove_w_mm=rng.uniform(7.5, 10.5))
        s = S.make_shots(spec, shot, lights=("ambient", side))
        try:
            _, dbg = analyze_shadow(s["images"][side], ambient=s["images"]["ambient"], light=side,
                                    mask_json=s["mask_json"], save=False, use_model=False)
        except Exception as e:
            log.warning("sintético %d: %s", t, e)
            continue
        m = dbg["meas"][0]
        gt = s["gt"]["depth_mm_by_groove"]
        for i, g in enumerate(dbg["grooves"]):
            if i >= len(gt):
                break
            ft = features(m["shadows"][i], m["twis"][i], dbg["leds"][0], g, dbg["rect"].H)
            if ft is None:
                continue
            X.append(ft)
            Y.append(class_of_mm(gt[i]))
            Gs.append(t)
            MM.append(gt[i])
    X, Y, Gs, MM = np.array(X), np.array(Y), np.array(Gs), np.array(MM)
    if cache:
        f.parent.mkdir(parents=True, exist_ok=True)
        np.savez(f, X=X, y=Y, g=Gs, mm=MM)
    return X, Y, Gs, MM


def real_dataset(labels_csv: str | Path):
    """Etiquetas reales: labels.csv de dataset.export (gauge_mm manda sobre class_visual)."""
    import pandas as pd

    df = pd.read_csv(labels_csv)
    base = Path(labels_csv).parent
    X, Y, G = [], [], []
    for _, r in df.iterrows():
        y = class_of_mm(float(r["gauge_mm"])) if "gauge_mm" in r and str(r["gauge_mm"]) not in ("", "nan") else None
        if y is None and str(r.get("class_visual", "")) in CLASSES:
            y = str(r["class_visual"])
        fp = base / "features" / f"{r['crop_id']}.npy"
        if y is None or not fp.is_file():
            continue
        X.append(np.load(fp))
        Y.append(y)
        G.append(str(r.get("tire", r.get("photo", ""))))
    return np.array(X), np.array(Y), np.array(G)


def _make():
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    return make_pipeline(StandardScaler(), LogisticRegression(C=0.5, max_iter=3000, class_weight="balanced"))


def train(n_synth: int = 60, labels_csv: str | None = None, real_weight: float = 5.0, out: Path = MODEL_PATH):
    import joblib
    from sklearn.metrics import confusion_matrix

    Xs, ys, gs, _ = synth_dataset(n_synth)
    Xr, yr, gr = (real_dataset(labels_csv) if labels_csv else (np.zeros((0, Xs.shape[1])), np.array([]), np.array([])))
    report = {"n_synth": int(len(ys)), "n_real": int(len(yr)), "classes": list(CLASSES)}

    def cm(yt, yp):
        return confusion_matrix(yt, yp, labels=list(CLASSES)).tolist()

    # evaluación
    if len(yr) >= 20 and len(set(gr)) >= 2:  # deja fuera un neumático real cada vez
        pred = []
        for g in sorted(set(gr)):
            te = gr == g
            mdl = _make()
            Xtr = np.vstack([Xs, Xr[~te]])
            ytr = np.concatenate([ys, yr[~te]])
            wtr = np.concatenate([np.ones(len(ys)), np.full((~te).sum(), real_weight)])
            mdl.fit(Xtr, ytr, logisticregression__sample_weight=wtr)
            pred.append((np.where(te)[0], mdl.predict(Xr[te])))
        yp = np.empty(len(yr), dtype=object)
        for idx, p in pred:
            yp[idx] = p
        report["eval"] = "leave-one-tire-out (reales)"
        report["accuracy"] = float(np.mean(yp == yr))
        report["off_by_2plus"] = float(np.mean([abs(CLASSES.index(a) - CLASSES.index(b)) >= 2 for a, b in zip(yr, yp)]))
        report["confusion"] = cm(yr, yp)
    else:  # sin reales: validación por grupos en sintéticos (optimista: mismo dominio)
        from sklearn.model_selection import GroupKFold

        yp = np.empty(len(ys), dtype=object)
        for tr, te in GroupKFold(n_splits=5).split(Xs, ys, gs):
            mdl = _make().fit(Xs[tr], ys[tr])
            yp[te] = mdl.predict(Xs[te])
        report["eval"] = "GroupKFold sintéticos (optimista: no hay datos reales)"
        report["accuracy"] = float(np.mean(yp == ys))
        report["off_by_2plus"] = float(np.mean([abs(CLASSES.index(a) - CLASSES.index(b)) >= 2 for a, b in zip(ys, yp)]))
        report["confusion"] = cm(ys, yp)
    mdl = _make()
    X = np.vstack([Xs, Xr]) if len(yr) else Xs
    y = np.concatenate([ys, yr]) if len(yr) else ys
    w = np.concatenate([np.ones(len(ys)), np.full(len(yr), real_weight)])
    mdl.fit(X, y, logisticregression__sample_weight=w)
    w_model = 0.25 if len(yr) < 20 else float(min(0.6, 0.25 + len(yr) / 200))
    report["w_model"] = w_model
    out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": mdl, "w_model": w_model, "report": report}, out)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "twi_state_metrics.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="Entrena el clasificador del estado del TWI")
    ap.add_argument("--synth", type=int, default=60, help="nº de neumáticos sintéticos")
    ap.add_argument("--labels", default=None, help="labels.csv con etiquetas reales (dataset.export)")
    ap.add_argument("--real-weight", type=float, default=5.0)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(train(a.synth, a.labels, a.real_weight), indent=1))


if __name__ == "__main__":
    main()
