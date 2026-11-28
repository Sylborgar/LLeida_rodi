"""Check de validez de las fotos de una rueda (pasos 1-2 del pipeline).

Por cada foto:
  1. Calidad (local, sin red): resolución, nitidez, exposición, contraste, reflejos.
  2. Geometría (solo rol RUEDA): centroide y radios con Hough, encuadre.
  3. OCR rápido con Gemini Flash-Lite: ¿es el tipo de foto correcto? ¿hay texto legible?
     ¿se ve la medida / el DOT? En la foto RUEDA además da la caja del neumático, que se
     fusiona con Hough como segunda opinión del centroide.
Si Gemini no está disponible (sin red / sin clave) el check sigue con lo local y lo avisa.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import calidad, gemini, geometria
from .config import GEMINI_MODEL_CHECK, ROLES_REQUERIDOS, UMBRALES, Rol, Umbrales
from .imagen import a_jpeg, cargar, ruta_foto
from .schemas import CheckImagen, CheckRueda, Incidencia, OCRCheck

PROMPT_VERSION = "v2"
_ESPERADO = {
    Rol.RUEDA: "una foto de la rueda COMPLETA de un coche, de frente (se ve el neumático entero y la llanta)",
    Rol.MEDIDA: "un PRIMER PLANO del flanco del neumático donde se lee la marca y la medida (p.ej. 205/55R16 94V)",
    Rol.DOT: "un PRIMER PLANO del flanco del neumático donde se ve el código DOT (acaba en 4 dígitos: semana y año)",
}


def prompt_ocr(rol: Rol) -> str:
    return f"""[{PROMPT_VERSION}] Eres el control de calidad de fotos de neumáticos en un taller.
Se esperaba {_ESPERADO[rol]}.
El texto del neumático es relieve negro sobre goma negra: puede verse poco.
- Clasifica el tipo de imagen y si se ve un neumático.
- Transcribe en `textos` SOLO fragmentos que realmente leas (marca, medida, DOT...). No inventes.
- `legibilidad`: 0 si no se lee nada, 1 si todo el texto relevante se lee sin dudas.
- `problemas`: lo que impide leer bien (desenfocada, oscura, reflejo, cortada, lejos, angulo, suciedad).
- El texto suele salir girado (sigue la curva del neumático). `rotacion`: grados en sentido HORARIO
  que hay que girar la imagen para que el texto principal se lea derecho (0, 90, 180 o 270).
