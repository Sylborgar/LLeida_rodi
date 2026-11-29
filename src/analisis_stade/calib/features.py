"""Características por punto (surco, fila) para la calibración con el profundímetro.

Se calculan igual desde memoria (debug del pipeline) o desde disco (results/<photo_id>/).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .. import config as C

FEATURES = ["depth_twi_mm", "scale_a", "shadow_ratio", "twi_in_groove", "rf_bad", "rf_bald", "rf_normal",
            "rf_conf", "row_pos", "groove_width"]


@dataclass
class Ctx:
    rect_gray: np.ndarray
    per_groove_mm: np.ndarray       # filas × surcos
    row_centers: np.ndarray
    grooves: list[dict]             # details.grooves del resultado
    rf: dict | None
    rect_h: int
    homography: dict | None = None

    @classmethod
    def from_debug(cls, result: dict, debug: dict) -> "Ctx":
        G = debug["grid"]
        return cls(debug["rect_gray"], G["per_groove_mm"], G["row_centers"], result["details"]["grooves"],
                   result.get("rf_state"), debug["rect"].H, debug["rect"].to_json())

    @classmethod
    def from_disk(cls, photo_id: str, results_dir: Path | None = None) -> "Ctx":
        d = (results_dir or C.RESULTS_DIR) / photo_id
        res = json.loads((d / "result.json").read_text(encoding="utf-8"))
        grid = json.loads((d / "grid.json").read_text(encoding="utf-8"))
        gray = cv2.imread(str(d / "rect.png"), cv2.IMREAD_GRAYSCALE)
        pg = np.array([[np.nan if v is None else v for v in row] for row in grid["per_groove_mm"]], float)
        return cls(gray, pg, np.array(grid["row_centers_rect"]), res["details"]["grooves"], res.get("rf_state"),
                   gray.shape[0], grid["homography"])


def px_to_rect(ctx: Ctx, px_x: float, px_y: float) -> tuple[float, float]:
    from ..geometry.rectify import TreadRectifier

    r = TreadRectifier.from_json(ctx.homography).img_to_rect([[px_x, px_y]])[0]
    return float(r[0]), float(r[1])


def nearest_groove(ctx: Ctx, x_rect: float) -> int:
    return int(np.argmin([abs(g["x_rect"] - x_rect) for g in ctx.grooves]))


def point_features(ctx: Ctx, groove_idx: int | None, y_rect: float, x_rect: float | None = None) -> dict:
    if groove_idx is None:
        groove_idx = nearest_groove(ctx, x_rect)
    k = int(groove_idx)
    g = ctx.grooves[k]
    j = int(np.argmin(np.abs(ctx.row_centers - y_rect)))
    H, W = ctx.rect_gray.shape[:2]
    y0, y1 = int(max(0, y_rect - 20)), int(min(H, y_rect + 20))
    gx = int(round(g["x_rect"]))
    groove_i = float(np.median(ctx.rect_gray[y0:y1, max(0, gx - 2):gx + 3]))
    ribs = [float(np.median(ctx.rect_gray[y0:y1, max(0, int(r) - 4):int(r) + 5]))
            for r in (g.get("rib_left"), g.get("rib_right")) if r is not None]
    rib_i = float(np.median(ribs)) if ribs else np.nan
    rf = (ctx.rf or {}).get("global") or {}
    cls = rf.get("class")
    return {
        "depth_twi_mm": float(ctx.per_groove_mm[j, k]) if np.isfinite(ctx.per_groove_mm[j, k]) else np.nan,
        "scale_a": float(g.get("scale_a") or np.nan),
        "shadow_ratio": groove_i / rib_i if rib_i and np.isfinite(rib_i) and rib_i > 0 else np.nan,
        "twi_in_groove": float(bool((g.get("twi") or {}).get("found"))),
        "rf_bad": float(cls == "BAD_Tyres"), "rf_bald": float(cls == "BALD_Tyres"),
        "rf_normal": float(cls == "NORMAL_Tyres"), "rf_conf": float(rf.get("confidence") or 0.0),
        "row_pos": float(y_rect / ctx.rect_h),
        "groove_width": float(g.get("width_rect") or np.nan),
        "groove_idx": k, "zone": g.get("zone"),
    }


def zone_features(ctx: Ctx, zone: str, near_from: float) -> dict | None:
    """Media de las características de los surcos de la zona en las filas de medida."""
    ks = [i for i, g in enumerate(ctx.grooves) if g.get("zone") == zone]
    if not ks:
        return None
    ys = ctx.row_centers[ctx.row_centers >= near_from]
    rows = [point_features(ctx, k, y) for k in ks for y in ys]
    return {f: float(np.nanmean([r[f] for r in rows])) for f in FEATURES}
