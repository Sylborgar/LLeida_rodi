"""Estado de la banda de rodadura (profundidad del dibujo) · se monta en api/main.py con install(app).

Dos análisis + fusión (analisis_stade.fusion):
  - SILUETA: muescas de la silueta superior en la foto `estado` que ya sube la app. Escala = ancho de
    sección leído en el flanco (lectura.json). < 1 s, sin modelos.
  - SOMBRA + TWI: foto extra con una linterna a un lado (~45°) (+ la foto `estado` como ambiente).
    Opcional: sin ella el estado sale solo de la silueta.

  POST /estado/{captura}/{pos}/silueta            -> ficha (re)analizando la foto estado
  POST /estado/{captura}/{pos}/sombra             multipart: linterna (+ linterna2, ambiente), lado -> ficha
  POST /estado/{captura}/{pos}/profundimetro      {"mm": 2.3, "zona": "center"} -> ficha (manda sobre todo)
  POST /estado/{captura}/{pos}/confirmar          -> ficha con confirmado = true
  GET  /estado/{captura}/{pos}                    -> ficha: flanco + silueta + sombra + fusión
  GET  /estado/{captura}                          -> resumen de las 4 ruedas
  GET  /estado/{captura}/{pos}/img/{nombre}       -> imágenes (estado, silueta, sombra, sombra_debug, linterna)
  GET  /estado/?captura=EXP-0003[&embed=1]        -> página «Estado de la rueda» (HTML+JS, sin framework)

No toca MySQL (como el resto de la API): guarda en data/wheels/processed/<captura>/<pos>/estado.json.
Las medidas del profundímetro se añaden además a data/wheels/labels/profundimetro.csv (calibración).
"""
from __future__ import annotations

import csv
import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from read_flanc.config import ETIQUETAS_DIR, INFO_DIR, POSICIONES, PROCESADAS_DIR, Rol
from read_flanc.precheck import GUIAS, guia_px

log = logging.getLogger("rodi.estado")
router = APIRouter(prefix="/estado", tags=["estado"])
WEB_DIR = Path(__file__).resolve().parents[1] / "analisis_stade" / "web" / "estado"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_EXT = (".jpg", ".jpeg", ".png", ".webp")
_lock = threading.Lock()  # un análisis a la vez por proceso (CPU)
SIL_VERSION = 3           # sube si cambia lo que guarda la silueta (3: perfil, mapa de calor, recorte, ancho alternativo)


# --- rutas y ficheros ------------------------------------------------------------
def _validar(captura: str, pos: str) -> None:
    if not _ID.match(captura):
        raise HTTPException(400, "captura inválida")
    if pos not in POSICIONES:
        raise HTTPException(400, f"posicion debe ser una de {POSICIONES}")


def _out(captura: str, pos: str) -> Path:
    return PROCESADAS_DIR / captura / pos


def _foto(captura: str, pos: str, nombre: str) -> Path | None:
    """Foto subida: <nombre>.jpg / .jpeg / .png (la app sube estado.jpg)."""
    d = INFO_DIR / captura / pos
    for ext in _EXT:
        p = d / f"{nombre}{ext}"
        if p.is_file():
            return p
    return None


def _foto_banda(captura: str, pos: str) -> Path | None:
    return _foto(captura, pos, "estado") or _foto(captura, pos, "quality")  # quality: fotos antiguas de prueba


