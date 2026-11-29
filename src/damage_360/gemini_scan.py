"""Gemini como segundo detector: revisa ~12 fotogramas clave alrededor del coche.

El detector YOLO casi no ve rayadas finas, picotazos ni marcas negras simuladas, y el juez solo
puede filtrar lo que YOLO propone. Aquí Gemini mira directamente fotogramas repartidos por la
vuelta (uno cada ~30° de azimut, el más nítido y con el coche más grande) y devuelve cajas
(box_2d en 0-1000). La pieza sale del modelo de piezas en ese fotograma (acierta el lado del
coche); si no hay, se usa la que dice Gemini.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, Field

from . import config as C
from . import gemini_client as GC
from .judge import DEMO_RULE, Pieza, _jpeg

log = logging.getLogger("rodi.damage")

TipoDano = Literal["scratch", "dent", "crack", "glass_shatter", "lamp_broken", "tire_flat"]


class Hallazgo(BaseModel):
    box_2d: list[int] = Field(description="[ymin, xmin, ymax, xmax] del daño, normalizado 0-1000")
    tipo: TipoDano
    pieza: Pieza
    confianza: float = Field(ge=0, le=1)
    motivo: str = Field(description="una frase en castellano: qué se ve exactamente")


class Hallazgos(BaseModel):
    danos: list[Hallazgo] = Field(description="lista vacía si no hay daños claros")


PROMPT = """Eres perito de carrocería en la recepción de un taller. Esta imagen es un fotograma de un vídeo
360° del coche grabado con un móvil (resolución baja, puede haber desenfoque y reflejos).

Lista SOLO los daños reales y claramente visibles en el coche: rayadas, golpes/abolladuras, grietas o
piezas rotas/desencajadas, cristales rotos, faros/pilotos rotos, ruedas pinchadas, rozaduras en llantas,
pintura desconchada o quemada por el sol. Para cada uno da su caja box_2d [ymin, xmin, ymax, xmax] en
escala 0-1000 sobre esta imagen, ajustada al daño (no a toda la pieza).

