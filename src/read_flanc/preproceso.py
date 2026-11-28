"""Preprocesado para realzar texto en relieve negro sobre negro.

Revisado con fotos reales (data/wheels/raw_imatge, nov 2026):
- `clahe_limpio` (bilateral + CLAHE 2.5) es la mejor: realza el relieve y suaviza polvo/textura.
- tophat / blackhat / gradiente amplifican polvo y la textura rayada de la goma: solo para
  depurar u OCR clásico, NO mandarlas a Gemini.
- El texto llega girado 90°/180° según cómo se haga la foto: enderezar antes del OCR
  (en vertical "94W" se confunde con "94V"). La rotación la da Gemini en el check (`OCRCheck.rotacion`).
"""
from __future__ import annotations

import cv2
import numpy as np

from .imagen import redimensionar


def gris(img: np.ndarray) -> np.ndarray:
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def clahe(g: np.ndarray, clip: float = 3.0, tile: int = 8) -> np.ndarray:
    """Contraste local: la mejora más grande para relieve oscuro."""
    return cv2.createCLAHE(clipLimit=clip, tileGridSize=(tile, tile)).apply(gris(g))


def unsharp(g: np.ndarray, sigma: float = 2.0, cantidad: float = 1.5) -> np.ndarray:
    blur = cv2.GaussianBlur(g, (0, 0), sigma)
    return cv2.addWeighted(g, 1 + cantidad, blur, -cantidad, 0)


def tophat(g: np.ndarray, k: int = 21) -> np.ndarray:
    """Realza detalles claros más pequeños que k (bordes de letras iluminados)."""
    el = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    return cv2.normalize(cv2.morphologyEx(gris(g), cv2.MORPH_TOPHAT, el), None, 0, 255, cv2.NORM_MINMAX)


def blackhat(g: np.ndarray, k: int = 21) -> np.ndarray:
    """Realza detalles oscuros más pequeños que k (sombras de las letras)."""
    el = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    return cv2.normalize(cv2.morphologyEx(gris(g), cv2.MORPH_BLACKHAT, el), None, 0, 255, cv2.NORM_MINMAX)


def gradiente(g: np.ndarray) -> np.ndarray:
    """Magnitud de Sobel: el relieve se ve como bordes aunque no haya diferencia de color."""
    g = cv2.GaussianBlur(gris(g), (0, 0), 1.0)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.normalize(cv2.magnitude(gx, gy), None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)


def ampliar_si_pequena(img: np.ndarray, lado_min: int = 1200) -> np.ndarray:
    h, w = img.shape[:2]
    if max(h, w) >= lado_min:
        return img
    s = lado_min / max(h, w)
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)


def clahe_limpio(img: np.ndarray) -> np.ndarray:
    """Variante principal para OCR: bilateral (quita polvo/ruido JPEG, respeta bordes) + CLAHE suave."""
    return clahe(cv2.bilateralFilter(gris(img), 7, 30, 7), clip=2.5)


_ROT = {"90": cv2.ROTATE_90_CLOCKWISE, "180": cv2.ROTATE_180, "270": cv2.ROTATE_90_COUNTERCLOCKWISE}


def rotar(img: np.ndarray, grados: str | int) -> np.ndarray:
    """Gira en sentido horario 0/90/180/270 (mismo convenio que `OCRCheck.rotacion` y labels.csv)."""
    g = str(int(grados) % 360)
    return img if g == "0" else cv2.rotate(img, _ROT[g])


def candidatos_rotacion(rotacion: str | int) -> list[str]:
    """Gemini acierta si el texto está en vertical, pero a veces confunde 90 con 270
    (visto con fotos reales). Para 90/270, el extractor debe probar los dos sentidos."""
    r = str(int(rotacion) % 360)
    return [r, str((int(r) + 180) % 360)] if r in ("90", "270") else [r]


def recortar_bbox(img: np.ndarray, bbox: list[int] | None, margen: float = 0.15) -> np.ndarray:
    """Recorta [ymin, xmin, ymax, xmax] (0-1000, formato Gemini) con margen relativo."""
    if not bbox or len(bbox) != 4:
        return img
    h, w = img.shape[:2]
    y0, x0, y1, x1 = (v / 1000 for v in bbox)
    my, mx = (y1 - y0) * margen, (x1 - x0) * margen
    ya, yb = int(max(y0 - my, 0) * h), int(min(y1 + my, 1) * h)
    xa, xb = int(max(x0 - mx, 0) * w), int(min(x1 + mx, 1) * w)
    return img[ya:yb, xa:xb] if yb - ya > 20 and xb - xa > 20 else img


def para_ocr(img: np.ndarray, rotacion: str | int = "0", bbox: list[int] | None = None,
             lado_max: int = 2048) -> dict[str, np.ndarray]:
    """Lo que se manda al extractor (paso 3): recorte del texto -> enderezado -> original + clahe_limpio.

    Recortar ANTES de girar: el bbox viene en coordenadas de la foto sin girar.
    """
    x = ampliar_si_pequena(redimensionar(rotar(recortar_bbox(img, bbox), rotacion), lado_max))
    return {"original": x, "clahe_limpio": clahe_limpio(x)}


def variantes(img: np.ndarray, lado_max: int = 2048) -> dict[str, np.ndarray]:
    """Todas las variantes (para inspeccionar en el notebook). Para OCR usar `para_ocr`."""
    img = ampliar_si_pequena(redimensionar(img, lado_max))
    g = gris(img)
    eq = clahe(g)
    return {
        "original": img,
        "clahe": eq,
        "clahe_limpio": clahe_limpio(g),
        "clahe_unsharp": unsharp(eq),
        "tophat": tophat(eq),
        "blackhat": blackhat(eq),
        "gradiente": gradiente(eq),
    }


def desenrollar_flanco(img: np.ndarray, centro: tuple[float, float], r_in: float, r_out: float,
                       ancho: int = 3600, solape: float = 0.08) -> np.ndarray:
    """Convierte el anillo del flanco [r_in, r_out] en una tira horizontal (texto recto).

    - Eje x = ángulo (sentido horario empezando a las 3 en punto), eje y = radio con el
      borde exterior arriba -> las letras del flanco quedan derechas en la mitad superior.
    - Se repite un `solape` del principio al final para no partir un texto que cruce 0°.
    """
    r_out = float(r_out)
    n_ang = int(ancho)
    p = cv2.warpPolar(img, (int(np.ceil(r_out)), n_ang), (float(centro[0]), float(centro[1])), r_out,
                      cv2.WARP_POLAR_LINEAR + cv2.INTER_CUBIC)
    banda = p[:, int(r_in):int(np.ceil(r_out))]          # filas = ángulo, columnas = radio
    tira = cv2.rotate(banda, cv2.ROTATE_90_COUNTERCLOCKWISE)  # filas = radio (exterior arriba), cols = ángulo
    extra = tira[:, : int(n_ang * solape)]
    return np.hstack([tira, extra])
