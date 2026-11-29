"""Depth Anything V2 Small en CPU (se carga una sola vez por proceso).

Salida: profundidad INVERSA relativa (más alto = más cerca), escala y desplazamiento desconocidos.
Nunca es mm: la escala la pone el TWI (depth/scale.py).
"""
from __future__ import annotations

import threading
import time

import numpy as np

from ..config import DEPTH_MODEL_ID

_lock = threading.Lock()
_model = None
_processor = None


def load():
    """Carga modelo y procesador (idempotente). Llamar en el arranque del servicio."""
    global _model, _processor
    with _lock:
        if _model is None:
            import torch
            from transformers import AutoImageProcessor, AutoModelForDepthEstimation

            torch.set_num_threads(max(1, torch.get_num_threads()))
            _processor = AutoImageProcessor.from_pretrained(DEPTH_MODEL_ID)
            _model = AutoModelForDepthEstimation.from_pretrained(DEPTH_MODEL_ID).eval()
    return _model, _processor


def predict(img_bgr: np.ndarray, input_size: int = 518) -> tuple[np.ndarray, float]:
    """Devuelve (mapa float32 del tamaño de la imagen, segundos de inferencia)."""
    import torch
    import torch.nn.functional as F

    model, proc = load()
    rgb = np.ascontiguousarray(img_bgr[:, :, ::-1])  # strides negativos: torch no los acepta
    size = int(input_size) // 14 * 14
    t0 = time.perf_counter()
    inputs = proc(images=rgb, return_tensors="pt", size={"height": size, "width": size},
                  keep_aspect_ratio=True, ensure_multiple_of=14)
    with torch.inference_mode():
        pred = model(**inputs).predicted_depth  # (1, h, w)
    pred = F.interpolate(pred[:, None], size=img_bgr.shape[:2], mode="bicubic", align_corners=False)
    out = pred[0, 0].cpu().numpy().astype(np.float32)
    return out, time.perf_counter() - t0


def tire_mask_from_depth(depth: np.ndarray) -> np.ndarray:
    """La rueda es el objeto más cercano y grande: Otsu sobre la profundidad + mayor componente."""
    import cv2

    d = depth - depth.min()
    d = (255 * d / max(float(d.max()), 1e-6)).astype(np.uint8)
    _, m = cv2.threshold(d, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    n, lab, st, _ = cv2.connectedComponentsWithStats((m > 0).astype(np.uint8))
    if n <= 1:
        return np.zeros(depth.shape, bool)
    i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    mask = (lab == i).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    return mask > 0
