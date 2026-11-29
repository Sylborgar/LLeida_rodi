"""Salida de una sesión: damages.json, crops/ (fotos para visor e informe PDF), fitxa.txt."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from . import config as C

RED = (40, 40, 198)  # BGR de #c62828, como el informe de ejemplo
JPEG = [cv2.IMWRITE_JPEG_QUALITY, 90]


def _hex_bgr(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)


def _mark(img: np.ndarray, bbox, num: int, scale: float = 1.0, contour=None) -> np.ndarray:
    """Elipse roja alrededor del daño + chapa numerada (estilo del informe)."""
    out = img.copy()
    x1, y1, x2, y2 = bbox
    cx, cy = int((x1 + x2) / 2), int((y1 + y2) / 2)
    ax = max(int((x2 - x1) * 0.75), int(14 * scale))
    ay = max(int((y2 - y1) * 0.75), int(14 * scale))
    th = max(2, int(2 * scale))
    if contour is not None and len(contour) >= 3:
        ov = out.copy()
        cv2.fillPoly(ov, [np.asarray(contour, np.int32)], RED)
        out = cv2.addWeighted(ov, 0.25, out, 0.75, 0)
    cv2.ellipse(out, (cx, cy), (ax, ay), 0, 0, 360, RED, th, cv2.LINE_AA)
    r = int(11 * scale)
    bx, by = int(cx + ax * 0.71), int(cy - ay * 0.71)
    bx, by = min(max(bx, r + 1), out.shape[1] - r - 1), min(max(by, r + 1), out.shape[0] - r - 1)
    cv2.circle(out, (bx, by), r, RED, -1, cv2.LINE_AA)
    cv2.circle(out, (bx, by), r, (255, 255, 255), max(1, th // 2), cv2.LINE_AA)
    txt = str(num)
    fs = 0.5 * scale
    (tw, tht), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fs, max(1, th // 2))
    cv2.putText(out, txt, (bx - tw // 2, by + tht // 2), cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 255),
                max(1, th // 2), cv2.LINE_AA)
    return out


def _zoom(img: np.ndarray, bbox, num: int, contour=None, out_w: int = 640) -> np.ndarray:
    """Ampliación de la zona: recorte ~3x el daño, reescalado a out_w px de ancho."""
    h, w = img.shape[:2]
    x1, y1, x2, y2 = bbox
    side = max(3 * max(x2 - x1, y2 - y1), 0.22 * min(h, w))
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    a, b = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
    c, d = int(min(w, cx + side / 2)), int(min(h, cy + side / 2))
    crop = img[b:d, a:c]
    s = out_w / max(1, crop.shape[1])
    crop = cv2.resize(crop, (out_w, max(1, round(crop.shape[0] * s))), interpolation=cv2.INTER_CUBIC)
    bb = [(x1 - a) * s, (y1 - b) * s, (x2 - a) * s, (y2 - b) * s]
    cont = None if contour is None else [[(x - a) * s, (y - b) * s] for x, y in contour]
    return _mark(crop, bb, num, scale=2.0, contour=cont)


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def fitxa_text(doc: dict) -> str:
    lines = ["FITXA D'ENTRADA - DANYS DETECTATS",
             f"Vídeo: {doc['video']} · Sessió: {doc['session']} · {doc['created_at'][:16].replace('T', ' ')}", ""]
    if not doc["damages"]:
        lines.append("No s'han detectat danys amb prou confiança.")
    for d in doc["damages"]:
        t0, t1 = d["time_s"]
        lines.append(f"{d['id']} {d['label_ca']} {C.part_phrase_ca(d['part'])}"
                     f"   (confiança {round(d['confidence'] * 100)} %, {d['n_frames']} fotogrames, "
                     f"{_mmss(t0)}-{_mmss(t1)})")
    if doc.get("warnings"):
        lines += ["", "Avisos:"] + [f"- {w}" for w in doc["warnings"]]
    return "\n".join(lines) + "\n"


def write_session(out_dir: Path, session: str, video: str, groups: list[dict], images: dict[int, np.ndarray],
                  views: dict[str, np.ndarray], model_names: dict, warnings: list[str], meta: dict,
                  rejected: list[dict] | None = None) -> dict:
    """Escribe todo y devuelve el documento damages.json."""
    out_dir = Path(out_dir)
    crops = out_dir / "crops"
    crops.mkdir(parents=True, exist_ok=True)
    damages = []
    for g in groups:
        best = g["_best"]
        img = images[best["frame"]]
        n = g["id"]
        base = f"dmg_{n:03d}"
        cv2.imwrite(str(crops / f"{base}.jpg"), _mark(img, best["bbox"], n, 1.4, best.get("contour")), JPEG)
        cv2.imwrite(str(crops / f"{base}_zoom.jpg"), _zoom(img, best["bbox"], n, best.get("contour")), JPEG)
        shots = []
        for k, v in enumerate(g.get("_views", [best]), 1):  # el mismo daño en varios fotogramas
            name = f"crops/{base}_v{k}.jpg"
            cv2.imwrite(str(out_dir / name), _mark(images[v["frame"]], v["bbox"], n, 1.4, v.get("contour")), JPEG)
            shots.append({"image": name, "frame": v["frame"], "time_s": round(v["t"], 1),
                          "confidence": round(v["conf"], 3), "best": v is best})
        damages.append({
            "id": n, "class": g["class"], "label_ca": C.CLASS_CA.get(g["class"], g["class"]),
            "part": g["part"], "part_ca": C.PART_CA.get(g["part"], g["part"]),
            "side": C.part_side(g["part"]),
            "label_es": C.CLASS_ES.get(g["class"], g["class"]), "part_es": C.PART_ES.get(g["part"], g["part"]),
            "confidence": g["confidence"], "n_frames": g["n_frames"],
            "azimuth_deg": g["azimuth_deg"], "bbox_uv": g["bbox_uv"],
            "best_frame": f"crops/{base}.jpg",
            "frames": g["frames"],
            # extra (informe / visor)
            "zoom_frame": f"crops/{base}_zoom.jpg",
            "shots": shots,
            "time_s": g["time_s"], "mean_conf": g["mean_conf"], "score": g["score"],
            "color": C.CLASS_COLOR.get(g["class"], "#e4572e"),
            "meshes": C.PART_TO_MESH.get(g["part"], []),
            "assign": g["assign"], "relabeled_from": g["relabeled_from"],
            "model_confidence": g.get("model_confidence", g["confidence"]),
            "judge": g.get("judge"),
        })
    # Descartados por el juez: se guardan con su foto y el motivo (transparencia / depuración)
    rej_out = []
    for i, g in enumerate(rejected or [], 1):
        best = g["_best"]
        name = f"crops/rej_{i:03d}.jpg"
        cv2.imwrite(str(out_dir / name), _mark(images[best["frame"]], best["bbox"], i, 1.4, best.get("contour")), JPEG)
        rej_out.append({"class": g["class"], "part": g["part"], "label_es": C.CLASS_ES.get(g["class"], g["class"]),
                        "part_es": C.PART_ES.get(g["part"], g["part"]), "confidence": g["confidence"],
                        "time_s": g["time_s"], "image": name, "judge": g.get("judge")})
    view_paths = {}
    for k, im in views.items():
        cv2.imwrite(str(crops / f"view_{k}.jpg"), im, JPEG)
        view_paths[k] = f"crops/view_{k}.jpg"
    doc = {"session": session, "video": video, "created_at": datetime.now().isoformat(timespec="seconds"),
           "models": model_names, "damages": damages, "warnings": warnings,
           "views": view_paths, "meta": meta, "rejected": rej_out}
    (out_dir / "damages.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "fitxa.txt").write_text(fitxa_text(doc), encoding="utf-8")
    return doc


def debug_overlay(img: np.ndarray, res: dict, az: float, t: float) -> np.ndarray:
    """Overlay de un fotograma: piezas (contorno gris), daños aceptados (color) y descartados (gris)."""
    out = img.copy()
    for p in res["parts"]:
        cs, _ = cv2.findContours(p["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(out, cs, -1, (200, 200, 200), 1)
        cx, cy = map(int, p["centroid"])
        cv2.putText(out, p["part"], (cx - 30, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
    for d in res["dropped"]:
        x1, y1, x2, y2 = map(int, d["bbox"])
        cv2.rectangle(out, (x1, y1), (x2, y2), (128, 128, 128), 1)
        cv2.putText(out, f"{d['class']} {d['conf']:.2f} x{d['dropped']}", (x1, y1 - 3),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (160, 160, 160), 1, cv2.LINE_AA)
    for d in res["damages"]:
        x1, y1, x2, y2 = map(int, d["bbox"])
        col = _hex_bgr(C.CLASS_COLOR.get(d["class"], "#ff0000"))
        cv2.rectangle(out, (x1, y1), (x2, y2), col, 2)
        cv2.putText(out, f"{d['class']} {d['conf']:.2f} @{d.get('part', '?')}", (x1, y1 - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 2, cv2.LINE_AA)
    cv2.putText(out, f"t={t:.1f}s az={az:.0f}", (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2, cv2.LINE_AA)
    return out
