"""Agrupación temporal: el mismo daño visto en varios fotogramas -> un único daño."""
from __future__ import annotations

import math
from collections import defaultdict

from . import config as C


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _circ_mean(angles: list[float]) -> float:
    x = sum(math.cos(math.radians(a)) for a in angles)
    y = sum(math.sin(math.radians(a)) for a in angles)
    return math.degrees(math.atan2(y, x)) % 360


def frame_score(d: dict) -> float:
    """Calidad de una vista: confianza, daño centrado y de buen tamaño."""
    cx, cy = d["uv"]
    centered = max(0.0, 1 - _dist((cx, cy), (0.5, 0.5)) / 0.71)
    size = min(1.0, math.sqrt(d["area"] / 0.01))
    return d["conf"] * (0.5 + 0.5 * centered) * (0.4 + 0.6 * size)


def group(dets: list[dict], max_gap: float = C.GROUP_MAX_GAP_S, max_dist: float = C.GROUP_MAX_DIST,
          min_frames: int = C.MIN_FRAMES, max_damages: int = C.MAX_DAMAGES) -> list[dict]:
    """dets: detecciones ya asignadas a pieza ({frame, t, part, class, conf, uv, area, azimuth, ...}).

    1. Pistas por pieza: misma pieza, <= max_gap s y centro cercano (la clase puede variar
       entre vistas del mismo daño; se decide por votación ponderada por confianza).
    2. Se descartan pistas vistas en < min_frames fotogramas (reflejos, ruido).
    3. Pistas con la misma (pieza, clase) se funden: la ficha dice una vez "Ratllada a la porta X".
    """
    tracks: list[list[dict]] = []
    for d in sorted(dets, key=lambda d: d["t"]):
        best, bd = None, max_dist
        for tr in tracks:
            last = tr[-1]
            if last["part"] == d["part"] and 0 <= d["t"] - last["t"] <= max_gap:
                dd = _dist(last["uv"], d["uv"])
                if dd <= bd:
                    best, bd = tr, dd
        (best.append(d) if best is not None else tracks.append([d]))

    merged: dict[tuple, list[dict]] = defaultdict(list)
    for tr in tracks:
        if len({d["frame"] for d in tr}) < min_frames:
            continue
        votes: dict[str, float] = defaultdict(float)
        for d in tr:
            votes[d["class"]] += d["conf"]
        cls = max(votes, key=votes.get)
        if len({d["frame"] for d in tr}) < C.CLASS_MIN_FRAMES.get(cls, min_frames):
            continue
        merged[(tr[0]["part"], cls)].extend(tr)

    out = []
    for (part, cls), ds in merged.items():
        frames = sorted({d["frame"] for d in ds})
        same = [d for d in ds if d["class"] == cls] or ds
        best = max(same, key=frame_score)
        out.append({
            "class": cls, "part": part,
            "confidence": round(max(d["conf"] for d in same), 3),
            "mean_conf": round(sum(d["conf"] for d in same) / len(same), 3),
            "n_frames": len(frames),
            "azimuth_deg": round(_circ_mean([d["azimuth"] for d in ds]), 1),
            "bbox_uv": [round(best["uv"][0], 3), round(best["uv"][1], 3)],
            "frames": frames,
            "time_s": [round(min(d["t"] for d in ds), 1), round(max(d["t"] for d in ds), 1)],
            "assign": best.get("assign"),
            "relabeled_from": sorted({d["relabeled_from"] for d in ds if d.get("relabeled_from")}),
            "_best": best,
        })
    # ranking: confianza máxima reforzada por nº de vistas
    for g in out:
        g["score"] = round(g["confidence"] * math.sqrt(min(1.0, g["n_frames"] / 4)), 3)
    out = [g for g in out if g["score"] >= C.MIN_SCORE]
    out.sort(key=lambda g: g["score"], reverse=True)
    out = out[:max_damages]
    out.sort(key=lambda g: g["time_s"][0])  # numeración en el orden de la vuelta
    for i, g in enumerate(out, 1):
        g["id"] = i
    return out
