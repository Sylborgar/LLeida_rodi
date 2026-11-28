"""Carga de imágenes y organización de capturas en disco."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from .config import EXTENSIONES, INFO_DIR, Rol

try:  # fotos de iPhone (.heic): pip install pillow-heif
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass


def cargar(ruta: str | Path) -> np.ndarray:
    """Lee una imagen como BGR aplicando la orientación EXIF (las fotos de móvil la traen)."""
    with Image.open(ruta) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def decodificar(datos: bytes) -> np.ndarray:
    """Igual que `cargar` pero desde bytes (subida por la API)."""
    import io
    with Image.open(io.BytesIO(datos)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def a_jpeg(img: np.ndarray, lado_max: int = 1536, calidad: int = 90) -> bytes:
    """Redimensiona y codifica a JPEG (para enviar a Gemini sin gastar tokens de más)."""
    img = redimensionar(img, lado_max)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, calidad])
    if not ok:
        raise ValueError("No se pudo codificar la imagen")
    return buf.tobytes()


def redimensionar(img: np.ndarray, lado_max: int) -> np.ndarray:
    h, w = img.shape[:2]
    s = lado_max / max(h, w)
    if s >= 1:
        return img
    return cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)


def ruta_foto(captura: str, posicion: str, rol: Rol, base: Path = INFO_DIR) -> Path | None:
    """Devuelve la foto <base>/<captura>/<posicion>/<rol>.<ext> si existe."""
    carpeta = base / captura / posicion
    for ext in EXTENSIONES:
        p = carpeta / f"{rol.value}{ext}"
        if p.exists():
            return p
    return None


def listar_capturas(base: Path = INFO_DIR) -> dict[str, list[str]]:
    """{captura: [posiciones con alguna foto]}"""
    out: dict[str, list[str]] = {}
    if not base.exists():
        return out
    for cap in sorted(p for p in base.iterdir() if p.is_dir()):
        pos = sorted(p.name for p in cap.iterdir() if p.is_dir() and any(p.iterdir()))
        if pos:
            out[cap.name] = pos
    return out
