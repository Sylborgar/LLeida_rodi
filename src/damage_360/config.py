"""Rutas, umbrales y mapeos del módulo de daños en vídeo 360°.

Convención de ángulos (coche y visor 3D): el coche mira a +X, arriba +Y, su derecha es +Z.
`azimuth_deg` es la posición de la cámara alrededor del coche:
0 = delante, 90 = lado derecho, 180 = detrás, 270 = lado izquierdo.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=False)
PKG_DIR = Path(__file__).resolve().parent
WEB_DIR = PKG_DIR / "web"

MODELS_DIR = Path(os.getenv("DAMAGE_MODELS_DIR", ROOT / "models" / "damage"))
DATA_DIR = ROOT / "data" / "damage"
RAW_VIDEO_DIR = DATA_DIR / "raw_video"
RESULTS_DIR = DATA_DIR / "results"
# Vídeos de demo que la web ofrece en un desplegable (sin subir nada) y caché de sus análisis
DEMO_VIDEO_DIRS = [Path(p) for p in os.getenv("DAMAGE_DEMO_DIRS", "").split(os.pathsep) if p] or [
    ROOT / "data" / "video_360", ROOT / "data" / "inspection_example"]
DEMO_CACHE_DIR = DATA_DIR / "demo_cache"

# --- Modelos -----------------------------------------------------------------
DAMAGE_REPO, DAMAGE_FILE = "mitbersh/car-damage-segmentation", "damage_segmentation.pt"
DAMAGE_ALT_REPO, DAMAGE_ALT_FILE = "Danishali273/Car-Damage-Type-Segmentation", "best.pt"
PARTS_REPO, PARTS_FILE = "mitbersh/car-parts-segmentation", "parts_segmentation.pt"
CAR_MODEL_CANDIDATES = ("yolo26n-seg.pt", "yolo11n-seg.pt")

# DAMAGE_WEIGHTS=models/damage/damage_alt.pt en el .env para cambiar de modelo de daños
DAMAGE_WEIGHTS = Path(os.getenv("DAMAGE_WEIGHTS", MODELS_DIR / "damage_segmentation.pt"))
PARTS_WEIGHTS = Path(os.getenv("PARTS_WEIGHTS", MODELS_DIR / "carparts_seg.pt"))
DEVICE = os.getenv("DAMAGE_DEVICE", "cpu")

DAMAGE_IMGSZ = 896
PARTS_IMGSZ = 768
CAR_IMGSZ = 640

# --- Vídeo -------------------------------------------------------------------
SAMPLE_FPS = 2.0
MAX_SIDE = 1280             # lado largo máximo de los fotogramas procesados
BLUR_MIN = 25.0             # nitidez (var. Laplaciano, percentil 90 por bloques) mínima
AZIMUTH_SMOOTH = 2          # radio (en fotogramas) del suavizado circular del azimut

# --- Detección ---------------------------------------------------------------
DAMAGE_CONF = 0.25
PARTS_CONF = 0.25
CAR_CONF = 0.25
MIN_INSIDE_CAR = 0.70       # fracción mínima del daño dentro de la máscara del coche
MIN_DAMAGE_AREA = 0.0004    # área mínima del daño (fracción del fotograma)
MAX_DAMAGE_AREA = 0.12      # más grande = casi siempre un reflejo o el coche de al lado
MIN_CAR_AREA = 0.08         # si el coche ocupa menos, el fotograma no sirve
# Confianza mínima por clase (las clases con muchos falsos positivos en vídeo suben)
CLASS_MIN_CONF = {"scratch": 0.30, "dent": 0.35, "crack": 0.35,
                  "glass_shatter": 0.45, "lamp_broken": 0.45, "tire_flat": 0.50}

# Escalas de inferencia de daños: en vídeo de móvil el modelo es inestable entre escalas;
# unir dos sube el recall y la agregación temporal quita el ruido. (896,) = más rápido.
DAMAGE_SCALES = (896,)   # --scales 896,1280 en el CLI
# Clases admitidas por zona (base_areas.json del autor del modelo). Fuera de su zona, una
# clase se reetiqueta (p.ej. un "far trencat" sobre el para-xocs suele ser un cop; sobre una
# llanta, una rascada) con conf × RELABEL_PENALTY, o se descarta si es None.
AREA_CLASSES = {
    "body": {"dent", "scratch", "crack"},
    "glass": {"crack", "glass_shatter", "scratch"},
    "optics": {"lamp_broken", "crack", "glass_shatter", "scratch"},
    "wheels": {"tire_flat", "dent", "scratch", "crack"},
}
RELABEL = {
    ("body", "lamp_broken"): "dent", ("body", "glass_shatter"): "dent", ("body", "tire_flat"): None,
    ("glass", "dent"): None, ("glass", "lamp_broken"): None, ("glass", "tire_flat"): None,
    ("optics", "dent"): "lamp_broken", ("optics", "tire_flat"): None,
    ("wheels", "lamp_broken"): "scratch", ("wheels", "glass_shatter"): "scratch",
}
RELABEL_PENALTY = 0.8
# El entorno de la matrícula (marco, tornillos, rejilla de debajo) da muchos falsos positivos:
# se descartan los daños con el centro a menos de PLATE_MARGIN alturas de matrícula de ella.
PLATE_MARGIN = 1.5


def part_area(part: str) -> str:
    if "wheel" in part:
        return "wheels"
    if "headlight" in part or "tail_light" in part:
        return "optics"
    if "windshield" in part or "window" in part:
        return "glass"
    return "body"


# --- Agregación --------------------------------------------------------------
GROUP_MAX_GAP_S = 1.5       # separación máxima entre fotogramas del mismo daño
GROUP_MAX_DIST = 0.25       # distancia máxima entre centros de bbox (normalizada)
MIN_FRAMES = 2              # vistas mínimas para aceptar un daño (quita reflejos)
CLASS_MIN_FRAMES = {"glass_shatter": 8}   # los reflejos del parabrisas duran varios segundos
MIN_SCORE = 0.40            # conf_max · sqrt(min(1, n_frames/4)) mínima para salir en la ficha
VIEWS_PER_DAMAGE = 3        # fotogramas por daño para la web y el informe (mejor + otros ángulos)
MAX_DAMAGES = 8             # tope de daños en la ficha (los de mayor puntuación)

# --- Juez Gemini (judge.py) ---------------------------------------------------
# Revisa cada candidato y descarta los falsos positivos (juntas, reflejos, logotipos...).
# Con el juez, el detector es más permisivo (más candidatos) y Gemini filtra.
# Clave propia del vídeo (otro proyecto de Google, para no gastar la cuota de las ruedas); si no, la general
GEMINI_KEY = os.getenv("DAMAGE_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
JUDGE_ENABLED = os.getenv("DAMAGE_JUDGE", "1") == "1"          # necesita una clave de Gemini
JUDGE_MODEL = os.getenv("DAMAGE_JUDGE_MODEL", "gemini-flash-latest")
JUDGE_MODEL_FALLBACK = os.getenv("DAMAGE_JUDGE_MODEL_FALLBACK", "gemini-flash-lite-latest")
# Los golpes son lo que Gemini más se inventa (reflejos, la silueta de quien graba): piden más seguridad
JUDGE_MIN_CONF_CLASS = {"dent": 0.85}
JUDGE_MIN_CONF = 0.6            # seguridad mínima de Gemini para aceptar un daño
JUDGE_WORKERS = 2               # llamadas en paralelo (más = más 429/503)
JUDGE_RETRY_WAIT_S = 4.0        # pausa antes de reintentar un candidato que falló
JUDGE_CONF_SCALE = 0.8          # con juez, umbrales de confianza del detector × esto
JUDGE_CANDIDATE_MIN_SCORE = 0.25
JUDGE_MAX_CANDIDATES = 14       # tope de llamadas a Gemini por vídeo
# Demo con rayadas simuladas con rotulador/cinta negra: Gemini las cuenta como 'scratch'.
JUDGE_DEMO_BLACK_MARKS = os.getenv("DAMAGE_DEMO_BLACK_MARKS", "0") == "1"
# Gemini como segundo detector sobre fotogramas clave (gemini_scan.py): encuentra lo que YOLO no ve
GEMINI_SCAN_ENABLED = os.getenv("DAMAGE_GEMINI_SCAN", "1") == "1"   # solo si el juez está activo
GEMINI_SCAN_FRAMES = 12         # fotogramas clave por vuelta (uno cada ~30°): 12 llamadas
GEMINI_SCAN_MIN_CONF = 0.7      # seguridad mínima de Gemini para un hallazgo propio
# Vídeos de demo (por nombre) que activan solos las marcas negras: los que contengan alguna de estas palabras
DEMO_MARKS_VIDEOS = [w.strip().lower() for w in os.getenv("DAMAGE_DEMO_MARKS_VIDEOS", "marcas,marks").split(",") if w.strip()]

# --- Traducciones ------------------------------------------------------------
# Nombre del modelo -> clase canónica
CLASS_CANON = {"dent": "dent", "scratch": "scratch", "crack": "crack",
               "glass shatter": "glass_shatter", "lamp broken": "lamp_broken",
               "tire flat": "tire_flat"}
CLASS_CA = {"scratch": "Ratllada", "dent": "Cop", "crack": "Esquerda",
            "glass_shatter": "Vidre trencat", "lamp_broken": "Far trencat",
            "tire_flat": "Roda punxada"}
CLASS_COLOR = {"scratch": "#f2b705", "dent": "#e4572e", "crack": "#a23b72",
               "glass_shatter": "#2e86ab", "lamp_broken": "#7b2cbf", "tire_flat": "#3d3d3d"}

PART_CA = {
    "front_bumper": "Para-xocs davanter", "back_bumper": "Para-xocs posterior",
    "grille": "Calandra", "hood": "Capó", "roof": "Sostre", "trunk": "Porta del maleter",
    "windshield": "Parabrisa", "back_windshield": "Lluna posterior",
    "license_plate": "Matrícula",
    "front_left_door": "Porta davantera esquerra", "front_right_door": "Porta davantera dreta",
    "back_left_door": "Porta posterior esquerra", "back_right_door": "Porta posterior dreta",
    "front_left_window": "Vidre davanter esquerre", "front_right_window": "Vidre davanter dret",
    "back_left_window": "Vidre posterior esquerre", "back_right_window": "Vidre posterior dret",
    "front_left_wheel": "Roda davantera esquerra", "front_right_wheel": "Roda davantera dreta",
    "back_left_wheel": "Roda posterior esquerra", "back_right_wheel": "Roda posterior dreta",
    "left_fender": "Aleta davantera esquerra", "right_fender": "Aleta davantera dreta",
    "left_quarter_panel": "Aleta posterior esquerra", "right_quarter_panel": "Aleta posterior dreta",
    "left_rocker_panel": "Estrep esquerre", "right_rocker_panel": "Estrep dret",
    "left_headlight": "Far esquerre", "right_headlight": "Far dret",
    "left_tail_light": "Pilot posterior esquerre", "right_tail_light": "Pilot posterior dret",
    "left_mirror": "Retrovisor esquerre", "right_mirror": "Retrovisor dret",
    # piezas genéricas (fallback heurístico sin lado)
    "side_panel": "Lateral", "unknown": "Carrosseria",
}

# Castellano (la web de recepción está en castellano)
CLASS_ES = {"scratch": "Rayada", "dent": "Golpe", "crack": "Grieta",
            "glass_shatter": "Cristal roto", "lamp_broken": "Faro roto", "tire_flat": "Rueda pinchada"}
PART_ES = {
    "front_bumper": "Paragolpes delantero", "back_bumper": "Paragolpes trasero",
    "grille": "Calandra", "hood": "Capó", "roof": "Techo", "trunk": "Portón / maletero",
    "windshield": "Parabrisas", "back_windshield": "Luna trasera", "license_plate": "Matrícula",
    "front_left_door": "Puerta delantera izquierda", "front_right_door": "Puerta delantera derecha",
    "back_left_door": "Puerta trasera izquierda", "back_right_door": "Puerta trasera derecha",
    "front_left_window": "Ventanilla delantera izquierda", "front_right_window": "Ventanilla delantera derecha",
    "back_left_window": "Ventanilla trasera izquierda", "back_right_window": "Ventanilla trasera derecha",
    "front_left_wheel": "Rueda delantera izquierda", "front_right_wheel": "Rueda delantera derecha",
    "back_left_wheel": "Rueda trasera izquierda", "back_right_wheel": "Rueda trasera derecha",
    "left_fender": "Aleta delantera izquierda", "right_fender": "Aleta delantera derecha",
    "left_quarter_panel": "Aleta trasera izquierda", "right_quarter_panel": "Aleta trasera derecha",
    "left_rocker_panel": "Estribo izquierdo", "right_rocker_panel": "Estribo derecho",
    "left_headlight": "Faro izquierdo", "right_headlight": "Faro derecho",
    "left_tail_light": "Piloto trasero izquierdo", "right_tail_light": "Piloto trasero derecho",
    "left_mirror": "Retrovisor izquierdo", "right_mirror": "Retrovisor derecho",
    "side_panel": "Lateral", "unknown": "Carrocería",
}

# Género del nombre catalán de la pieza (para "al" / "a la" / "a l'")
FEMININE = {"Calandra", "Porta", "Lluna", "Matrícula", "Roda", "Aleta", "Carrosseria"}


def part_phrase_ca(part: str) -> str:
    """'front_bumper' -> 'al para-xocs davanter'; 'left_fender' -> "a l'aleta davantera esquerra"."""
    name = PART_CA.get(part, part)
    low = name[0].lower() + name[1:]
    if low[0] in "aeiouàèéíòóú" or (low[0] == "h" and low[1] in "aeiou"):
        return f"a l'{low}"
    return f"a la {low}" if name.split()[0] in FEMININE else f"al {low}"


# Pieza canónica -> malla(s) del visor 3D (coche procedural o GLB con estos nombres)
PART_TO_MESH = {
    "front_bumper": ["Bumper_F"], "back_bumper": ["Bumper_R"], "grille": ["Grille"],
    "hood": ["Hood"], "roof": ["Roof"], "trunk": ["Trunk"],
    "windshield": ["Windshield"], "back_windshield": ["Rear_Window"],
    "license_plate": ["Plate_F", "Plate_R"],
    "front_left_door": ["Door_FL"], "front_right_door": ["Door_FR"],
    "back_left_door": ["Door_RL"], "back_right_door": ["Door_RR"],
    "front_left_window": ["Window_FL"], "front_right_window": ["Window_FR"],
    "back_left_window": ["Window_RL"], "back_right_window": ["Window_RR"],
    "front_left_wheel": ["Wheel_FL"], "front_right_wheel": ["Wheel_FR"],
    "back_left_wheel": ["Wheel_RL"], "back_right_wheel": ["Wheel_RR"],
    "left_fender": ["Fender_FL"], "right_fender": ["Fender_FR"],
    "left_quarter_panel": ["Quarter_RL"], "right_quarter_panel": ["Quarter_RR"],
    "left_rocker_panel": ["Rocker_L"], "right_rocker_panel": ["Rocker_R"],
    "left_headlight": ["Headlight_L"], "right_headlight": ["Headlight_R"],
    "left_tail_light": ["Taillight_L"], "right_tail_light": ["Taillight_R"],
    "left_mirror": ["Mirror_L"], "right_mirror": ["Mirror_R"],
    "side_panel": [], "unknown": [],
}

# Dirección (azimut, grados) desde la que se ve mejor cada pieza. Sirve para estimar el
# azimut de cada fotograma a partir de las piezas visibles. None = no informa (matrícula).
PART_AZIMUTH = {
    "front_bumper": 0, "grille": 0, "hood": 0, "windshield": 0,
    "back_bumper": 180, "trunk": 180, "back_windshield": 180,
    "right_headlight": 35, "right_fender": 60, "right_mirror": 75,
    "front_right_door": 90, "front_right_window": 90, "right_rocker_panel": 90,
    "front_right_wheel": 70, "back_right_wheel": 110,
    "back_right_door": 100, "back_right_window": 100,
    "right_quarter_panel": 130, "right_tail_light": 150,
    "left_headlight": 325, "left_fender": 300, "left_mirror": 285,
    "front_left_door": 270, "front_left_window": 270, "left_rocker_panel": 270,
    "front_left_wheel": 290, "back_left_wheel": 250,
    "back_left_door": 260, "back_left_window": 260,
    "left_quarter_panel": 230, "left_tail_light": 210,
    "roof": None, "license_plate": None,
}


def canon_part(name: str) -> str:
    """'left_front-door' -> 'front_left_door'; 'back-bumper' -> 'back_bumper'."""
    name = name.replace("-", "_").replace(" ", "_")
    for side in ("left", "right"):
        if name.startswith(side + "_"):
            rest = name[len(side) + 1:]
            for pos in ("front", "back"):
                if rest.startswith(pos + "_"):
                    return f"{pos}_{side}_{rest[len(pos) + 1:]}"
    return name


def canon_class(name: str) -> str:
    return CLASS_CANON.get(name, name.replace("-", "_").replace(" ", "_"))


def part_side(part: str) -> str:
    """Zona del coche para el JSON: front / back / left / right / top."""
    if "left" in part:
        return "left"
    if "right" in part:
        return "right"
    if part in ("roof",):
        return "top"
    if part in ("back_bumper", "trunk", "back_windshield"):
        return "back"
    if part in ("front_bumper", "grille", "hood", "windshield"):
        return "front"
    return "unknown"


def export_front_config(path: Path = WEB_DIR / "viewer3d" / "part_to_mesh.json") -> None:
    """Exporta los mapeos que usa el visor (mismo origen que el backend)."""
    path.write_text(json.dumps({"PART_TO_MESH": PART_TO_MESH, "PART_CA": PART_CA, "PART_ES": PART_ES,
                                "CLASS_CA": CLASS_CA, "CLASS_ES": CLASS_ES, "CLASS_COLOR": CLASS_COLOR},
                               ensure_ascii=False, indent=1), encoding="utf-8")