def _leer_json(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except Exception:
        return None


def _escribir_json(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(p)  # atómico (2 workers)


def _estado(captura: str, pos: str) -> dict:
    return _leer_json(_out(captura, pos) / "estado.json") or {}


def _guardar(captura: str, pos: str, est: dict) -> None:
    est["actualizado"] = datetime.now().isoformat(timespec="seconds")
    _escribir_json(_out(captura, pos) / "estado.json", est)


def _flanco(captura: str, pos: str) -> dict:
    from analisis_stade.fusion import flanco_info

    return flanco_info(_leer_json(_out(captura, pos) / "lectura.json"))


# --- análisis ----------------------------------------------------------------------
def _run_silueta(captura: str, pos: str, est: dict, flanco: dict) -> dict:
    from analisis_stade.fusion import section_width
    from analisis_stade.silhouette import SilParams, analyze_safe, render_crop_overview, render_heatmap

    foto = _foto_banda(captura, pos)
    if foto is None:
        raise HTTPException(404, "Falta la foto «estado» (banda de rodadura) de esta rueda")
    ancho, _ = section_width(flanco)
    out = _out(captura, pos)
    out.mkdir(parents=True, exist_ok=True)
    with _lock:
        r = analyze_safe(foto, SilParams(section_width_mm=ancho), debug_path=out / "estado_silueta.png")
        for nombre, fn in (("estado_heatmap.png", render_heatmap), ("estado_recorte.png", render_crop_overview)):
            try:
                hecho = fn(foto, r, out / nombre)
            except Exception:                               # noqa: BLE001 - imágenes de apoyo: no paran la ficha
                log.exception("imagen %s", nombre)
                hecho = False
            if not hecho:
                (out / nombre).unlink(missing_ok=True)
    r["section_width_used"] = ancho
    r["v"] = SIL_VERSION
    r["foto"] = foto.name
    est["silueta"] = r
    return est


def _mask_guia(img_path: Path) -> dict | None:
    """Contorno de la banda = la guía rectangular que la app dibuja para el rol estado."""
    img = cv2.imread(str(img_path))
    if img is None:
        return None
    h, w = img.shape[:2]
    x0, y0, x1, y1 = guia_px(GUIAS[Rol.ESTADO], w, h)
    return {"tread_quad_px": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


def _ficha(captura: str, pos: str, est: dict | None = None, reanalizar: bool = True) -> dict:
    """Ficha completa. La silueta se (re)hace sola si falta o si ha cambiado el ancho del flanco."""
    from analisis_stade.fusion import fuse, section_width

    est = est if est is not None else _estado(captura, pos)
    flanco = _flanco(captura, pos)
    sil = est.get("silueta")
    ancho, _ = section_width(flanco)
    if reanalizar and _foto_banda(captura, pos) and (sil is None or sil.get("section_width_used") != ancho
                                                        or sil.get("v") != SIL_VERSION):
        est = _run_silueta(captura, pos, est, flanco)
        _guardar(captura, pos, est)
    gauge = (est.get("profundimetro") or {}).get("mm")
    f = fuse(est.get("silueta"), est.get("sombra"), flanco, gauge)
    base = f"{captura}/{pos}/img"
    imgs = {}
    for nombre, ok in (("estado", _foto_banda(captura, pos)), ("silueta", (_out(captura, pos) / "estado_silueta.png").is_file()),
                       ("heatmap", (_out(captura, pos) / "estado_heatmap.png").is_file()),
                       ("recorte", (_out(captura, pos) / "estado_recorte.png").is_file()),
                       ("linterna", _foto(captura, pos, "estado_linterna")),
                       ("sombra", (_out(captura, pos) / "sombra" / "overlay.png").is_file()),
                       ("sombra_debug", (_out(captura, pos) / "sombra" / "shadow_debug.png").is_file())):
        if ok:
            imgs[nombre] = f"{base}/{nombre}"
    return {"captura": captura, "posicion": pos, **f, "profundimetro": est.get("profundimetro"),
            "confirmado": bool(est.get("confirmado")), "actualizado": est.get("actualizado"),
            "fotos": {"estado": bool(_foto_banda(captura, pos)), "linterna": bool(_foto(captura, pos, "estado_linterna"))},
            "imagenes": imgs}


# --- endpoints ---------------------------------------------------------------------
@router.get("/", include_in_schema=False)
def pagina():
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})


@router.post("/{captura}/{pos}/silueta")
def silueta(captura: str, pos: str) -> dict:
    _validar(captura, pos)
    est = _run_silueta(captura, pos, _estado(captura, pos), _flanco(captura, pos))
    _guardar(captura, pos, est)
    return _ficha(captura, pos, est, reanalizar=False)


async def _guardar_foto(f: UploadFile | None, destino_sin_ext: Path) -> Path | None:
    if f is None or not f.filename:
        return None
    data = await f.read()
    if not data or cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) is None:
        raise HTTPException(415, f"No es una imagen válida: {f.filename}")
    for ext in _EXT:  # una sola versión de cada foto
        old = destino_sin_ext.with_suffix(ext)
        if old.is_file():
            old.unlink()
    ext = Path(f.filename).suffix.lower()
    p = destino_sin_ext.with_suffix(ext if ext in _EXT else ".jpg")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)  # bytes originales (recomprimir cambia las sombras)
    return p


@router.post("/{captura}/{pos}/sombra")
async def sombra(captura: str, pos: str, linterna: UploadFile = File(..., description="linterna a un lado, ~45°"),
                 linterna2: UploadFile | None = File(None, description="linterna al otro lado (opcional)"),
                 ambiente: UploadFile | None = File(None, description="misma foto sin linterna (si no, la foto estado)"),
                 lado: str = Form("auto")) -> dict:
    from analisis_stade.pipeline_shadow import analyze_shadow_safe

    _validar(captura, pos)
    if lado not in ("auto", "left", "right"):
        raise HTTPException(400, "lado debe ser auto, left o right")
    d = INFO_DIR / captura / pos
    lit = await _guardar_foto(linterna, d / "estado_linterna")
    lit2 = await _guardar_foto(linterna2, d / "estado_linterna2")
    amb = await _guardar_foto(ambiente, d / "estado_ambiente")
    if lit2 is None:
        for ext in _EXT:  # una foto vieja del otro lado no debe mezclarse con la nueva
            (d / f"estado_linterna2{ext}").unlink(missing_ok=True)
    mask = None
    if amb is None:
        amb = _foto_banda(captura, pos)
        mask = _mask_guia(amb) if amb is not None else None  # la foto de la app lleva la guía
    with _lock:
        r = analyze_shadow_safe(str(lit), ambient=str(amb) if amb else None, lit2=str(lit2) if lit2 else None,
                                light=lado, mask_json=mask, photo_id=f"{captura}_{pos}", tire_position=pos,
                                out_dir=_out(captura, pos) / "sombra", use_model=False)
    est = _estado(captura, pos)
    est["sombra"] = r
    _guardar(captura, pos, est)
    return _ficha(captura, pos, est)


