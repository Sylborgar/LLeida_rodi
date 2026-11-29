"""Proyección del mapa (espacio rectificado) sobre la foto original con H⁻¹."""
from __future__ import annotations

import cv2
import numpy as np

from ..geometry.rectify import TreadRectifier
from .render import colorize, upsample

ISO_LEVELS = (1.6, 3.0, 4.0)
ISO_COLORS = {1.6: (0, 0, 200), 3.0: (0, 140, 255), 4.0: (0, 230, 255)}  # BGR


def project_mm(grid, rect: TreadRectifier, img_shape):
    """Mapa en mm proyectado a la foto: (mm_img float32 con NaN fuera, máscara)."""
    mm_rect = upsample(grid, (rect.W, rect.H), keep_nan=True)
    mm_img, valid = rect.unrectify(mm_rect, img_shape, interp=cv2.INTER_LINEAR)
    mm_img = mm_img.astype(np.float32)
    valid = valid & np.isfinite(mm_img)
    mm_img[~valid] = np.nan
    return mm_img, valid


def overlay(img_bgr, grid, rect: TreadRectifier, alpha=0.45, zone_labels: dict | None = None,
            iso_levels=ISO_LEVELS, draw_outline=True, status_text: str | None = None,
            near_from: float | None = None) -> np.ndarray:
    mm_img, valid = project_mm(grid, rect, img_bgr.shape)
    heat = colorize(mm_img)[:, :, ::-1]
    out = img_bgr.copy()
    blend = cv2.addWeighted(heat, alpha, img_bgr, 1 - alpha, 0)
    out[valid] = blend[valid]
    # isolíneas
    for lv in iso_levels:
        below = ((np.nan_to_num(mm_img, nan=99) < lv) & valid).astype(np.uint8)
        cnts, _ = cv2.findContours(below, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(out, cnts, -1, ISO_COLORS.get(lv, (255, 255, 255)), 2, cv2.LINE_AA)
    if draw_outline:
        cv2.polylines(out, [rect.polygon()], True, (255, 255, 255), 2, cv2.LINE_AA)
    s = max(0.6, img_bgr.shape[1] / 1200)
    if near_from is not None:  # por encima de esta línea el mapa es solo orientativo
        xs = np.linspace(0, rect.W, 40)
        pts = rect.rect_to_img(np.stack([xs, np.full_like(xs, near_from)], 1)).astype(np.int32)
        cv2.polylines(out, [pts], False, (255, 255, 255), 2, cv2.LINE_AA)
        p0 = pts[0]
        cv2.putText(out, "zona de medida", (int(p0[0]) + 8, int(p0[1]) + int(26 * s)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6 * s, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(out, "solo orientativo", (int(p0[0]) + 8, int(p0[1]) - int(10 * s)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6 * s, (220, 220, 220), 2, cv2.LINE_AA)
    for name, (pt, mm) in (zone_labels or {}).items():
        if mm is None:
            continue
        txt = f"{name}: {mm:.1f} mm"
        x, y = int(pt[0]), int(pt[1])
        (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.7 * s, 2)
        cv2.rectangle(out, (x - tw // 2 - 4, y - th - 6), (x + tw // 2 + 4, y + 6), (0, 0, 0), -1)
        cv2.putText(out, txt, (x - tw // 2, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7 * s, (255, 255, 255), 2, cv2.LINE_AA)
    if status_text:
        cv2.rectangle(out, (0, 0), (img_bgr.shape[1], int(44 * s)), (0, 0, 0), -1)
        cv2.putText(out, status_text, (10, int(30 * s)), cv2.FONT_HERSHEY_SIMPLEX, 0.8 * s, (255, 255, 255), 2, cv2.LINE_AA)
    return out


def quad_overlay(img_bgr, rect: TreadRectifier, grooves=None) -> np.ndarray:
    """Overlay de control (H1): quad, franjas y surcos detectados sobre la foto."""
    out = img_bgr.copy()
    for q in rect.quads:
        cv2.polylines(out, [np.round(q).astype(np.int32)], True, (255, 200, 0), 1, cv2.LINE_AA)
    cv2.polylines(out, [np.round(rect.outer_quad).astype(np.int32)], True, (0, 255, 255), 2, cv2.LINE_AA)
    for g in grooves or []:
        ys = np.arange(0, rect.H, 8)
        xs = g.xs_by_row[ys] if g.xs_by_row is not None else np.full(ys.shape, g.x)
        pts = rect.rect_to_img(np.stack([xs, ys], 1)).astype(np.int32)
        col = {"zone_a": (255, 0, 255), "center": (0, 255, 0), "zone_b": (255, 128, 0)}[g.zone]
        cv2.polylines(out, [pts], False, col, 2, cv2.LINE_AA)
    return out
