"""Juez con Gemini: ¿cada candidato del detector es un daño real? Corrige tipo y pieza.

El detector (YOLO, entrenado con fotos de daños de cerca) da muchos falsos positivos en vídeo:
juntas entre piezas (el canto del maletero), reflejos, gotas, logotipos, el marco de la matrícula...
Gemini ve, por cada candidato, la vista general con el daño marcado, la ampliación SIN marcas
y otra vista desde otro fotograma, y responde con JSON estructurado.

Con el juez activo, el detector trabaja más permisivo (más candidatos) y Gemini filtra:
sube la sensibilidad sin subir el ruido. Sin GEMINI_API_KEY o si Gemini falla, el pipeline
sigue sin juez y lo avisa en `warnings`.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

import cv2
import numpy as np
from pydantic import BaseModel, Field

from . import config as C

from . import gemini_client as GC

log = logging.getLogger("rodi.damage")

Tipo = Literal["scratch", "dent", "crack", "glass_shatter", "lamp_broken", "tire_flat", "none"]
Pieza = Literal[tuple(sorted(p for p in C.PART_ES if p not in ("side_panel",)))]  # type: ignore[valid-type]


class Veredicto(BaseModel):
    es_dano: bool = Field(description="true solo si en la zona marcada hay un daño real en el coche")
    tipo: Tipo = Field(description="tipo de daño corregido; 'none' si no es un daño")
    pieza: Pieza = Field(description="pieza del coche donde está; la propuesta si no estás seguro")
    confianza: float = Field(ge=0, le=1, description="seguridad del veredicto, de 0 a 1")
    motivo: str = Field(description="una frase en castellano: la evidencia concreta (dónde y cómo es) o por qué no es un daño")


PROMPT = """Eres perito de carrocería en la recepción de un taller. Un detector automático ha marcado una
posible zona dañada en un vídeo 360° del coche, grabado con un móvil (resolución baja, puede haber desenfoque).

- Imagen 1: vista general; la zona candidata está dentro de la ELIPSE ROJA (la elipse y el número los
  hemos dibujado nosotros, no forman parte del coche).
- Imagen 2: ampliación de esa zona, SIN marcas.
- Imagen 3 (si está): la misma zona en otro fotograma del vídeo, también sin marcas.

Pieza estimada por el detector: {pieza} ({pieza_es}).

Decide si en la zona hay un DAÑO REAL de la carrocería, los cristales, las ópticas o las ruedas.
Sé escéptico: este detector se equivoca en la mayoría de candidatos, y en un coche normal lo habitual
es que la zona marcada esté BIEN. Di es_dano=true solo si señalas una evidencia concreta y visible
(dónde está y cómo es). Un golpe exige ver una deformación clara: el reflejo se dobla o se rompe en un
punto; un panel liso con reflejos suaves o degradados NO es un golpe.
La persona que graba se refleja en la chapa (sobre todo en puertas y aletas de coches claros): esa
silueta oscura, y el móvil que sostiene, deforman el reflejo y parecen un golpe, pero NO lo son. Una rayada exige una línea o marca
nítida en la pintura que no sea una junta, un borde ni un reflejo.
NO son daños (es_dano=false, tipo='none'), y son los errores más habituales del detector:
- juntas y cantos entre piezas: el borde del portón o maletero, las rendijas de las puertas, la unión
  del paragolpes con la aleta, el contorno de los pilotos o los faros;
