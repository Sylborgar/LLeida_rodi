"""vídeo -> fotogramas -> [coche, piezas, daños] -> daño->pieza -> agregación -> damages.json."""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from . import aggregate, assign, detect, export, gemini_scan, judge, models, video
from . import config as C

log = logging.getLogger("rodi.damage")
VIEW_AZ = {"front": 0, "right": 90, "back": 180, "left": 270}


def _contour(mask: np.ndarray) -> list[list[int]] | None:
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    c = cv2.approxPolyDP(c, 1.5, True)
    return c.reshape(-1, 2).tolist()


def save_judge_input(out_dir: Path, cands: list[dict], images: dict, kframes=(), kresults=()) -> None:
    """Lo que ven el juez y el escáner Gemini (para repetirlos sin YOLO: scripts/eval_damage.py)."""
    import copy
    import pickle

    used = {v["frame"] for g in cands for v in [g["_best"], *g.get("_views", [])]}
    kres = [{"car_area": r["car_area"],
             "parts": [{**{k: v for k, v in p.items() if k != "mask"}, "mask_bits": np.packbits(p["mask"]),
                        "mask_shape": p["mask"].shape} for p in r["parts"]]} for r in kresults]
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "_judge_input.pkl", "wb") as f:
        pickle.dump({"cands": copy.deepcopy(cands), "images": {k: images[k] for k in used},
                     "kframes": list(kframes), "kresults": kres}, f)


def load_judge_input(out_dir: Path) -> tuple[list[dict], dict, list, list]:
    import pickle

    with open(Path(out_dir) / "_judge_input.pkl", "rb") as f:
        d = pickle.load(f)
    for r in d.get("kresults", []):
        for p in r["parts"]:
            n = int(np.prod(p["mask_shape"]))
            p["mask"] = np.unpackbits(p.pop("mask_bits"))[:n].reshape(p.pop("mask_shape")).astype(bool)
    return d["cands"], d["images"], d.get("kframes", []), d.get("kresults", [])


def session_id(video_path: str | Path) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", Path(video_path).stem)[:40]
    return f"{stem}_{datetime.now():%Y%m%d_%H%M%S}"


