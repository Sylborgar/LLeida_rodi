"""Rutas, modelos y umbrales del pipeline. Todo lo calibrable vive aquí."""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

# --- Rutas -------------------------------------------------------------------
DATA_DIR = ROOT / "data"
RUEDAS_DIR = DATA_DIR / "wheels"
INFO_DIR = RUEDAS_DIR / "info"             # fotos que sube la app: <captura>/<posicion>/<rol>.jpg
PROCESADAS_DIR = RUEDAS_DIR / "processed"   # salidas del pipeline (variantes, checks .json)
ETIQUETAS_DIR = RUEDAS_DIR / "labels"       # ground truth para evaluar
ETIQUETAS_CSV = ETIQUETAS_DIR / "labels.csv"
RAW_DIR = RUEDAS_DIR / "raw_imatge"         # fotos sueltas (sin estructura) para pruebas y etiquetado
CACHE_DIR = DATA_DIR / "cache" / "gemini"   # respuestas de Gemini cacheadas por hash de imagen

# --- Modelos Gemini ----------------------------------------------------------
# Los alias "-latest" apuntan siempre a la versión actual de Flash / Flash-Lite.
# Se pueden fijar a una versión concreta con variables de entorno.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
GEMINI_MODEL_CHECK = os.getenv("GEMINI_MODEL_CHECK", "gemini-flash-lite-latest")  # check rápido/barato
GEMINI_MODEL_EXTRACT = os.getenv("GEMINI_MODEL_EXTRACT", "gemini-flash-latest")   # extracción (paso 3)
# Si el modelo de extracción está saturado (503) o sin cuota (429), se pasa a este:
GEMINI_MODEL_FALLBACK = os.getenv("GEMINI_MODEL_FALLBACK", "gemini-flash-lite-latest")


# --- Cómo se llama a Gemini (velocidad y calidad) -----------------------------
@dataclass(frozen=True)
class LlamadaGemini:
    """Parámetros de cada tipo de llamada. Los usa gemini.generar().

    razonamiento: "minimal" = sin razonamiento (Gemini 3.x: thinking_level=minimal; si el modelo
                  no lo acepta, se usa thinking_budget=0, que es lo de Gemini 2.5). Leer texto
                  de una foto no necesita razonar, y el razonamiento es lo que más tarda.
                  "low" / "high" para activarlo; "default" para no tocar nada.
    resolucion:   tokens por imagen. "high" para leer caracteres pequeños (extracción);
                  "medium" basta para decidir si la foto es del tipo correcto (check).
    timeout_s:    tiempo máximo de CADA intento. Después se reintenta o se pasa al respaldo.
    """
    razonamiento: str = "minimal"
    resolucion: str = "high"
    timeout_s: float = 30.0
    max_tokens: int = 2048  # la respuesta es un JSON pequeño; evita respuestas desbocadas
    temperatura: float = 0.0  # misma foto -> misma lectura (la confianza se basa en el acuerdo)


LLAMADA_CHECK = LlamadaGemini(
    razonamiento=os.getenv("GEMINI_RAZONAMIENTO_CHECK", "minimal"),
    resolucion=os.getenv("GEMINI_RESOLUCION_CHECK", "medium"),
    timeout_s=float(os.getenv("GEMINI_TIMEOUT_CHECK", 15)),
    max_tokens=1024,
)
LLAMADA_EXTRACT = LlamadaGemini(
    razonamiento=os.getenv("GEMINI_RAZONAMIENTO_EXTRACT", "minimal"),
    resolucion=os.getenv("GEMINI_RESOLUCION_EXTRACT", "high"),
    timeout_s=float(os.getenv("GEMINI_TIMEOUT_EXTRACT", 30)),
)
# Reintentos SOLO para errores transitorios del servidor (500/503/504). Un 429 (sin cuota)
# no se reintenta: se pasa directamente al modelo de respaldo.
GEMINI_REINTENTOS = int(os.getenv("GEMINI_REINTENTOS", 2))


# --- Captura -----------------------------------------------------------------
class Rol(str, Enum):
    """Qué foto es dentro de la captura de una rueda."""
    RUEDA = "rueda"    # rueda completa, de frente -> centroide y radios
    MEDIDA = "medida"  # primer plano del flanco con marca / medida (205/55R16 94V)
    DOT = "dot"        # primer plano del código DOT (acaba en WWYY)
    ESTADO = "estado"  # banda de rodadura (dibujo/desgaste): la usa el módulo de estado, no la lectura del flanco


ROLES_REQUERIDOS: tuple[Rol, ...] = (Rol.RUEDA, Rol.MEDIDA, Rol.DOT)  # para leer el flanco
ROLES_CAPTURA: tuple[Rol, ...] = (Rol.RUEDA, Rol.MEDIDA, Rol.DOT, Rol.ESTADO)  # orden en la app
POSICIONES = ("FL", "FR", "RL", "RR")
EXTENSIONES = (".jpg", ".jpeg", ".png", ".webp", ".heic")


# --- Umbrales (calibrar con fotos reales: ver notebook 01) -------------------
@dataclass(frozen=True)
class Umbrales:
    lado_corto_min: int = 720          # px; por debajo no hay detalle para leer relieve
    nitidez_min_rueda: float = 60.0    # p90 de var(Laplaciano) por bloques, imagen a 1024 px
    nitidez_min_flanco: float = 150.0  # primeros planos: fotos reales buenas 400-1600, movidas < 10
    brillo_min: float = 25.0           # media de gris; las ruedas son oscuras, ser tolerante
    brillo_max: float = 225.0
    rango_dinamico_min: float = 40.0   # p99 - p1; si es bajo, imagen "plana" (sin relieve visible)
    saturados_max: float = 0.08        # fracción de píxeles >= 250 (reflejos de flash)
    rueda_radio_min: float = 0.20      # radio neumático / lado corto: la rueda debe ocupar la foto
    rueda_fuera_margen: float = 0.05   # cuánto puede salirse el círculo del encuadre (fracción de r)
    centroide_desacuerdo_max: float = 0.15  # distancia Hough vs Gemini / radio neumático
    legibilidad_min: float = 0.4       # autoevaluación de Gemini (0-1)


UMBRALES = Umbrales()


# --- Confianza de la extracción (colores de la UI) ----------------------------
@dataclass(frozen=True)
class UmbralesConfianza:
    """confianza >= alta -> "alta" (verde: se puede aceptar sin mirar)
       confianza >= media -> "media" (ámbar: el técnico echa un vistazo)
       resto -> "baja" (rojo: el técnico debe confirmarlo o escribirlo)
    Calibrar con labels.csv (notebook 02): en "alta" el acierto debería ser >= 95 %."""
    alta: float = float(os.getenv("CONF_ALTA", 0.85))
    media: float = float(os.getenv("CONF_MEDIA", 0.60))

    def nivel(self, c: float) -> str:
        return "alta" if c >= self.alta else "media" if c >= self.media else "baja"


UMBRALES_CONF = UmbralesConfianza()
# Nº de lecturas independientes por rueda (original y clahe_limpio). Con 2, el acuerdo entre
# ellas es la mejor señal de confianza; con 1, cuesta la mitad, pero la confianza es menos fiable.
EXTRACCION_LECTURAS = int(os.getenv("EXTRACCION_LECTURAS", 2))