class Profundimetro(BaseModel):
    mm: float = Field(..., ge=0, le=20)
    zona: str | None = Field(None, pattern="^(zone_a|center|zone_b)$")
    tecnico: str | None = Field(None, max_length=80)


@router.post("/{captura}/{pos}/profundimetro")
def profundimetro(captura: str, pos: str, body: Profundimetro) -> dict:
    _validar(captura, pos)
    est = _estado(captura, pos)
    est["profundimetro"] = {**body.model_dump(), "fecha": datetime.now().isoformat(timespec="seconds")}
    _guardar(captura, pos, est)
    # para calibrar los dos métodos: medida real junto a lo que estimó cada uno
    from analisis_stade.fusion import fuse

    f = fuse(est.get("silueta"), est.get("sombra"), _flanco(captura, pos))
    csv_p = ETIQUETAS_DIR / "profundimetro.csv"
    csv_p.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not csv_p.is_file()
    with csv_p.open("a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if nuevo:
            w.writerow(["fecha", "captura", "posicion", "zona", "gauge_mm", "silueta_mm", "sombra_mm", "fusion_mm"])
        w.writerow([est["profundimetro"]["fecha"], captura, pos, body.zona or "", body.mm,
                    (f["silueta"] or {}).get("min_mm"), (f["sombra"] or {}).get("min_mm"), f["fusion"]["min_mm"]])
    return _ficha(captura, pos, est, reanalizar=False)


@router.post("/{captura}/{pos}/confirmar")
def confirmar(captura: str, pos: str) -> dict:
    _validar(captura, pos)
    est = _estado(captura, pos)
    est["confirmado"] = True
    _guardar(captura, pos, est)
    return _ficha(captura, pos, est, reanalizar=False)


_IMGS = {"silueta": ("processed", "estado_silueta.png"), "heatmap": ("processed", "estado_heatmap.png"),
         "recorte": ("processed", "estado_recorte.png"),
         "sombra": ("processed", "sombra/overlay.png"),
         "sombra_debug": ("processed", "sombra/shadow_debug.png")}


@router.get("/{captura}/{pos}/img/{nombre}")
def imagen(captura: str, pos: str, nombre: str):
    _validar(captura, pos)
    if nombre == "estado":
        p = _foto_banda(captura, pos)
    elif nombre == "linterna":
        p = _foto(captura, pos, "estado_linterna")
    elif nombre in _IMGS:
        p = _out(captura, pos) / _IMGS[nombre][1]
    else:
        raise HTTPException(404, "imagen desconocida")
    if p is None or not p.is_file():
        raise HTTPException(404, "imagen no disponible")
    return FileResponse(p, headers={"Cache-Control": "no-store"})


@router.get("/{captura}/{pos}")
def ficha(captura: str, pos: str) -> dict:
    _validar(captura, pos)
    return _ficha(captura, pos)


@router.get("/{captura}")
def resumen(captura: str) -> dict:
    if not _ID.match(captura):
        raise HTTPException(400, "captura inválida")
    ruedas = {}
    for p in POSICIONES:
        if not (INFO_DIR / captura / p).is_dir() and not (_out(captura, p) / "estado.json").is_file():
            continue
        try:
            f = _ficha(captura, p)
        except HTTPException:
            continue
        ruedas[p] = {"min_mm": f["fusion"]["min_mm"], "unc": f["fusion"]["unc"], "status": f["fusion"]["status"],
                     "legal": f["fusion"]["legal"], "needs_review": f["fusion"]["needs_review"],
                     "fuente": f["fusion"]["fuente"], "medida": f["flanco"]["medida"],
                     "confianza": f["fusion"]["confianza"], "cambiar": f["fusion"]["cambiar"],
                     "recomendacion": (f["fusion"].get("conclusion") or {}).get("recomendacion"),
                     "confirmado": f["confirmado"], "fotos": f["fotos"]}
    return {"captura": captura, "ruedas": ruedas}


def install(app: FastAPI) -> None:
    """Estáticos antes que el router (si no, /estado/{captura} se comería /estado/static)."""
    app.mount("/estado/static", StaticFiles(directory=str(WEB_DIR)), name="estado_static")
    app.include_router(router)
