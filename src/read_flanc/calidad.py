"""Paso 1 del check: métricas de calidad baratas (sin red)."""
from __future__ import annotations

import cv2
import numpy as np

from .config import UMBRALES, Rol, Umbrales
from .imagen import redimensionar
from .schemas import Incidencia, MetricasImagen

LADO_NORMALIZADO = 1024


def nitidez_por_bloques(g: np.ndarray, n: int = 8, percentil: float = 90) -> float:
    """var(Laplaciano) en una rejilla n x n y percentil alto.

    En los primeros planos el fondo suele salir desenfocado (bokeh) y el texto nítido: lo que
    importa es que la zona MÁS nítida (el texto enfocado) lo sea, no la media de la foto.
    Con fotos reales: buenas 400-1600, movidas < 10.
    """
    h, w = g.shape
    v = [cv2.Laplacian(g[i * h // n:(i + 1) * h // n, j * w // n:(j + 1) * w // n], cv2.CV_64F).var()
         for i in range(n) for j in range(n)]
    return float(np.percentile(v, percentil))


def metricas(img: np.ndarray) -> MetricasImagen:
    h, w = img.shape[:2]
    # Se normaliza el tamaño para que la nitidez sea comparable entre resoluciones.
    g = cv2.cvtColor(redimensionar(img, LADO_NORMALIZADO), cv2.COLOR_BGR2GRAY)
    nitidez = nitidez_por_bloques(g)
    p1, p99 = np.percentile(g, [1, 99])
    return MetricasImagen(
        ancho=w,
        alto=h,
        nitidez=round(nitidez, 1),
        brillo=round(float(g.mean()), 1),
        rango_dinamico=round(float(p99 - p1), 1),
        frac_saturados=round(float((g >= 250).mean()), 4),
        frac_oscuros=round(float((g <= 10).mean()), 4),
    )


def evaluar(m: MetricasImagen, rol: Rol, u: Umbrales = UMBRALES) -> list[Incidencia]:
    inc: list[Incidencia] = []
    if min(m.ancho, m.alto) < u.lado_corto_min:
        inc.append(Incidencia(codigo="resolucion_baja", gravedad="error",
                              mensaje=f"Resolución baja ({m.ancho}x{m.alto}). Usa la cámara principal sin zoom digital."))
    nit_min = u.nitidez_min_rueda if rol == Rol.RUEDA else u.nitidez_min_flanco
    if m.nitidez < nit_min:
        inc.append(Incidencia(codigo="desenfocada", gravedad="error",
                              mensaje="Foto movida o desenfocada. Mantén el móvil quieto y toca la pantalla para enfocar."))
    if m.brillo < u.brillo_min:
        inc.append(Incidencia(codigo="oscura", gravedad="error",
                              mensaje="Foto demasiado oscura. Activa el flash o la linterna."))
    elif m.brillo > u.brillo_max:
        inc.append(Incidencia(codigo="sobreexpuesta", gravedad="error",
                              mensaje="Foto sobreexpuesta. Aleja un poco el flash o cambia el ángulo."))
    if m.rango_dinamico < u.rango_dinamico_min:
        inc.append(Incidencia(codigo="sin_contraste", gravedad="aviso" if rol == Rol.RUEDA else "error",
                              mensaje="Poco contraste: el relieve no se distingue. Ilumina en ángulo (luz rasante)."))
    if m.frac_saturados > u.saturados_max and rol != Rol.RUEDA:
        inc.append(Incidencia(codigo="reflejo", gravedad="aviso",
                              mensaje="Hay reflejos fuertes. Inclina el móvil para que el flash no rebote de frente."))
    return inc