- líneas de diseño, nervios y pliegues de la chapa, molduras, embellecedores, gomas;
- reflejos (cielo, árboles, edificios, luces, personas), brillos y sombras;
- gotas de agua, polvo o suciedad que se vea como manchas sueltas;
- logotipos, anagramas, letras, pegatinas, la matrícula y su marco;
- rejillas, tomas de aire, sensores, el dibujo de la llanta o las letras del neumático;
- el fondo (suelo, otro coche, pared) aunque caiga dentro de la elipse.
{demo}
Si es un daño real, indica el tipo: scratch = rayada o marca lineal en la pintura;
dent = golpe o abolladura (la chapa deforma los reflejos); crack = grieta o pieza rota/desencajada;
glass_shatter = cristal roto; lamp_broken = faro o piloto roto; tire_flat = rueda pinchada.
Corrige la pieza solo si estás seguro (izquierda/derecha = las del conductor sentado dentro);
si dudas, deja la propuesta. Responde solo con el JSON."""

DEMO_RULE = """
MODO DEMO: en este coche hemos marcado rayadas simuladas con rotulador o cinta NEGRA sobre la pintura.
Una línea o marca negra fina y nítida sobre la carrocería cuenta como daño real de tipo 'scratch'.
"""



def _jpeg(img: np.ndarray, max_side: int = 768) -> bytes:
    h, w = img.shape[:2]
    s = min(1.0, max_side / max(h, w))
    if s < 1:
        img = cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


def _crop(img: np.ndarray, bbox, out_w: int = 512) -> np.ndarray:
    """Ampliación sin marcas (misma geometría que export._zoom)."""
    h, w = img.shape[:2]
    x1, y1, x2, y2 = bbox
    side = max(3 * max(x2 - x1, y2 - y1), 0.22 * min(h, w))
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    a, b = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
    c, d = int(min(w, cx + side / 2)), int(min(h, cy + side / 2))
    crop = img[b:d, a:c]
    s = out_w / max(1, crop.shape[1])
    return cv2.resize(crop, (out_w, max(1, round(crop.shape[0] * s))), interpolation=cv2.INTER_CUBIC)


def enabled() -> bool:
    return C.JUDGE_ENABLED and GC.available()


def _judge_one(g: dict, images: dict[int, np.ndarray], demo: bool) -> tuple[Veredicto | None, str | None, str | None]:
    from .export import _mark  # import tardío: export no depende del juez

    best = g["_best"]
    img = images[best["frame"]]
    imgs = [_jpeg(_mark(img, best["bbox"], 1, 1.4)), _jpeg(_crop(img, best["bbox"]))]
    otros = [v for v in g.get("_views", []) if v["frame"] != best["frame"]]
    if otros:
        o = max(otros, key=lambda v: v["conf"])
        imgs.append(_jpeg(_crop(images[o["frame"]], o["bbox"])))
    prompt = PROMPT.format(pieza=g["part"],
                           pieza_es=C.PART_ES.get(g["part"], g["part"]), demo=DEMO_RULE if demo else "")
    try:
        v, modelo = GC.generate(imgs, prompt, Veredicto)
        return v, modelo, None
    except Exception as e:  # sin cuota, sin red...: el candidato se queda como lo dejó el detector
        log.warning("juez: %s en %s falló: %s", g["class"], g["part"], e)
        return None, None, str(e)


def judge(groups: list[dict], images: dict[int, np.ndarray], demo: bool = C.JUDGE_DEMO_BLACK_MARKS
          ) -> tuple[list[dict], list[dict], list[str]]:
    """Devuelve (aceptados, rechazados, avisos). Los aceptados llevan clase/pieza corregidas y `judge`."""
    if not groups:
        return [], [], []
    with ThreadPoolExecutor(max_workers=C.JUDGE_WORKERS) as ex:
        res = list(ex.map(lambda g: _judge_one(g, images, demo), groups))
    # Segunda ronda, de uno en uno, para los que fallaron (503 saturado / 429 cuota / timeout)
    for i, (v, _, _) in enumerate(res):
        if v is None:
            time.sleep(C.JUDGE_RETRY_WAIT_S)
            res[i] = _judge_one(groups[i], images, demo)
    ok, rej, fallos = [], [], 0
    for g, (v, modelo, err) in zip(groups, res):
        if v is None:
            fallos += 1
            g["judge"] = {"verdict": "unjudged", "error": err}
            # sin veredicto (sin cuota / sin red): solo se queda si pasa los umbrales estrictos de sin-juez
            strict = g.get("score", 0) >= C.MIN_SCORE and g["confidence"] >= C.CLASS_MIN_CONF.get(g["class"], 0)
            (ok if strict else rej).append(g)
            continue
        info = {"verdict": "real" if v.es_dano else "rejected", "confidence": round(v.confianza, 2),
                "reason": v.motivo, "model": modelo, "detector_class": g["class"], "detector_part": g["part"]}
        if v.es_dano and v.tipo != "none" and v.confianza >= C.JUDGE_MIN_CONF_CLASS.get(v.tipo, C.JUDGE_MIN_CONF):
            g["class"], g["part"] = v.tipo, v.pieza if v.pieza != "unknown" else g["part"]
            g["model_confidence"] = g["confidence"]
            g["confidence"] = round((g["confidence"] + v.confianza) / 2, 3)
            g["judge"] = info
            ok.append(g)
        else:
            info["verdict"] = "rejected"
            g["judge"] = info
            rej.append(g)
    avisos = [f"El jutge Gemini no ha pogut revisar {fallos} candidat(s); es mantenen sense revisar."] if fallos else []
    log.info("juez: %d candidatos -> %d reales, %d rechazados, %d sin veredicto", len(groups), len(ok) - fallos,
             len(rej), fallos)
    return ok, rej, avisos
