"""Paso 2 del check: localizar la rueda en la foto de rueda completa y calcular su centroide.

Estrategia (sin red):
  1. HoughCircles (dos variantes) -> muchos candidatos ruidosos.
  2. Votación por concentricidad: llanta, neumático, buje... comparten centro. Se quedan
     los K centros con más candidatos alrededor (ponderados por rango de Hough).
  3. Para cada centro: radios = pareja concéntrica llanta/neumático (proporción típica
     1.15-1.75) y confianza = soporte + existe la pareja + el anillo es más oscuro que la escena.
  4. Gana el mejor, con preferencia por el centro de la imagen (la app enseña una guía).
Limitación conocida: el paso de rueda negro y la perspectiva confunden el radio exterior.
Por eso Gemini (bbox del neumático) se fusiona después como segunda opinión (`fusionar_con_gemini`).
"""
from __future__ import annotations

import cv2
import numpy as np

from .imagen import redimensionar
from .schemas import Circulo, GeometriaRueda

LADO_TRABAJO = 800
N_ANG = 360


def _candidatos(g: np.ndarray) -> np.ndarray:
    """Array (N, 4): cx, cy, r, peso — en coordenadas de `g`."""
    md = min(g.shape)
    out: list[tuple[float, float, float, float]] = []
    pasadas = [
        (cv2.HOUGH_GRADIENT, dict(param1=100, param2=35)),
        (cv2.HOUGH_GRADIENT_ALT, dict(param1=150, param2=0.75)),
    ]
    for metodo, params in pasadas:
        c = cv2.HoughCircles(g, metodo, dp=1.5, minDist=md * 0.02,
                             minRadius=int(md * 0.10), maxRadius=int(md * 0.6), **params)
        if c is None:
            continue
        for rank, (x, y, r) in enumerate(c[0][:20]):
            out.append((float(x), float(y), float(r), 1.0 / (1 + rank)))
    return np.array(out).reshape(-1, 4)


def _centros_por_votacion(c: np.ndarray, k: int = 6) -> list[tuple[np.ndarray, np.ndarray]]:
    """Top-k centros (con supresión de no-máximos) y los candidatos concéntricos que los apoyan."""
    if len(c) == 0:
        return []
    xy, r, w = c[:, :2], c[:, 2], c[:, 3]
    d = np.linalg.norm(xy[:, None] - xy[None], axis=2)
    soporte = d < 0.15 * np.maximum(r[:, None], r[None])
    score = (soporte * w[None]).sum(axis=1)
    usados = np.zeros(len(c), bool)
    out = []
    for i in np.argsort(-score):
        if usados[i]:
            continue
        sel = c[soporte[i]]
        centro = np.average(sel[:, :2], axis=0, weights=sel[:, 3])
        out.append((centro, sel))
        usados |= soporte[i]
        if len(out) == k:
            break
    return out


def polar(g: np.ndarray, centro, r_max: float, n_ang: int = N_ANG) -> tuple[np.ndarray, np.ndarray]:
    """Transformada polar (filas = ángulo, columnas = radio) y máscara de ángulos que caben en la imagen."""
    p = cv2.warpPolar(g, (int(r_max), n_ang), (float(centro[0]), float(centro[1])), r_max, cv2.WARP_POLAR_LINEAR)
    h, w = g.shape[:2]
    ang = np.linspace(0, 2 * np.pi, n_ang, endpoint=False)
    ex, ey = centro[0] + r_max * np.cos(ang), centro[1] + r_max * np.sin(ang)
    dentro = (ex >= 0) & (ex < w) & (ey >= 0) & (ey < h)
    return p, dentro


def _pareja_llanta_neumatico(sel: np.ndarray) -> tuple[float | None, float]:
    """De los radios concéntricos, busca (r_llanta, r_neumatico) con proporción de turismo."""
    rs = sel[np.argsort(-sel[:, 3]), 2]  # por peso de Hough
    for r1 in rs:
        for r2 in rs:
            if 1.15 < r2 / r1 < 1.75:
                return float(r1), float(r2)
    return None, float(rs.max())


