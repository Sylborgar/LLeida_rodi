"""API mínima que recibe las fotos de la app y devuelve el check.

Arrancar:  uvicorn api.main:app --reload --app-dir src

  POST /capturas/{captura}/ruedas/{posicion}/fotos/{rol}   (multipart: file)
       -> guarda en data/wheels/info/<captura>/<posicion>/<rol>.jpg y devuelve CheckImagen
          (si ok == false, la app enseña `incidencias[].mensaje` y pide repetir)
  GET  /capturas/{captura}/ruedas/{posicion}/check  -> CheckRueda (qué falta / qué repetir)

Cámara en vivo (máscara roja/amarilla/verde, ver read_flanc/precheck.py):
  GET  /guias                -> forma de la máscara por rol (la app la dibuja con estos números)
  POST /precheck/{rol}       (multipart: file = fotograma ~960 px) -> Precheck, ~10-50 ms, sin Gemini

Lectura de la rueda (Gemini Flash, cuando ya están las fotos medida + dot [+ rueda]):
  POST /capturas/{captura}/ruedas/{posicion}/lectura   -> LecturaRueda (valor + confianza + nivel por campo)
  GET  /capturas/{captura}/ruedas/{posicion}/lectura   -> la última guardada
  PUT  /capturas/{captura}/ruedas/{posicion}/lectura   {"valores": {"dot": "DOT ..."}} -> el técnico confirma o corrige
  GET  /confianza/umbrales                               -> umbrales y colores de alta / media / baja

Daños en vídeo 360° (api/damage.py): POST /damage/analyze (subida o vídeo de demo), GET /damage/{id}/status,
  GET /damage/{id}, GET /damage/demo-videos, visor 3D en /damage/viewer/

Estado de la banda / profundidad del dibujo (api/estado.py): silueta (foto estado) + sombra con linterna +
  fusión. GET /estado/{captura}, GET /estado/{captura}/{pos}, página en /estado/?captura=...

Detrás de Apache: ProxyPass /api/ http://127.0.0.1:8000/  y arrancar con  --root-path /api
CORS solo hace falta si la web NO se sirve desde el mismo dominio: CORS_ORIGINS=https://a,https://b
"""
from __future__ import annotations

import os
import re

import cv2
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel

from read_flanc.check import check_imagen, check_rueda
from read_flanc.config import INFO_DIR, POSICIONES, ROLES_CAPTURA, UMBRALES_CONF, Rol
from read_flanc.extraccion import guardar_lectura, leer_rueda_guardada, ruta_lectura
from read_flanc.fusion import REGLAS
from read_flanc.imagen import decodificar
from read_flanc.precheck import GUIAS, LADO_FRAME, Precheck, precheck
from read_flanc.schemas import CheckImagen, CheckRueda, LecturaRueda

app = FastAPI(title="Rodi · lectura de flanco")
if origenes := [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]:
    app.add_middleware(CORSMiddleware, allow_origins=origenes, allow_methods=["*"], allow_headers=["*"])
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


# Daños en vídeo 360° (/damage/..., visor 3D en /damage/viewer/). Ver api/damage.py.
from api.damage import install as _install_damage  # noqa: E402

_install_damage(app)

# Estado de la banda (profundidad: silueta + sombra/TWI, /estado/...). Ver api/estado.py.
from api.estado import install as _install_estado  # noqa: E402

_install_estado(app)


def _validar(captura: str, posicion: str) -> None:
    if not _ID.match(captura):
        raise HTTPException(400, "captura inválida")
    if posicion not in POSICIONES:
        raise HTTPException(400, f"posicion debe ser una de {POSICIONES}")


