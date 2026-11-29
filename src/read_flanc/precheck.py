"""Precheck en vivo: decide en ~50 ms si el fotograma de la cámara vale para hacer la foto.

La app manda un fotograma reducido (~960 px de lado largo) cada ~300 ms mientras la cámara
está abierta y pinta la máscara con el color que devolvemos:

  rojo     -> no se ve lo que toca (no hay rueda en el círculo / no hay texto en el rectángulo)
  amarillo -> se ve, pero la calidad no da (movida, oscura, reflejo)
  verde    -> vale. Tras 2 verdes seguidos la app hace la foto a resolución completa y la sube
              a POST /capturas/.../fotos/{rol}, donde Gemini confirma (check.check_imagen).

Sin red y sin Gemini: solo OpenCV. La forma de la máscara vive aquí (GUIAS) y la app la lee
de GET /guias para que lo que se dibuja y lo que se analiza sea exactamente lo mismo.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np
from pydantic import BaseModel

from . import calidad, geometria
from .config import Rol
from .imagen import redimensionar
from .preproceso import clahe

LADO_FRAME = 960  # lado largo con el que la app debe mandar los fotogramas


# --- Geometría de la máscara (coordenadas normalizadas al fotograma) ----------
class Guia(BaseModel):
    """Máscara que dibuja la app.

    circulo: centro (cx, cy) en fracción de ancho/alto; r en fracción del lado CORTO.
    rect:    centro (cx, cy) en fracción de ancho/alto; ancho en fracción del ANCHO;
             alto en píxeles = ancho_px / aspecto.
    """
    tipo: Literal["circulo", "rect"]
    cx: float = 0.5
    cy: float = 0.5
    r: float | None = None
    ancho: float | None = None
    aspecto: float | None = None
    # Solo para la banda (rol estado). La app dibuja, DENTRO del rectángulo, un trapecio con el arco de la corona
    # arriba (la rueda de pie vista de frente: arriba más estrecha), la franja donde poner un TWI y los divisores
    # de zona. El precheck sigue usando el rectángulo; el análisis usa el trapecio y la franja del TWI.
    forma: Literal["banda"] | None = None
    arriba: float | None = None          # ancho del trapecio arriba, en fracción del ancho del rectángulo
    arco: float | None = None            # flecha del arco de arriba, en fracción del alto del rectángulo
    twi: tuple[float, float] | None = None    # franja del TWI (y0, y1) en fracción del alto del rectángulo
    zonas: tuple[float, float] | None = None  # divisores ZONA A | CENTRO | ZONA B, en fracción del ancho


GUIAS: dict[Rol, Guia] = {
    Rol.RUEDA: Guia(tipo="circulo", r=0.42),
    Rol.MEDIDA: Guia(tipo="rect", ancho=0.9, aspecto=2.5),
    Rol.DOT: Guia(tipo="rect", ancho=0.9, aspecto=2.5),
    Rol.ESTADO: Guia(tipo="rect", ancho=0.9, aspecto=0.8,   # banda de rodadura: alta, surcos en vertical
                     forma="banda", arriba=0.74, arco=0.035, twi=(0.58, 0.66), zonas=(1 / 3, 2 / 3)),
}


def guia_px(guia: Guia, w: int, h: int) -> tuple[int, int, int, int] | tuple[float, float, float]:
    """circulo -> (cx, cy, r) en px; rect -> (x0, y0, x1, y1) en px (recortado al fotograma)."""
    cx, cy = guia.cx * w, guia.cy * h
    if guia.tipo == "circulo":
        return cx, cy, guia.r * min(w, h)
    aw = guia.ancho * w
    ah = aw / guia.aspecto
    x0, y0 = max(0, round(cx - aw / 2)), max(0, round(cy - ah / 2))
    x1, y1 = min(w, round(cx + aw / 2)), min(h, round(cy + ah / 2))
    return x0, y0, x1, y1


def banda_px(guia: Guia, w: int, h: int) -> dict | None:
    """Trapecio de la banda, franja del TWI y divisores de zona en px (mask_json del análisis), o None."""
    if guia.forma != "banda":
        return None
    x0, y0, x1, y1 = guia_px(guia, w, h)
    cx, aw, ah = (x0 + x1) / 2, x1 - x0, y1 - y0
    ta = aw * (guia.arriba or 1.0) / 2
    quad = [[cx - ta, y0], [cx + ta, y0], [x1, y1], [x0, y1]]
    out = {"tread_quad_px": [[round(x), round(y)] for x, y in quad]}
    if guia.twi:
        out["twi_band_px"] = [round(y0 + guia.twi[0] * ah), round(y0 + guia.twi[1] * ah)]
    if guia.zonas:
        out["zone_dividers"] = list(guia.zonas)
    return out


def mascara(rol: Rol, w: int, h: int) -> np.ndarray:
    """Máscara binaria (uint8, 255 = zona que se analiza) de la guía de `rol` para un fotograma w x h.

    Es exactamente la zona que mira el precheck: el círculo para `rueda` y el rectángulo para
    `medida`, `dot` y `estado`. Sirve para depurar, para enseñarla en la app o para recortar.
    """
    m = np.zeros((h, w), np.uint8)
    g = GUIAS[rol]
    if g.tipo == "circulo":
        cx, cy, r = guia_px(g, w, h)
        cv2.circle(m, (round(cx), round(cy)), round(r), 255, -1)
    else:
        x0, y0, x1, y1 = guia_px(g, w, h)
        m[y0:y1, x0:x1] = 255
    return m


COLORES_ESTADO = {"rojo": (60, 60, 230), "amarillo": (40, 200, 250), "verde": (80, 190, 70)}  # BGR


def dibujar_guia(img: np.ndarray, rol: Rol, estado: str = "verde", oscurecer: float = 0.55) -> np.ndarray:
    """La guía tal como la vería el técnico: fuera de la máscara oscurecido y el borde del color del estado."""
    h, w = img.shape[:2]
    m = mascara(rol, w, h)
    out = img.copy()
    out[m == 0] = (out[m == 0] * (1 - oscurecer)).astype(np.uint8)
    contornos, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(out, contornos, -1, COLORES_ESTADO[estado], max(3, min(w, h) // 200))
    return out


# --- Umbrales del precheck (calibrados a 960 px: scripts/calibrar_precheck.py) --
@dataclass(frozen=True)
class UmbralesPrecheck:
    nitidez_min_rueda: float = 150.0  # nitidez_direccional; buena ~1300, movida ~60
    nitidez_min_flanco: float = 100.0  # buenas 255-1600, movidas < 35
    brillo_min: float = 25.0
    brillo_max: float = 225.0
    saturados_max: float = 0.08
    relieve_min: float = 0.06        # densidad de bordes: texto 0.06-0.15, goma lisa < 0.01
    relieve_min_estado: float = 0.03 # banda de rodadura: bloques lisos y surcos, ~0.055
    rueda_ratio_min: float = 0.75    # radio neumático / radio guía
    rueda_ratio_max: float = 1.25
    rueda_desc_max: float = 0.20     # distancia centro rueda-guía / radio guía
    rueda_contraste_min: float = 25.0  # gris: escena fuera - goma dentro del borde exterior


UP = UmbralesPrecheck()


class Precheck(BaseModel):
    rol: Rol
    estado: Literal["rojo", "amarillo", "verde"]
    codigo: str
    mensaje: str
    guia: Guia
    circulo: tuple[float, float, float] | None = None  # rueda detectada, mismo formato que la guía
    metricas: dict[str, float] = {}
    ms: float = 0


# --- Nitidez que también detecta foto movida ---------------------------------
def nitidez_direccional(img: np.ndarray, n: int = 8, percentil: float = 90) -> float:
    """Como calidad.nitidez_por_bloques, pero por bloque se queda con la PEOR dirección.

    Si el móvil se mueve en horizontal, la segunda derivada en x se hunde pero la de y no,
    y var(Laplaciano) apenas baja. min(var(dxx), var(dyy)) sí lo detecta.
    """
    g = cv2.cvtColor(redimensionar(img, 640), cv2.COLOR_BGR2GRAY) if img.ndim == 3 else redimensionar(img, 640)
    dxx = cv2.Sobel(g, cv2.CV_32F, 2, 0, ksize=3)
    dyy = cv2.Sobel(g, cv2.CV_32F, 0, 2, ksize=3)
    h, w = g.shape
    v = []
    for i in range(n):
        for j in range(n):
            sl = np.s_[i * h // n:(i + 1) * h // n, j * w // n:(j + 1) * w // n]
            v.append(min(dxx[sl].var(), dyy[sl].var()))
    return float(np.percentile(v, percentil))


# --- Rueda dentro de la guía --------------------------------------------------
LADO_RUEDA = 480


def contraste_borde(g: np.ndarray, x: float, y: float, r: float, percentil: float = 75) -> float:
    """Niveles de gris que la escena justo FUERA del círculo es más clara que la goma justo DENTRO.

    Se mide ángulo por ángulo y se toma un percentil alto: en un coche el paso de rueda (arriba)
    también es negro, basta con que el borde contraste en parte de la circunferencia (suelo, lados).
    La llanta y el hueco interior dan negativo (dentro claro, fuera goma oscura).
    """
    p, dentro = geometria.polar(g, (x, y), 1.2 * r + 1)
    if dentro.sum() < geometria.N_ANG * 0.3:
        return 0.0
    p = p[dentro].astype(np.float32)
    ri, rf = int(0.85 * r), int(r)
    d = p[:, rf + 2:int(1.15 * r) + 1].mean(axis=1) - p[:, ri:rf - 1].mean(axis=1)
    return float(np.percentile(d, percentil))


def buscar_rueda_guiada(img: np.ndarray, gx: float, gy: float, gr: float,
                        rango: tuple[float, float] = (0.7, 1.3), desc_max: float = 0.3,
                        contraste_min: float = 25.0) -> tuple[float, float, float, float] | None:
    """Busca el borde EXTERIOR del neumático solo cerca de la guía: (cx, cy, r, contraste) en px.

    Mucho más rápido y fiable que geometria.detectar_rueda (que busca en toda la foto), porque
    sabemos dónde debería estar. Hough da varios círculos (llanta, hueco, objetos del fondo);
    gana el de mayor `contraste_borde` (goma oscura dentro, escena clara fuera).
    None si ninguno llega a `contraste_min`.
    """
    peq = redimensionar(img, LADO_RUEDA)
    s = peq.shape[1] / img.shape[1]
    g = cv2.cvtColor(peq, cv2.COLOR_BGR2GRAY)
    gb = cv2.GaussianBlur(cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g), (0, 0), 2)
    gx, gy, gr = gx * s, gy * s, gr * s
    mejor = None
    for metodo, params in [(cv2.HOUGH_GRADIENT_ALT, dict(param1=150, param2=0.6)),
                           (cv2.HOUGH_GRADIENT, dict(param1=100, param2=30))]:
        c = cv2.HoughCircles(gb, metodo, dp=1.5, minDist=gr * 0.1,
                             minRadius=int(gr * rango[0]), maxRadius=int(gr * rango[1]), **params)
        if c is None:
            continue
        for x, y, r in c[0][:10]:
            if np.hypot(x - gx, y - gy) > desc_max * gr:
                continue
            k = contraste_borde(g, x, y, r)
            if k >= contraste_min and (mejor is None or k > mejor[3]):
                mejor = (float(x), float(y), float(r), k)
    if mejor is None:
        return None
    x, y, r, k = mejor
    return x / s, y / s, r / s, k


# --- Detector barato de "aquí hay letras en relieve" --------------------------
def densidad_relieve(roi: np.ndarray) -> float:
    """Fracción de píxeles que son bordes finos tras CLAHE.

    La goma lisa casi no tiene bordes; las letras en relieve dan muchos trazos cortos.
    No sabe QUÉ pone (eso lo dice Gemini tras la captura): solo filtra encuadres sin texto.
    """
    g = clahe(redimensionar(roi, 640), clip=2.5)
    g = cv2.bilateralFilter(g, 7, 40, 7)  # quita grano de goma/polvo y conserva trazos
    bordes = cv2.Canny(g, 60, 150)
    return float((bordes > 0).mean())


# --- Precheck ---------------------------------------------------------------
def _calidad(m, nit: float, nit_min: float, u: UmbralesPrecheck) -> tuple[str, str] | None:
    if m.brillo < u.brillo_min:
        return "oscura", "Muy oscuro. Enciende la linterna."
    if m.brillo > u.brillo_max:
        return "sobreexpuesta", "Demasiada luz. Aparta un poco la linterna."
    if nit < nit_min:
        return "desenfocada", "Mantén el móvil quieto (toca la pantalla para enfocar)."
    return None


def _precheck_rueda(img: np.ndarray, guia: Guia, u: UmbralesPrecheck) -> tuple[str, str, str, tuple | None, dict]:
    h, w = img.shape[:2]
    gx, gy, gr = guia_px(guia, w, h)
    m = calidad.metricas(img)
    nit = nitidez_direccional(img)
    met = {"nitidez": round(nit, 1), "brillo": m.brillo}
    if m.brillo < u.brillo_min:  # a oscuras no se ve el borde: antes que buscar la rueda
        return "amarillo", "oscura", "Muy oscuro. Enciende la linterna.", None, met

    # Rango de búsqueda algo más ancho que lo aceptado, para poder decir "acércate"/"aléjate".
    hallada = buscar_rueda_guiada(img, gx, gy, gr, rango=(0.55, 1.45), desc_max=0.45,
                                  contraste_min=u.rueda_contraste_min)
    if hallada is None:
        return "rojo", "sin_rueda", "Encuadra la rueda para que llene el círculo.", None, met
    cx, cy, r, contraste = hallada
    circulo = (round(cx / w, 3), round(cy / h, 3), round(r / min(w, h), 3))
    ratio, desc = r / gr, float(np.hypot(cx - gx, cy - gy)) / gr
    met |= {"ratio": round(ratio, 2), "descentrado": round(desc, 2), "contraste": round(contraste, 1)}

    if ratio < u.rueda_ratio_min:
        return "rojo", "lejos", "Acércate: la rueda debe llenar el círculo.", circulo, met
    if ratio > u.rueda_ratio_max:
        return "rojo", "cerca", "Aléjate un poco: la rueda se sale del círculo.", circulo, met
    if desc > u.rueda_desc_max:
        return "rojo", "descentrada", "Centra la rueda en el círculo.", circulo, met
    if (q := _calidad(m, nit, u.nitidez_min_rueda, u)):
        return "amarillo", *q, circulo, met
    return "verde", "ok", "¡Perfecto! No te muevas…", circulo, met


def _precheck_flanco(img: np.ndarray, rol: Rol, guia: Guia, u: UmbralesPrecheck) -> tuple[str, str, str, None, dict]:
    h, w = img.shape[:2]
    x0, y0, x1, y1 = guia_px(guia, w, h)
    roi = img[y0:y1, x0:x1]
    m = calidad.metricas(roi)
    nit = nitidez_direccional(roi)
    rel = densidad_relieve(roi)
    met = {"nitidez": round(nit, 1), "brillo": m.brillo, "saturados": m.frac_saturados, "relieve": round(rel, 4)}

    if (q := _calidad(m, nit, u.nitidez_min_flanco, u)):
        return "amarillo", *q, None, met
    if rel < (u.relieve_min_estado if rol == Rol.ESTADO else u.relieve_min):
        if rol == Rol.ESTADO:
            return "rojo", "sin_dibujo", "Encuadra la banda de rodadura (los surcos) dentro del rectángulo.", None, met
        que = "la medida (p.ej. 205/55R16)" if rol == Rol.MEDIDA else "el código DOT"
        return "rojo", "sin_texto", f"Pon {que} dentro del rectángulo.", None, met
    if m.frac_saturados > u.saturados_max:
        return "amarillo", "reflejo", "Hay reflejo: inclina un poco el móvil.", None, met
    return "verde", "ok", "¡Perfecto! No te muevas…", None, met


def precheck(img: np.ndarray, rol: Rol, u: UmbralesPrecheck = UP) -> Precheck:
    t0 = time.perf_counter()
    img = redimensionar(img, LADO_FRAME)  # por si la app manda el fotograma más grande
    guia = GUIAS[rol]
    if rol == Rol.RUEDA:
        estado, codigo, msg, circulo, met = _precheck_rueda(img, guia, u)
    else:
        estado, codigo, msg, circulo, met = _precheck_flanco(img, rol, guia, u)
    return Precheck(rol=rol, estado=estado, codigo=codigo, mensaje=msg, guia=guia, circulo=circulo,
                    metricas=met, ms=round((time.perf_counter() - t0) * 1000, 1))