def _anillo_oscuro(g: np.ndarray, centro, r_in: float, r_out: float) -> float:
    """0-1: cuánto más oscuro es el anillo [r_in, r_out] que la escena (mediana global)."""
    p, dentro = polar(g, centro, r_out + 1)
    if dentro.sum() < N_ANG * 0.3:
        return 0.0
    anillo = float(np.median(p[dentro][:, int(r_in):int(r_out) + 1]))
    escena = float(np.median(g))
    return float(np.clip((escena - anillo) / max(escena, 1) * 2, 0, 1))


def _ajuste_circulo(x: np.ndarray, y: np.ndarray) -> tuple[float, float, float]:
    """Ajuste algebraico de círculo por mínimos cuadrados (Kasa)."""
    A = np.column_stack([x, y, np.ones_like(x)])
    b = x ** 2 + y ** 2
    (a, bb, c), *_ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy = a / 2, bb / 2
    return float(cx), float(cy), float(np.sqrt(max(c + cx ** 2 + cy ** 2, 0)))


def refinar(g: np.ndarray, centro, r_neu: float, r_lla: float | None):
    """Refina centro y radios con bordes radiales.

    - Borde exterior del neumático (oscuro -> claro hacia fuera) buscado solo en la mitad
      inferior (20°-160°, contra el suelo): arriba y a los lados el paso de rueda también es negro.
    - Ajuste de círculo a esos puntos -> centro y radio exterior.
    - Borde llanta -> goma (claro -> oscuro hacia fuera) en todos los ángulos -> radio llanta.
    """
    R = 1.6 * r_neu
    p, dentro = polar(cv2.GaussianBlur(g, (0, 0), 1.5), centro, R)
    p = cv2.GaussianBlur(p.astype(np.float32), (1, 5), 0)
    ang = np.deg2rad(np.arange(N_ANG) * 360 / N_ANG)
    abajo = dentro & (ang > np.deg2rad(20)) & (ang < np.deg2rad(160))
    lo, hi = int(0.85 * r_neu), int(1.4 * r_neu)
    f0, f1 = int(1.45 * r_neu), min(int(1.6 * r_neu), p.shape[1])
    if abajo.sum() < 30 or f1 <= f0 + 2:
        return centro, r_neu, r_lla
    # Por cada ángulo de abajo: punto más oscuro de la goma y primer radio posterior que supera
    # el punto medio goma/suelo. Con intensidad (no gradiente) porque la sombra suaviza el borde.
    a_ok, r_ok = [], []
    for i in np.where(abajo)[0]:
        seg = p[i, lo:hi]
        k = int(np.argmin(seg))
        v_osc, v_suelo = float(seg[k]), float(np.median(p[i, f0:f1]))
        if v_suelo - v_osc < 25:
            continue
        sup = np.where(seg[k:] > (v_osc + v_suelo) / 2)[0]
        if len(sup):
            a_ok.append(ang[i])
            r_ok.append(lo + k + sup[0])
    if len(r_ok) < 20:
        return centro, r_neu, r_lla
    a, r_e = np.array(a_ok), np.array(r_ok, dtype=float)
    x = centro[0] + r_e * np.cos(a)
    y = centro[1] + r_e * np.sin(a)
    cx, cy, rr = _ajuste_circulo(x, y)
    if np.hypot(cx - centro[0], cy - centro[1]) > 0.25 * r_neu or not (0.8 * r_neu < rr < 1.5 * r_neu):
        return centro, r_neu, r_lla  # ajuste no fiable: mantener Hough
    nuevo = np.array([cx, cy])

    # Radio de la llanta: borde claro -> oscuro más fuerte entre 0.55 y 0.97 del radio exterior
    p2, dentro2 = polar(cv2.GaussianBlur(g, (0, 0), 1.5), nuevo, rr)
    g2 = np.diff(cv2.GaussianBlur(p2.astype(np.float32), (1, 5), 0), axis=1)
    lo2, hi2 = int(0.55 * rr), int(0.97 * rr)
    if dentro2.sum() > 30 and hi2 > lo2 + 3:
        r_lla = float(np.median(lo2 + g2[dentro2, lo2:hi2].argmin(axis=1)))
    return nuevo, rr, r_lla


