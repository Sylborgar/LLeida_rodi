"""Calibra los umbrales del precheck simulando fotogramas de la cámara.

Por cada foto etiquetada (labels.csv, rol rueda/medida/dot) genera el fotograma que mandaría la
app (960 px + JPEG 0.8) y versiones estropeadas a propósito, y enseña métricas y veredicto:

  ok       -> la foto encuadrada en la guía (texto girado a horizontal / rueda llenando el círculo) -> verde
  movida   -> desenfoque de movimiento    (amarillo)
  oscura   -> brillo x0.15               (amarillo)
  lejos    -> foto reducida al 45% en un fondo gris (rueda: rojo "lejos" / flanco: poco texto)
  goma     -> zona lisa de goma, sin texto (flanco: rojo "sin_texto")
  desplaz  -> rueda movida a un lado de la guía (rueda: rojo "descentrada"/"sin_rueda")
  + para rueda, las fotos de flanco hacen de "no hay rueda en el círculo" (rojo "sin_rueda")

Uso:  python scripts/calibrar_precheck.py
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from read_flanc.config import ETIQUETAS_CSV, RAW_DIR, Rol  # noqa: E402
from read_flanc.imagen import cargar, redimensionar  # noqa: E402
from read_flanc.precheck import GUIAS, LADO_FRAME, precheck  # noqa: E402
from read_flanc.preproceso import rotar  # noqa: E402

# Neumático en las fotos de rueda (cx, cy, r) en fracción de ancho/alto/lado corto, medido a ojo.
# Sirve para simular que el recepcionista ha encuadrado la rueda en la guía circular.
ENCUADRE_RUEDA = {
    "WhatsApp Image 2026-11-28 at 15.53.30.jpeg": (0.458, 0.528, 0.34),
}


def encuadrar(img: np.ndarray, cx: float, cy: float, r: float, r_obj: float) -> np.ndarray:
    """Escala y desplaza para que el círculo (cx, cy, r) quede centrado con radio r_obj (fracción)."""
    h, w = img.shape[:2]
    s = r_obj / r
    M = np.float32([[s, 0, w / 2 - s * cx * w], [0, s, h / 2 - s * cy * h]])
    return cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REPLICATE)


def como_frame(img: np.ndarray) -> np.ndarray:
    img = redimensionar(img, LADO_FRAME)
    _, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def movida(img: np.ndarray, k: int = 25) -> np.ndarray:
    ker = np.zeros((k, k), np.float32)
    ker[k // 2, :] = 1 / k
    return cv2.filter2D(img, -1, ker)


def lejos(img: np.ndarray, s: float = 0.45) -> np.ndarray:
    h, w = img.shape[:2]
    fondo = np.full_like(img, 110)
    peq = cv2.resize(img, (int(w * s), int(h * s)))
    y, x = (h - peq.shape[0]) // 2, (w - peq.shape[1]) // 2
    fondo[y:y + peq.shape[0], x:x + peq.shape[1]] = peq
    return fondo


def goma(img: np.ndarray) -> np.ndarray:
    """Imita goma lisa: muy suavizada + grano fino."""
    g = cv2.GaussianBlur(img, (0, 0), 12)
    ruido = np.random.default_rng(0).normal(0, 3, img.shape)
    return np.clip(g + ruido, 0, 255).astype(np.uint8)


def desplazada(img: np.ndarray, f: float = 0.18) -> np.ndarray:
    h, w = img.shape[:2]
    M = np.float32([[1, 0, f * w], [0, 1, 0]])
    return cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REPLICATE)


VARIANTES = {
    "ok": lambda x: x,
    "movida": movida,
    "oscura": lambda x: (x * 0.15).astype(np.uint8),
    "lejos": lejos,
    "goma": goma,
    "desplaz": desplazada,
}
SOLO = {"goma": None, "desplaz": Rol.RUEDA}  # None = todos menos rueda


def main() -> None:
    with open(ETIQUETAS_CSV, encoding="utf-8-sig") as f:
        filas = [r for r in csv.DictReader(f) if r["rol"] in {"rueda", "medida", "dot"}]
    print(f"{'foto':38} {'rol':6} {'variante':8} {'estado':8} {'codigo':12} {'ms':>6}  métricas")
    for r in filas:
        p = RAW_DIR / r["foto"]
        if not p.exists():
            continue
        img = redimensionar(cargar(p), 1600)
        rol = Rol(r["rol"])
        if rol == Rol.RUEDA:
            if p.name not in ENCUADRE_RUEDA:
                continue
            img = encuadrar(img, *ENCUADRE_RUEDA[p.name], GUIAS[Rol.RUEDA].r)
        else:  # con la máscara rectangular el recepcionista pone el texto en horizontal
            img = rotar(img, r["rotacion"] or "0")
        for nombre, fn in VARIANTES.items():
            if nombre in SOLO and (rol == Rol.RUEDA) != (SOLO[nombre] == Rol.RUEDA):
                continue
            res = precheck(como_frame(fn(img)), rol)
            met = " ".join(f"{k}={v}" for k, v in res.metricas.items())
            print(f"{p.name[:38]:38} {rol.value:6} {nombre:8} {res.estado:8} {res.codigo:12} {res.ms:6.0f}  {met}")
        if rol != Rol.RUEDA:
            res = precheck(como_frame(img), Rol.RUEDA)
            print(f"{p.name[:38]:38} {'rueda':6} {'flanco':8} {res.estado:8} {res.codigo:12} {res.ms:6.0f}")


if __name__ == "__main__":
    main()
