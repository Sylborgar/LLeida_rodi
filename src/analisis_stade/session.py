"""Una rueda completa: una foto (con sus luces) en cada TWI -> desgaste alrededor de la rueda.

Cada posición se mide con su propio TWI (escala local), así que las posiciones se pueden comparar entre
sí: es la forma fiable de ver el desgaste irregular a lo largo de la banda con fotos de móvil.

Patrones:
  - plano (flat spot): una posición claramente más gastada que el resto -> bloqueo de frenos / ABS
  - cupping (ondulación): posiciones alternas altas/bajas -> amortiguadores / equilibrado
  - irregular: variación grande sin patrón claro
  - feathering: diferencia sistemática luz izquierda - derecha -> convergencia (alineación)
  - lateral / presión: con la media de todas las posiciones (wear_map.diagnose)

Carpeta de sesión (CLI --session): ficheros `p<N>_<luz>.<ext>`, luz ∈ amb|ambient|left|izq|right|der,
p. ej. p1_amb.jpg, p1_left.jpg, p1_right.jpg, p2_amb.jpg, ...
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from . import config as C
from .config import status_for
from .pipeline_shadow import ZONES, analyze_shadow_safe
from .wear_map import MSG, diagnose

MSG_CIRC = {
    "plano": "Plano en la banda (una zona mucho más gastada): revisar frenos/ABS (bloqueo de rueda)",
    "cupping": "Ondulación (cupping): revisar amortiguadores y equilibrado",
    "irregular_circ": "Desgaste irregular alrededor de la rueda: revisar equilibrado, amortiguadores y frenos",
}
ROLE = {"amb": "ambient", "ambient": "ambient", "left": "left", "izq": "left", "l": "left",
        "right": "right", "der": "right", "r": "right"}


def scan_folder(folder: str | Path) -> list[dict]:
    """p<N>_<luz>.jpg -> [{position, ambient, lit, lit2, light, light2}]"""
    pos: dict[int, dict] = {}
    for f in sorted(Path(folder).iterdir()):
        m = re.match(r"p(?:os)?(\d+)[_-]([a-z]+)\.(jpe?g|png|webp)$", f.name, re.I)
        if not m or m.group(2).lower() not in ROLE:
            continue
        pos.setdefault(int(m.group(1)), {})[ROLE[m.group(2).lower()]] = str(f)
    out = []
    for p in sorted(pos):
        d = pos[p]
        lits = [k for k in ("left", "right") if k in d]
        if not lits:
            continue
        e = {"position": p, "ambient": d.get("ambient"), "lit": d[lits[0]], "light": lits[0]}
        if len(lits) == 2:
            e.update(lit2=d[lits[1]], light2=lits[1])
        out.append(e)
    return out


def circumferential(results: list[dict], diff_mm: float = 1.0, cup_mm: float = 0.5) -> dict:
    """Matriz posiciones × zonas y patrones alrededor de la rueda."""
    pos = [r.get("position") for r in results]
    M = np.array([[np.nan if r["depth_mm"].get(z) is None else r["depth_mm"][z] for z in ZONES] for r in results], float)
    patterns, recs, notes = [], [], []
    mean_pos = np.nanmean(M, 1)
    ok = np.isfinite(mean_pos)
    if ok.sum() >= 3:
        v = mean_pos[ok]
        med = float(np.median(v))
        rng = float(v.max() - v.min())
        low = np.where(ok)[0][np.argmin(v)]
        others = np.delete(v, np.argmin(v))
        # plano: la más baja está > diff por debajo de TODAS las demás
        if others.size and others.min() - v.min() >= diff_mm:
            patterns.append("plano")
            recs.append(MSG_CIRC["plano"])
            notes.append(f"posición {pos[low]}: {v.min():.1f} mm frente a {med:.1f} mm de mediana")
        elif ok.sum() >= 4:
            dv = np.diff(v - med)
            alt = np.mean(np.sign(dv[1:]) != np.sign(dv[:-1])) if dv.size >= 2 else 0
            amp = 0.5 * (np.percentile(v, 90) - np.percentile(v, 10))
            if alt >= 0.75 and amp >= cup_mm:
                patterns.append("cupping")
                recs.append(MSG_CIRC["cupping"])
                notes.append(f"posiciones alternas altas/bajas (±{amp:.1f} mm)")
            elif rng >= diff_mm:
                patterns.append("irregular_circ")
                recs.append(MSG_CIRC["irregular_circ"])
                notes.append(f"rango alrededor de la rueda {rng:.1f} mm")
    return {"positions": pos, "zones": list(ZONES),
            "matrix_mm": np.where(np.isfinite(M), np.round(M, 2), None).tolist(),
            "mean_by_position": [None if not np.isfinite(x) else round(float(x), 2) for x in mean_pos],
            "range_mm": None if ok.sum() < 2 else round(float(np.nanmax(mean_pos) - np.nanmin(mean_pos)), 2),
            "patterns": patterns, "recommendations": recs, "notes": notes}


def analyze_tire(positions: list[dict], markers=None, tire_position: str | None = None, tire_id: str = "tire",
                 out_dir=None, params=None, save: bool = True, mask_json: dict | None = None) -> dict:
    """positions: [{position, lit, ambient?, lit2?, light?, light2?, mask_json?}] (rutas o imágenes)."""
    out = Path(out_dir) if out_dir else C.RESULTS_DIR / tire_id
    per = []
    for e in positions:
        pid = f"{tire_id}_p{e['position']}"
        r = analyze_shadow_safe(e["lit"], ambient=e.get("ambient"), lit2=e.get("lit2"), light=e.get("light", "auto"),
                                light2=e.get("light2"), mask_json=e.get("mask_json", mask_json), photo_id=pid,
                                tire_position=tire_position, markers=markers, params=params,
                                out_dir=out / f"p{e['position']}" if save else None, save=save,
                                position=e["position"])
        per.append(r)
    res = aggregate(per, markers, tire_id, tire_position)
    if save:
        out.mkdir(parents=True, exist_ok=True)
        res["artifacts"]["circumferential_png"] = str(save_circumferential_png(res, out / "circumferential.png"))
        (out / "tire_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def aggregate(per: list[dict], markers=None, tire_id: str = "tire", tire_position: str | None = None) -> dict:
    """Resultados por posición -> resultado de la rueda (también lo usa la API)."""
    per = sorted(per, key=lambda r: (r.get("position") is None, r.get("position") or 0))
    circ = circumferential(per)
    # media por zona (todas las posiciones) -> patrones laterales / presión
    zmean = {}
    for i, z in enumerate(ZONES):
        col = [r["depth_mm"].get(z) for r in per if r["depth_mm"].get(z) is not None]
        zmean[z] = round(float(np.mean(col)), 2) if col else None
    zmin = {z: min([r["depth_mm"][z] for r in per if r["depth_mm"].get(z) is not None], default=None) for z in ZONES}
    diag = diagnose(zmean, None, markers)
    patterns = list(diag["wear_pattern"]) + circ["patterns"]
    recs = list(diag["recommendations"])
    feather = [r for r in per if "feathering" in (r.get("wear_pattern") or [])]
    if len(feather) >= max(2, len(per) // 2):
        patterns.append("feathering")
        recs.append("Feathering (nervios en diente de sierra): revisar la convergencia (alineación)")
    statuses = [r["status"] for r in per if r.get("status")]
    order = ["ilegal", "cambiar", "planificar", "correcto"]
    worst = min(statuses, key=order.index) if statuses else None
    recs = [m for m in recs if m not in (MSG["ilegal"], MSG["cambiar"], MSG["planificar"])]
    if worst in ("ilegal", "cambiar", "planificar"):
        recs.insert(0, MSG[worst])
    recs += circ["recommendations"]
    review = [f"p{r['position']}: {r['reason']}" for r in per if r.get("needs_review")]
    res = {"tire_id": tire_id, "tire_position": tire_position, "n_positions": len(per),
           "depth_mm_mean": zmean, "depth_mm_min": zmin, "status": worst,
           "wear_pattern": patterns, "recommendations": recs, "circumferential": circ,
           "confidence": round(float(np.mean([r["confidence"] for r in per])), 2) if per else 0.0,
           "needs_review": bool(review), "reason": "; ".join(review) or None,
           "positions": per, "model_version": per[0]["model_version"] if per else None, "artifacts": {}}
    return res


def save_circumferential_png(res: dict, path: Path) -> Path:
    """Mapa «desenrollado» de la rueda: filas = posiciones (TWI), columnas = A / CENTRO / B."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from .heatmap.render import matplotlib_cmap

    c = res["circumferential"]
    M = np.array([[np.nan if v is None else v for v in row] for row in c["matrix_mm"]], float)
    fig, ax = plt.subplots(1, 2, figsize=(10, 4.2), gridspec_kw={"width_ratios": [1.1, 1.6]})
    im = ax[0].imshow(M, cmap=matplotlib_cmap(), vmin=0, vmax=C.NEW_TIRE_MM, aspect="auto")
    ax[0].set_xticks(range(3), ["ZONA A", "CENTRO", "ZONA B"])
    ax[0].set_yticks(range(len(c["positions"])), [f"p{p}" for p in c["positions"]])
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            if np.isfinite(M[i, j]):
                ax[0].text(j, i, f"{M[i, j]:.1f}", ha="center", va="center", fontsize=9)
    ax[0].set_title("Profundidad por posición (mm)")
    fig.colorbar(im, ax=ax[0], fraction=0.05)
    ang = np.array(c["positions"], float)
    for j, z in enumerate(["ZONA A", "CENTRO", "ZONA B"]):
        ax[1].plot(ang, M[:, j], "o-", label=z)
    for y, col in ((1.6, "#c00"), (2.2, "#f80"), (4.0, "#cc0")):
        ax[1].axhline(y, color=col, ls="--", lw=1)
    ax[1].set_xlabel("posición alrededor de la rueda (TWI)")
    ax[1].set_ylabel("mm")
    ax[1].set_title(f"Alrededor de la rueda · patrones: {', '.join(c['patterns']) or 'ninguno'}")
    ax[1].legend(fontsize=8)
    ax[1].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path