def detectar_rueda(img: np.ndarray, usar_prior_centro: bool = True) -> GeometriaRueda | None:
    """Centroide + radios de la rueda en píxeles de la imagen original. None si no se encuentra.

    `usar_prior_centro`: la app enseña una guía circular centrada, así que entre candidatos
    parecidos se prefiere el más cercano al centro de la imagen.
    """
    peq = redimensionar(img, LADO_TRABAJO)
    s = peq.shape[1] / img.shape[1]
    g = cv2.cvtColor(peq, cv2.COLOR_BGR2GRAY)
    g_blur = cv2.GaussianBlur(cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g), (0, 0), 2)
    md = float(min(g.shape))
    centro_img = np.array([g.shape[1] / 2, g.shape[0] / 2])

    mejor = None
    for centro, sel in _centros_por_votacion(_candidatos(g_blur)):
        r_lla, r_neu = _pareja_llanta_neumatico(sel)
        oscuro = _anillo_oscuro(g, centro, r_lla if r_lla else 0.75 * r_neu, r_neu)
        conf = 0.4 * min(len(sel) / 4, 1) + 0.3 * (r_lla is not None) + 0.3 * oscuro
        total = conf
        if usar_prior_centro:
            total *= 0.5 + 0.5 * float(np.exp(-np.linalg.norm(centro - centro_img) / (0.4 * md)))
        if mejor is None or total > mejor[0]:
            mejor = (total, conf, centro, sel, r_lla, r_neu)
    if mejor is None:
        return None
    _, conf, centro, sel, r_lla, r_neu = mejor
    centro, r_neu, r_lla = refinar(g, centro, r_neu, r_lla)
    return GeometriaRueda(
        centroide=(round(centro[0] / s, 1), round(centro[1] / s, 1)),
        radio_neumatico=round(r_neu / s, 1),
        radio_llanta=round(r_lla / s, 1) if r_lla else None,
        fuente="hough",
        confianza=round(float(conf), 2),
        circulos_hough=[Circulo(cx=round(x / s, 1), cy=round(y / s, 1), r=round(r / s, 1)) for x, y, r, _ in sel],
    )


def bbox_a_px(bbox: list[int], shape) -> tuple[float, float, float, float]:
    """[ymin, xmin, ymax, xmax] 0-1000 (formato Gemini) -> (x0, y0, x1, y1) en px."""
    h, w = shape[:2]
    y0, x0, y1, x1 = bbox
    return x0 / 1000 * w, y0 / 1000 * h, x1 / 1000 * w, y1 / 1000 * h


def fusionar_con_gemini(geo: GeometriaRueda | None, bbox_neu: list[int] | None, shape,
                        desacuerdo_max: float = 0.15) -> GeometriaRueda | None:
    """Combina el centroide de Hough con el centro de la caja del neumático que da Gemini."""
    if not bbox_neu or len(bbox_neu) != 4:
        return geo
    x0, y0, x1, y1 = bbox_a_px(bbox_neu, shape)
    cg = (round((x0 + x1) / 2, 1), round((y0 + y1) / 2, 1))
    rg = max(x1 - x0, y1 - y0) / 2  # en perspectiva la rueda es una elipse: el eje mayor ~ radio real
    if geo is None or geo.confianza < 0.3:
        return GeometriaRueda(centroide=cg, radio_neumatico=round(rg, 1), fuente="gemini",
                              confianza=0.5, centroide_gemini=cg,
                              circulos_hough=geo.circulos_hough if geo else [])
    d = float(np.hypot(geo.centroide[0] - cg[0], geo.centroide[1] - cg[1]))
    geo = geo.model_copy()
    geo.centroide_gemini = cg
    geo.desacuerdo = round(d / max(geo.radio_neumatico or rg, 1.0), 3)
    if geo.desacuerdo < desacuerdo_max:
        # Coinciden: Hough es más preciso en px, Gemini confirma -> sube la confianza
        geo.centroide = (round(0.7 * geo.centroide[0] + 0.3 * cg[0], 1), round(0.7 * geo.centroide[1] + 0.3 * cg[1], 1))
        geo.fuente = "hough+gemini"
        geo.confianza = round(min(1.0, geo.confianza + 0.3), 2)
    else:
        geo.confianza = round(geo.confianza * 0.5, 2)
    return geo