def run(video_path: str | Path, out_dir: str | Path, session: str | None = None, fps: float = C.SAMPLE_FPS,
        conf: float = C.DAMAGE_CONF, scales: tuple[int, ...] = C.DAMAGE_SCALES,
        use_judge: bool | None = None, demo_marks: bool = C.JUDGE_DEMO_BLACK_MARKS, debug: bool = False, raw: bool = False,
        progress: Callable[[int, int], None] | None = None) -> dict:
    """Ejecuta el pipeline completo y escribe la sesión en out_dir. Devuelve damages.json."""
    t0 = time.time()
    video_path, out_dir = Path(video_path), Path(out_dir)
    session = session or out_dir.name
    warnings: list[str] = []

    if use_judge is None:
        use_judge = judge.enabled()
    elif use_judge and not judge.enabled():
        warnings.append("Jutge Gemini demanat però no disponible (falta GEMINI_API_KEY o DAMAGE_JUDGE=0).")
        use_judge = False
    scale = C.JUDGE_CONF_SCALE if use_judge else 1.0

    frames, info = video.extract_frames(video_path, fps=fps)
    if not frames:
        warnings.append("No s'ha pogut extreure cap fotograma nítid del vídeo.")
    has_parts = models.parts_model() is not None
    if not has_parts:
        warnings.append("Sense model de peces: peça estimada per posició; el costat esquerre/dret no és fiable.")
    if models.car_model() is None and not has_parts:
        warnings.append("Sense model de cotxe: no es filtren deteccions fora del vehicle.")

    results = []
    for i, f in enumerate(frames):
        res = detect.detect_frame(f.img, conf, scales, scale)
        f.part_azimuth = video.azimuth_from_parts(res["parts"])
        results.append(res)
        if progress:
            progress(i + 1, len(frames))
    direction = video.assign_azimuths(frames) if has_parts else "?"
    if has_parts and direction == "?":
        warnings.append("No s'ha pogut estimar l'orientació de la càmera amb les peces; s'usa el temps.")

    dets, images = [], {}
    for f, res in zip(frames, results):
        h, w = f.img.shape[:2]
        for d in res["damages"]:
            part, overlap, how = assign.assign_part(d, res["parts"], f.img.shape, f.azimuth_deg)
            cls, cf, rel = assign.check_class(d["class"], d["conf"], part)
            d["part"] = part
            why = ("class_part" if cls is None else "plate" if assign.near_plate(d, res["parts"])
                   else "relabel_conf" if cf < C.CLASS_MIN_CONF.get(cls, conf) * scale else None)
            if why:
                d["dropped"] = why
                res["dropped"].append(d)
                continue
            x1, y1, x2, y2 = d["bbox"]
            dets.append({"frame": f.idx, "t": f.t, "azimuth": f.azimuth_deg, "part": part, "class": cls,
                         "conf": cf, "bbox": d["bbox"], "uv": ((x1 + x2) / 2 / w, (y1 + y2) / 2 / h),
                         "area": d["area"], "overlap": overlap, "assign": how, "relabeled_from": rel,
                         "contour": _contour(d["mask"])})
            images[f.idx] = f.img
            if raw:
                print(f"  f{f.idx:5d} t={f.t:5.1f}s az={f.azimuth_deg:5.0f} {cls:13s} {cf:.2f} "
                      f"-> {part} ({how}{', era ' + rel if rel else ''})")

    for res in results:  # el overlay de debug enseña los descartados en gris
        res["damages"] = [d for d in res["damages"] if "dropped" not in d]
    rejected: list[dict] = []
    if use_judge:
        cands = aggregate.group(dets, min_score=C.JUDGE_CANDIDATE_MIN_SCORE, max_damages=C.JUDGE_MAX_CANDIDATES)
        kidx = gemini_scan.keyframes(frames, results) if C.GEMINI_SCAN_ENABLED else []
        save_judge_input(out_dir, cands, images, [frames[i] for i in kidx], [results[i] for i in kidx])
        groups, rejected, avisos = judge.judge(cands, images, demo=demo_marks)
        warnings.extend(avisos)
        if C.GEMINI_SCAN_ENABLED:  # lo que YOLO no ve (rayadas finas, marcas negras de la demo...)
            found, imgs, avisos = gemini_scan.scan(frames, results, demo=demo_marks)
            images.update(imgs)
            warnings.extend(avisos)
            groups += found
        groups = aggregate.renumber(groups, C.MAX_DAMAGES)
    else:
        groups = aggregate.group(dets)

    # Vistas generales para la portada del informe: la más centrada en cada lado con el coche grande
    views = {}
    if frames:
        for k, az in VIEW_AZ.items():
            def score(fr_res):
                fr, res = fr_res
                da = abs((fr.azimuth_deg - az + 180) % 360 - 180)
                return (res["car_area"] or 0.3) - da / 90
            fr, res = max(zip(frames, results), key=score)
            if abs((fr.azimuth_deg - az + 180) % 360 - 180) <= 35:
                views[k] = fr.img

    if debug:
        dbg = out_dir / "frames_debug"
        dbg.mkdir(parents=True, exist_ok=True)
        for f, res in zip(frames, results):
            cv2.imwrite(str(dbg / f"f{f.idx:05d}.jpg"), export.debug_overlay(f.img, res, f.azimuth_deg, f.t),
                        [cv2.IMWRITE_JPEG_QUALITY, 80])

    meta = {**info, "frame_wh": [frames[0].img.shape[1], frames[0].img.shape[0]] if frames else None,
            "direction": direction, "raw_detections": len(dets),
            "dropped": sum(len(r["dropped"]) for r in results),
            "azimuth_source": "parts" if has_parts and direction != "?" else "time",
            "processing_s": round(time.time() - t0, 1), "scales": list(scales),
            "judge": {"enabled": use_judge, "model": C.JUDGE_MODEL if use_judge else None,
                      "demo_black_marks": bool(use_judge and demo_marks),
                      "candidates": len(groups) + len(rejected) if use_judge else None,
                      "rejected": len(rejected) if use_judge else None}}
    doc = export.write_session(out_dir, session, video_path.name, groups, images, views,
                               models.names(), warnings, meta, rejected=rejected)
    log.info("%s: %d daños (%d detecciones crudas) en %.0f s", session, len(doc["damages"]), len(dets),
             meta["processing_s"])
    return doc