Sé escéptico: la mayoría de coches tienen pocos daños. NO son daños: juntas y rendijas entre piezas,
bordes del portón y de las puertas, líneas de diseño y nervios de la chapa, molduras y gomas, reflejos
(cielo, árboles, edificios, luces, personas, el propio móvil), brillos, sombras, gotas, polvo, logotipos,
letras, la matrícula y su marco, rejillas, sensores, el dibujo de la llanta y el fondo (suelo, otros coches).
Un golpe exige ver la chapa deformada (el reflejo se dobla en un punto). Si no hay nada claro, lista vacía.
La persona que graba se refleja en la chapa (sobre todo en puertas y aletas de coches claros): esa
silueta oscura, y el móvil que sostiene, deforman el reflejo y parecen un golpe, pero NO lo son.
{demo}
La pieza: izquierda/derecha = las del conductor sentado dentro. Responde solo con el JSON."""


def keyframes(frames, results, n: int = C.GEMINI_SCAN_FRAMES) -> list[int]:
    """Índices (en `frames`) de ~n fotogramas repartidos por azimut: el mejor de cada sector."""
    if not frames:
        return []
    width = 360 / n
    best: dict[int, tuple[float, int]] = {}
    for i, (f, r) in enumerate(zip(frames, results)):
        b = int((f.azimuth_deg % 360) // width)
        s = (r["car_area"] or 0.3) * f.sharpness ** 0.25
        if b not in best or s > best[b][0]:
            best[b] = (s, i)
    return sorted(i for _, i in best.values())


def _part_at(cx: float, cy: float, parts: list[dict], fallback: str) -> str:
    """Pieza del modelo de piezas que contiene el punto (la más pequeña), o la de Gemini."""
    hit = []
    for p in parts:
        m = p.get("mask")
        if m is not None and 0 <= int(cy) < m.shape[0] and 0 <= int(cx) < m.shape[1] and m[int(cy), int(cx)]:
            hit.append(p)
    if not hit:
        hit = [p for p in parts if p["bbox"][0] <= cx <= p["bbox"][2] and p["bbox"][1] <= cy <= p["bbox"][3]]
    return min(hit, key=lambda p: p["area"])["part"] if hit else fallback


def _scan_one(img, demo: bool):
    prompt = PROMPT.format(demo=DEMO_RULE if demo else "")
    try:
        h, m = GC.generate([_jpeg(img, 1024)], prompt, Hallazgos)
        return h, m, None
    except Exception as e:
        log.warning("gemini_scan: fotograma falló: %s", e)
        return None, None, str(e)


def scan(frames, results, demo: bool = False) -> tuple[list[dict], dict[int, object], list[str]]:
    """Devuelve (grupos con el mismo formato que aggregate.group, imágenes usadas, avisos)."""
    idx = keyframes(frames, results)
    if not idx:
        return [], {}, []
    with ThreadPoolExecutor(max_workers=C.JUDGE_WORKERS) as ex:
        res = list(ex.map(lambda i: _scan_one(frames[i].img, demo), idx))
    for k, (h, _, _) in enumerate(res):  # reintento de uno en uno
        if h is None:
            time.sleep(C.JUDGE_RETRY_WAIT_S)
            res[k] = _scan_one(frames[idx[k]].img, demo)
    finds, images, fallos = [], {}, 0
    for i, (h, modelo, err) in zip(idx, res):
        if h is None:
            fallos += 1
            continue
        f, r = frames[i], results[i]
        H, W = f.img.shape[:2]
        for d in h.danos:
            if d.confianza < C.JUDGE_MIN_CONF_CLASS.get(d.tipo, C.GEMINI_SCAN_MIN_CONF) or len(d.box_2d) != 4:
                continue
            y1, x1, y2, x2 = [v / 1000 for v in d.box_2d]
            if x2 <= x1 or y2 <= y1 or (x2 - x1) * (y2 - y1) > C.MAX_DAMAGE_AREA * 2:
                continue
            bbox = [x1 * W, y1 * H, x2 * W, y2 * H]
            cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
            part = _part_at(cx, cy, r["parts"], d.pieza)
            finds.append({"frame": f.idx, "t": f.t, "azimuth": f.azimuth_deg, "part": part, "class": d.tipo,
                          "conf": d.confianza, "bbox": bbox, "uv": (cx / W, cy / H),
                          "area": (x2 - x1) * (y2 - y1), "reason": d.motivo, "model": modelo,
                          "gemini_part": d.pieza})
            images[f.idx] = f.img
    # mismo daño visto en dos fotogramas clave -> uno (misma pieza y tipo)
    groups: dict[tuple, list[dict]] = {}
    for d in finds:
        groups.setdefault((d["part"], d["class"]), []).append(d)
    out = []
    for (part, cls), ds in groups.items():
        best = max(ds, key=lambda d: d["conf"])
        frames_ = sorted({d["frame"] for d in ds})
        out.append({"class": cls, "part": part, "confidence": round(best["conf"], 3),
                    "mean_conf": round(sum(d["conf"] for d in ds) / len(ds), 3), "n_frames": len(frames_),
                    "azimuth_deg": round(best["azimuth"], 1), "bbox_uv": [round(best["uv"][0], 3), round(best["uv"][1], 3)],
                    "frames": frames_, "time_s": [round(min(d["t"] for d in ds), 1), round(max(d["t"] for d in ds), 1)],
                    "assign": "gemini_scan", "relabeled_from": [], "score": best["conf"],
                    "_best": best, "_views": sorted(ds, key=lambda d: d["t"])[:C.VIEWS_PER_DAMAGE],
                    "judge": {"verdict": "gemini_detected", "confidence": round(best["conf"], 2),
                              "reason": best["reason"], "model": best["model"]}})
    avisos = [f"Gemini no ha pogut revisar {fallos} fotograma(es) clau."] if fallos else []
    log.info("gemini_scan: %d fotogramas clave -> %d daños", len(idx), len(out))
    return out, images, avisos
