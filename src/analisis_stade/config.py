"""Configuración del servicio de análisis de la banda (Rodi Vision · stade).

Orden de carga del .env: RODI_ENV_FILE > /etc/rodi/.env > <repo>/.env.
Todo lo calibrable está en `Params` (se puede sobrescribir por llamada).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

from dotenv import load_dotenv

PKG_DIR = Path(__file__).resolve().parent
ROOT = PKG_DIR.parents[1]

for _env in (os.getenv("RODI_ENV_FILE"), "/etc/rodi/.env", str(ROOT / ".env")):
    if _env and Path(_env).is_file():
        load_dotenv(_env, override=False)

MODEL_VERSION = "stade-0.1"

# --- Rutas -------------------------------------------------------------------
# En el servidor: /srv/rodi/data. En local (Windows/dev): <repo>/data/stade.
_default_data = Path("/srv/rodi/data") if Path("/srv/rodi").is_dir() else ROOT / "data" / "stade"
DATA_DIR = Path(os.getenv("RODI_DATA_DIR", str(_default_data)))
RESULTS_DIR = DATA_DIR / "results"
CACHE_DIR = DATA_DIR / "cache"
REPORTS_DIR = Path(os.getenv("RODI_REPORTS_DIR", str(ROOT / "reports")))
MODELS_DIR = DATA_DIR / "models"
# URL pública con la que Apache sirve DATA_DIR (Alias /data/ -> /srv/rodi/data/)
DATA_URL_PREFIX = os.getenv("RODI_DATA_URL", "/data")

# --- MySQL -------------------------------------------------------------------
MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("MYSQL_USER", "rodi")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DB = os.getenv("MYSQL_DB", "rodi")
MYSQL_URL = os.getenv(
    "MYSQL_URL",
    f"mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DB}?charset=utf8mb4",
)

# --- Servicios externos ------------------------------------------------------
ROBOFLOW_API_KEY = os.getenv("ROBOFLOW_API_KEY")
ROBOFLOW_API_URL = os.getenv("ROBOFLOW_API_URL", "https://serverless.roboflow.com")
ROBOFLOW_MODEL_ID = os.getenv("ROBOFLOW_MODEL_ID", "tire-tread/5")
DEPTH_MODEL_ID = os.getenv("DEPTH_MODEL_ID", "depth-anything/Depth-Anything-V2-Small-hf")

# --- Semáforo (reglas del reto) ---------------------------------------------
LEGAL_MIN_MM = 1.6
CHANGE_MM = 2.2
PLAN_MM = 4.0
NEW_TIRE_MM = 8.0
TWI_HEIGHT_MM = 1.6


def status_for(mm: float | None) -> str | None:
    if mm is None:
        return None
    if mm < LEGAL_MIN_MM:
        return "ilegal"
    if mm <= CHANGE_MM:
        return "cambiar"
    if mm <= PLAN_MM:
        return "planificar"
    return "correcto"


@dataclass
class Params:
    # Profundidad (Depth Anything)
    depth_input_size: int = 770          # 518 (rápido) o 770 (más detalle en surcos)
    # Rectificación
    rect_w: int = 600
    rect_h: int = 1200
    n_strips: int = 12                   # 1 = homografía única; >1 = una homografía por franja
    quad_top_margin: float = 0.04        # recorte del borde superior (horizonte del cilindro)
    measure_from: float = 0.5            # se mide en filas >= measure_from·rect_h (mitad cercana)
    # Surcos
    n_grooves_expected: int = 4
    groove_min_dist_frac: float = 0.08   # distancia mínima entre surcos (fracción del ancho)
    groove_prominence: float = 0.6       # prominencia mínima en el perfil combinado (z-score)
    groove_edge_margin_frac: float = 0.06
    w_intensity: float = 0.6             # peso del perfil de intensidad en la combinación
    # TWI
    twi_search_px: int = 60              # ventana a cada lado del TWI para el fondo local
    twi_min_prominence_sigma: float = 2.5
    twi_len_px: tuple = (6, 60)          # longitud plausible del TWI en px rectificados
    twi_consensus_px: int = 40           # tolerancia de alineación de los TWI entre surcos
    twi_search_from: float = 0.3         # sin máscara: buscar el TWI en filas >= 30 % (zona útil)
    relief_min_ok: float = 0.6           # mínimo de filas con relieve nervio>fondo para fiarse de DA
    # Escala / mm
    rib_patch: int = 9
    scale_cv_max: float = 0.30
    mm_plausible: tuple = (0.0, 10.0)
    # Rejilla / mapa
    grid_rows: int = 24
    grid_cols: int = 60
    smooth_sigma: float = 1.0
    row_normalize: bool = True           # reescalar cada fila al relieve de las filas del TWI (ver grid.py)
    overlay_alpha: float = 0.45
    # Diagnóstico
    wear_diff_mm: float = 1.0
    row_diff_mm: float = 1.0

    def to_dict(self) -> dict:
        return asdict(self)


DEFAULT_PARAMS = Params()

for _d in (RESULTS_DIR, CACHE_DIR):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