@app.post("/capturas/{captura}/ruedas/{posicion}/fotos/{rol}", response_model=CheckImagen)
def subir_foto(captura: str, posicion: str, rol: Rol, file: UploadFile) -> CheckImagen:
    _validar(captura, posicion)
    try:
        img = decodificar(file.file.read())
    except Exception:
        raise HTTPException(415, "No es una imagen válida")
    destino = INFO_DIR / captura / posicion
    destino.mkdir(parents=True, exist_ok=True)
    ruta = destino / f"{rol.value}.jpg"
    cv2.imwrite(str(ruta), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return check_imagen(img, rol, ruta=str(ruta))


@app.get("/capturas/{captura}/ruedas/{posicion}/check", response_model=CheckRueda)
def estado_rueda(captura: str, posicion: str) -> CheckRueda:
    _validar(captura, posicion)
    return check_rueda(captura, posicion)


@app.get("/guias")
def guias() -> dict:
    """Máscara por rol + tamaño al que la app debe reducir los fotogramas del precheck."""
    return {"lado_frame": LADO_FRAME, "orden": [r.value for r in ROLES_CAPTURA],
            "guias": {rol.value: g for rol, g in GUIAS.items()}}


@app.post("/precheck/{rol}", response_model=Precheck)
def precheck_frame(rol: Rol, file: UploadFile) -> Precheck:
    """Fotograma en vivo -> rojo / amarillo / verde + mensaje. No guarda nada ni llama a Gemini."""
    try:
        img = decodificar(file.file.read())
    except Exception:
        raise HTTPException(415, "No es una imagen válida")
    return precheck(img, rol)


# --- Lectura de la rueda (paso 3-5) -------------------------------------------
COLORES_NIVEL = {"alta": "#43a047", "media": "#fbc02d", "baja": "#e53935"}


@app.get("/confianza/umbrales")
def umbrales_confianza() -> dict:
    """Para pintar cada campo: nivel = alta si confianza >= alta, media si >= media, si no baja."""
    return {"alta": UMBRALES_CONF.alta, "media": UMBRALES_CONF.media, "colores": COLORES_NIVEL}


@app.post("/capturas/{captura}/ruedas/{posicion}/lectura", response_model=LecturaRueda)
def leer_rueda_api(captura: str, posicion: str) -> LecturaRueda:
    """Lanza la extracción con Gemini sobre las fotos guardadas (~10-30 s) y guarda lectura.json."""
    _validar(captura, posicion)
    try:
        return leer_rueda_guardada(captura, posicion)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:  # Gemini caído / sin clave
        raise HTTPException(502, f"No se ha podido leer con Gemini: {e}")


@app.get("/capturas/{captura}/ruedas/{posicion}/lectura", response_model=LecturaRueda)
def lectura_guardada(captura: str, posicion: str) -> LecturaRueda:
    _validar(captura, posicion)
    p = ruta_lectura(captura, posicion)
    if not p.exists():
        raise HTTPException(404, "Todavía no hay lectura para esta rueda")
    return LecturaRueda.model_validate_json(p.read_text(encoding="utf-8"))


class Confirmacion(BaseModel):
    valores: dict[str, str | None] = {}  # campos corregidos por el técnico; el resto se aceptan tal cual


@app.put("/capturas/{captura}/ruedas/{posicion}/lectura", response_model=LecturaRueda)
def confirmar_lectura(captura: str, posicion: str, body: Confirmacion) -> LecturaRueda:
    """El técnico valida la ficha: los campos que manda se sobrescriben y TODO queda confirmado."""
    res = lectura_guardada(captura, posicion)
    for nombre, valor in body.valores.items():
        if nombre not in res.campos:
            raise HTTPException(400, f"campo desconocido: {nombre}")
        c = res.campos[nombre]
        if valor != c.valor:
            c.motivos = [f"corregido por el técnico (Gemini leyó {c.valor!r})"]
            regla = REGLAS[nombre](valor)  # recalcula kg, km/h, semana/año/antigüedad...
            c.valor, c.extra, c.regla = regla.valor or valor, regla.extra, regla.estado
    for c in res.campos.values():
        c.confianza, c.nivel = 1.0, "alta"
    res.confirmado, res.needs_review, res.confianza_global = True, False, 1.0
    guardar_lectura(res)
    return res
