"""Inferencia por fotograma: máscara del coche, piezas y daños (detecciones crudas)."""
from __future__ import annotations

import logging

import cv2
import numpy as np

from . import config as C
from . import models

log = logging.getLogger("rodi.damage")
COCO_VEHICLES = (2, 7)  # car, truck (los SUV a veces salen como truck)


def _masks(r, shape) -> list[np.ndarray]:
    """Máscaras booleanas al tamaño del fotograma."""
    if r.masks is None:
        return []
    h, w = shape[:2]
    out = []
    for m in r.masks.data.cpu().numpy():
        if m.shape != (h, w):
            m = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)
        out.append(m > 0.5)
    return out


def car_mask(img: np.ndarray) -> np.ndarray | None:
    """Mayor instancia car/truck del modelo COCO, o None."""
    m = models.car_model()
    if m is None:
        return None
    r = m.predict(img, imgsz=C.CAR_IMGSZ, conf=C.CAR_CONF, classes=list(COCO_VEHICLES),
                  device=C.DEVICE, retina_masks=True, verbose=False)[0]
    ms = _masks(r, img.shape)
    return max(ms, key=lambda x: x.sum()) if ms else None


def parts(img: np.ndarray) -> list[dict]:
    """Piezas visibles: [{part, conf, mask, bbox(px), centroid(px), area(frac)}]."""
    m = models.parts_model()
    if m is None:
        return []
    r = m.predict(img, imgsz=C.PARTS_IMGSZ, conf=C.PARTS_CONF, device=C.DEVICE,
                  retina_masks=True, verbose=False)[0]
    out, total = [], img.shape[0] * img.shape[1]
    for b, mk in zip(r.boxes, _masks(r, img.shape)):
        ys, xs = np.nonzero(mk)
        if len(xs) == 0:
            continue
        out.append({"part": C.canon_part(r.names[int(b.cls)]), "conf": float(b.conf), "mask": mk,
                    "bbox": [float(v) for v in b.xyxy[0]], "centroid": (float(xs.mean()), float(ys.mean())),
                    "area": len(xs) / total})
    return out


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    i = np.logical_and(a, b).sum()
    return float(i) / max(1, np.logical_or(a, b).sum())


def damages(img: np.ndarray, conf: float = C.DAMAGE_CONF, scales=C.DAMAGE_SCALES) -> list[dict]:
    """Daños en varias escalas, fusionando duplicados (misma clase, IoU>0.4 -> mayor conf)."""
    m = models.damage_model()
    found: list[dict] = []
    total = img.shape[0] * img.shape[1]
    for sz in scales:
        r = m.predict(img, imgsz=sz, conf=conf, device=C.DEVICE, retina_masks=True, verbose=False)[0]
        for b, mk in zip(r.boxes, _masks(r, img.shape)):
            cls = C.canon_class(r.names[int(b.cls)])
            d = {"class": cls, "conf": float(b.conf), "mask": mk, "bbox": [float(v) for v in b.xyxy[0]],
                 "area": float(mk.sum()) / total, "scale": sz}
            dup = next((e for e in found if e["class"] == cls and _iou(e["mask"], mk) > 0.4), None)
            if dup is None:
                found.append(d)
            elif d["conf"] > dup["conf"]:
                found[found.index(dup)] = d
    return found


def detect_frame(img: np.ndarray, conf: float = C.DAMAGE_CONF, scales=C.DAMAGE_SCALES,
                 conf_scale: float = 1.0) -> dict:
    """Todo lo de un fotograma. Los daños fuera del coche o diminutos se marcan como descartados."""
    car = car_mask(img)
    pts = parts(img)
    if pts:  # la unión de piezas completa la máscara COCO (de cerca COCO a veces falla)
        union = np.logical_or.reduce([p["mask"] for p in pts])
        car = union if car is None else np.logical_or(car, union)
    total = img.shape[0] * img.shape[1]
    car_area = float(car.sum()) / total if car is not None else None
    kept, dropped = [], []
    for d in damages(img, conf, scales):
        why = None
        if d["conf"] < C.CLASS_MIN_CONF.get(d["class"], conf) * conf_scale:
            why = "conf"
        elif d["area"] < C.MIN_DAMAGE_AREA:
            why = "small"
        elif d["area"] > C.MAX_DAMAGE_AREA:
            why = "too_big"
        elif car is not None:
            inside = np.logical_and(d["mask"], car).sum() / max(1, d["mask"].sum())
            d["inside_car"] = float(inside)
            if inside < C.MIN_INSIDE_CAR:
                why = "outside_car"
        (dropped if why else kept).append(d)
        if why:
            d["dropped"] = why
    return {"car_mask": car, "car_area": car_area, "parts": pts, "damages": kept, "dropped": dropped}
