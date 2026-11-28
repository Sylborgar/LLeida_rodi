"""Lectura del flanco del neumático a partir de fotos de la app.

Pipeline:
  1-2. check de validez + preprocesado  -> check.py, calidad.py, geometria.py, preproceso.py  [HECHO]
  3.   extracción con Gemini Flash       -> extraccion.py   [TODO]
  4.   normalización + reglas + tablas   -> reglas.py       [TODO]
  5.   fusión de fotos + confianza       -> fusion.py       [TODO]
"""
from .config import Rol

__all__ = ["Rol"]
