"""Extracción de fotogramas útiles de un vídeo 360° y azimut de cada uno."""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

try:  # como src.damage_360 (CLI) o como damage_360 (uvicorn --app-dir src)
    from ..read_flanc.calidad import nitidez_por_bloques
except ImportError:
    from read_flanc.calidad import nitidez_por_bloques
from . import config as C

log = logging.getLogger("rodi.damage")


@dataclass
class Frame:
    idx: int                 # índice del fotograma en el vídeo original
    t: float                 # segundos
    img: np.ndarray          # BGR, lado largo <= MAX_SIDE
    sharpness: float
    azimuth_deg: float = 0.0
    azimuth_src: str = "time"            # time | parts | interp
    part_azimuth: float | None = None    # estimación por piezas (antes de suavizar)
    extra: dict = field(default_factory=dict)


def _resize(img: np.ndarray, max_side: int) -> np.ndarray:
    h, w = img.shape[:2]
    s = max_side / max(h, w)
    return cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img


def extract_frames(path: str | Path, fps: float = C.SAMPLE_FPS, max_side: int = C.MAX_SIDE,
                   blur_min: float = C.BLUR_MIN) -> tuple[list[Frame], dict]:
    """Muestrea ~fps fotogramas/s, descarta los borrosos y pone el azimut por tiempo.

    Borroso = nitidez < max(blur_min, 0.5 * mediana del vídeo): relativo, porque la nitidez
    absoluta depende mucho de la resolución de cada móvil.
    """
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"No se puede abrir el vídeo {path}")
    vfps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    step = max(1, round(vfps / fps))
    frames: list[Frame] = []
    i = 0
    while True:
        if not cap.grab():
            break
        if i % step == 0:
            ok, img = cap.retrieve()
            if ok:
                img = _resize(img, max_side)
                g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                frames.append(Frame(i, i / vfps, img, nitidez_por_bloques(g)))
        i += 1
    cap.release()
    dur = (n or i) / vfps
    info = {"fps": vfps, "n_frames": n or i, "duration_s": round(dur, 2), "sampled": len(frames)}
    if not frames:
        return [], info
    med = float(np.median([f.sharpness for f in frames]))
    thr = max(blur_min, 0.5 * med)
    kept = [f for f in frames if f.sharpness >= thr]
    for f in kept:
        f.azimuth_deg = 360.0 * f.t / max(dur, 1e-6)
    info.update(blur_threshold=round(thr, 1), kept=len(kept))
    log.info("%s: %d fotogramas muestreados, %d nítidos (umbral %.1f)", Path(path).name, len(frames), len(kept), thr)
    return kept, info


def _circ_mean(angles: list[float], weights: list[float]) -> float | None:
    if not angles or sum(weights) <= 0:
        return None
    a = np.radians(angles)
    x, y = float(np.dot(weights, np.cos(a))), float(np.dot(weights, np.sin(a)))
    if math.hypot(x, y) < 1e-6 * sum(weights):
        return None
    return math.degrees(math.atan2(y, x)) % 360


def azimuth_from_parts(parts: list[dict]) -> float | None:
    """Azimut de la cámara según las piezas visibles (media circular ponderada por área·conf)."""
    ang, w = [], []
    for p in parts:
        a = C.PART_AZIMUTH.get(p["part"])
        if a is not None:
            ang.append(a)
            w.append(p["area"] * p["conf"])
    return _circ_mean(ang, w)


def assign_azimuths(frames: list[Frame], radius: int = C.AZIMUTH_SMOOTH) -> str:
    """Suaviza el azimut por piezas y rellena huecos; si no hay piezas se queda el temporal.

    Devuelve el sentido de giro detectado ('cw' = delante -> derecha -> detrás, 'ccw', '?').
    """
    est = [f.part_azimuth for f in frames]
    if sum(e is not None for e in est) < max(3, len(frames) // 5):
        return "?"
    for i, f in enumerate(frames):
        win = [est[j] for j in range(max(0, i - radius), min(len(frames), i + radius + 1)) if est[j] is not None]
        m = _circ_mean(win, [1.0] * len(win))
        if m is not None:
            f.azimuth_deg, f.azimuth_src = m, "parts"
    # huecos: interpolación circular entre vecinos con estimación
    known = [i for i, f in enumerate(frames) if f.azimuth_src == "parts"]
    for i, f in enumerate(frames):
        if f.azimuth_src == "parts":
            continue
        prev = max((k for k in known if k < i), default=None)
        nxt = min((k for k in known if k > i), default=None)
        ref = [k for k in (prev, nxt) if k is not None]
        if len(ref) == 2:
            a0, a1 = frames[prev].azimuth_deg, frames[nxt].azimuth_deg
            d = (a1 - a0 + 180) % 360 - 180
            f.azimuth_deg = (a0 + d * (i - prev) / (nxt - prev)) % 360
        else:
            f.azimuth_deg = frames[ref[0]].azimuth_deg
        f.azimuth_src = "interp"
    # sentido de giro: signo de la suma de incrementos
    steps = [((frames[b].azimuth_deg - frames[a].azimuth_deg + 180) % 360 - 180)
             for a, b in zip(known, known[1:])]
    s = sum(steps)
    return "cw" if s > 30 else "ccw" if s < -30 else "?"