- `bbox_texto`: caja del texto clave ({"la medida e índices" if rol != Rol.DOT else "el código DOT completo"}) en 0-1000.
- Si se ve el neumático entero, da `bbox_neumatico` y `bbox_llanta` como [ymin, xmin, ymax, xmax] en 0-1000.
"""


def ocr_check(img: np.ndarray, rol: Rol, modelo: str = GEMINI_MODEL_CHECK) -> OCRCheck:
    return gemini.generar([a_jpeg(img)], prompt_ocr(rol), OCRCheck, modelo=modelo)


def _incidencias_geometria(img: np.ndarray, geo, u: Umbrales) -> list[Incidencia]:
    h, w = img.shape[:2]
    if geo is None:
        return [Incidencia(codigo="rueda_no_encontrada", gravedad="error",
                           mensaje="No se encuentra la rueda. Encuádrala entera dentro de la guía circular.")]
    inc: list[Incidencia] = []
    cx, cy = geo.centroide
    r = geo.radio_neumatico or 0
    if r / min(h, w) < u.rueda_radio_min:
        inc.append(Incidencia(codigo="rueda_lejos", gravedad="error",
                              mensaje="La rueda sale muy pequeña. Acércate hasta que llene la guía."))
    m = u.rueda_fuera_margen * r
    if cx - r < -m or cy - r < -m or cx + r > w + m or cy + r > h + m:
        inc.append(Incidencia(codigo="rueda_cortada", gravedad="error",
                              mensaje="La rueda está cortada. Aléjate un poco para que salga entera."))
    if np.hypot(cx - w / 2, cy - h / 2) > 0.25 * min(h, w):
        inc.append(Incidencia(codigo="rueda_descentrada", gravedad="aviso",
                              mensaje="La rueda no está centrada en la foto."))
    if geo.confianza < 0.5:
        inc.append(Incidencia(codigo="centroide_dudoso", gravedad="aviso",
                              mensaje="Detección de la rueda poco fiable; revisar el centroide."))
    if geo.desacuerdo is not None and geo.desacuerdo > u.centroide_desacuerdo_max:
        inc.append(Incidencia(codigo="centroide_desacuerdo", gravedad="aviso",
                              mensaje=f"Hough y Gemini no coinciden en el centro (desacuerdo {geo.desacuerdo:.2f})."))
    return inc


def _incidencias_ocr(o: OCRCheck, rol: Rol, u: Umbrales) -> list[Incidencia]:
    inc: list[Incidencia] = []
    if not o.neumatico_visible:
        return [Incidencia(codigo="sin_neumatico", gravedad="error",
                           mensaje="No se ve ningún neumático en la foto.")]
    esperado = "rueda_completa" if rol == Rol.RUEDA else "flanco_primer_plano"
    if o.tipo_imagen != esperado:
        msg = ("Haz la foto de la rueda entera, de frente." if rol == Rol.RUEDA
               else "Acércate más: la foto debe ser un primer plano del texto del flanco.")
        inc.append(Incidencia(codigo="tipo_incorrecto", gravedad="error", mensaje=msg))
    if rol != Rol.RUEDA:
        if not o.texto_detectado or o.legibilidad < u.legibilidad_min:
            inc.append(Incidencia(codigo="texto_ilegible", gravedad="error",
                                  mensaje="El texto no se lee. Usa flash y foto en ángulo (luz rasante)."))
        if rol == Rol.MEDIDA and not o.contiene_medida:
            inc.append(Incidencia(codigo="falta_medida", gravedad="error",
                                  mensaje="No se ve la medida (p.ej. 205/55R16). Encuadra esa zona del flanco."))
        if rol == Rol.DOT and not o.contiene_dot:
            inc.append(Incidencia(codigo="falta_dot", gravedad="error",
                                  mensaje="No se ve el código DOT. Busca la ventanita ovalada que empieza por DOT."))
    return inc


def check_imagen(img: np.ndarray, rol: Rol, ruta: str = "", usar_gemini: bool = True,
                 u: Umbrales = UMBRALES) -> CheckImagen:
    m = calidad.metricas(img)
    inc = calidad.evaluar(m, rol, u)

    geo = geometria.detectar_rueda(img) if rol == Rol.RUEDA else None

    ocr, modelo = None, None
    if rol == Rol.ESTADO:  # la banda de rodadura la analiza el módulo de estado: aquí solo calidad
        usar_gemini = False
    if usar_gemini and gemini.disponible():
        try:
            ocr, modelo = ocr_check(img, rol), GEMINI_MODEL_CHECK
        except Exception as e:  # red caída, cuota agotada... el check local sigue valiendo
            inc.append(Incidencia(codigo="ocr_error", gravedad="aviso", mensaje=f"OCR Gemini falló: {e}"))
    elif usar_gemini and rol in _ESPERADO:
        inc.append(Incidencia(codigo="ocr_no_ejecutado", gravedad="aviso",
                              mensaje="Sin GEMINI_API_KEY: solo se ha hecho el check local."))

    if ocr is not None:
        inc += _incidencias_ocr(ocr, rol, u)
        if rol == Rol.RUEDA:
            geo = geometria.fusionar_con_gemini(geo, ocr.bbox_neumatico, img.shape, u.centroide_desacuerdo_max)
    if rol == Rol.RUEDA:
        inc += _incidencias_geometria(img, geo, u)

    return CheckImagen(ruta=ruta, rol=rol, ok=not any(i.gravedad == "error" for i in inc),
                       metricas=m, geometria=geo, ocr=ocr, modelo_ocr=modelo, incidencias=inc)


def check_archivo(ruta: str | Path, rol: Rol, **kw) -> CheckImagen:
    return check_imagen(cargar(ruta), rol, ruta=str(ruta), **kw)


def check_rueda(captura: str, posicion: str, **kw) -> CheckRueda:
    """Check de las fotos requeridas de una rueda guardadas en data/wheels/info/<captura>/<posicion>/."""
    res = CheckRueda(captura=captura, posicion=posicion, ok=False)
    for rol in ROLES_REQUERIDOS:
        p = ruta_foto(captura, posicion, rol)
        if p is None:
            res.faltan.append(rol)
            continue
        ci = check_archivo(p, rol, **kw)
        res.imagenes[rol] = ci
        if not ci.ok:
            res.repetir.append(rol)
    res.ok = not res.faltan and not res.repetir
    return res
