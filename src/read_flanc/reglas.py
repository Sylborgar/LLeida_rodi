"""Paso 4: normalización y validación con reglas (sin red).

Cada función recibe el texto tal cual lo leyó Gemini y devuelve un `Regla`:
  estado = "ok"         el valor cumple el formato y las tablas
           "corregido"  se ha corregido algo (O->0 en el DOT, marca por fuzzy...) -> confianza algo menor
           "invalido"   no cumple el formato / rangos -> confianza baja, el técnico debe revisar
           "vacio"      no se leyó nada
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from rapidfuzz import fuzz, process, utils

# --- Tablas -------------------------------------------------------------------
# Índice de carga -> kg por neumático (ETRTO / ISO 4000)
INDICE_CARGA_KG = {
    60: 250, 61: 257, 62: 265, 63: 272, 64: 280, 65: 290, 66: 300, 67: 307, 68: 315, 69: 325,
    70: 335, 71: 345, 72: 355, 73: 365, 74: 375, 75: 387, 76: 400, 77: 412, 78: 425, 79: 437,
    80: 450, 81: 462, 82: 475, 83: 487, 84: 500, 85: 515, 86: 530, 87: 545, 88: 560, 89: 580,
    90: 600, 91: 615, 92: 630, 93: 650, 94: 670, 95: 690, 96: 710, 97: 730, 98: 750, 99: 775,
    100: 800, 101: 825, 102: 850, 103: 875, 104: 900, 105: 925, 106: 950, 107: 975, 108: 1000,
    109: 1030, 110: 1060, 111: 1090, 112: 1120, 113: 1150, 114: 1180, 115: 1215, 116: 1250,
    117: 1285, 118: 1320, 119: 1360, 120: 1400, 121: 1450, 122: 1500, 123: 1550, 124: 1600,
    125: 1650, 126: 1700,
}
# Código de velocidad -> km/h
VELOCIDAD_KMH = {"L": 120, "M": 130, "N": 140, "P": 150, "Q": 160, "R": 170, "S": 180, "T": 190,
                 "U": 200, "H": 210, "V": 240, "W": 270, "Y": 300}

MARCAS = [
    "Michelin", "Bridgestone", "Goodyear", "Continental", "Pirelli", "Dunlop", "Hankook", "Kumho",
    "Nexen", "Yokohama", "Toyo", "Falken", "Firestone", "BFGoodrich", "Uniroyal", "Kleber", "Nokian",
    "Vredestein", "Barum", "General", "Cooper", "Maxxis", "GT Radial", "Sava", "Fulda", "Semperit",
    "Avon", "Laufenn", "Nankang", "Kenda", "Linglong", "Sailun", "Triangle", "Westlake", "Goodride",
    "Federal", "Achilles", "Riken", "Tigar", "Debica", "Matador", "Apollo", "Infinity", "Rotalla",
    "Imperial", "Minerva", "Tracmax", "Aplus", "Firemax", "Landsail", "Davanti", "Petlas", "Lassa",
    "Starmaxx", "Viking", "Gislaved", "Marshal", "Roadstone", "Toyo", "Cachland", "Kormoran",
]


@dataclass
class Regla:
    estado: str                      # ok | corregido | invalido | vacio
    valor: str | None = None         # valor normalizado
    extra: dict = field(default_factory=dict)
    motivo: str = ""


def _limpio(t: str | None) -> str:
    return re.sub(r"\s+", " ", (t or "").strip().upper())


# --- Medida -------------------------------------------------------------------
_MEDIDA = re.compile(r"(\d{3})\s*/\s*(\d{2})\s*(Z?R|D|B)\s*(\d{2}(?:[.,]5)?)")


def medida(texto: str | None) -> Regla:
    t = _limpio(texto)
    if not t:
        return Regla("vacio")
    # confusiones típicas en campos numéricos
    t2 = t.translate(str.maketrans({"O": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2"}))
    # ...pero la R / ZR de construcción no se toca
    t2 = re.sub(r"(\d{2})\s*([Z2]?)\s*R", lambda m: m.group(1) + ("ZR" if m.group(2) else "R"), t2)
    m = _MEDIDA.search(t2) or _MEDIDA.search(t)
    if not m:
        return Regla("invalido", motivo=f"formato de medida no reconocido: {texto!r}")
    ancho, perfil, cons, llanta = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4).replace(",", ".")
    valor = f"{ancho}/{perfil}{cons}{llanta}"
    extra = {"ancho_mm": ancho, "perfil": perfil, "construccion": cons, "llanta_pulgadas": float(llanta)}
    if not (125 <= ancho <= 355 and ancho % 5 == 0):
        return Regla("invalido", valor, extra, f"ancho {ancho} fuera de rango (125-355, múltiplo de 5)")
    if not (20 <= perfil <= 90 and perfil % 5 == 0):
        return Regla("invalido", valor, extra, f"perfil {perfil} fuera de rango (20-90, múltiplo de 5)")
    if not (12 <= float(llanta) <= 24):
        return Regla("invalido", valor, extra, f"llanta {llanta} fuera de rango (12-24)")
    corregido = valor.replace(" ", "") not in t.replace(" ", "")
    return Regla("corregido" if corregido else "ok", valor, extra, "caracteres corregidos" if corregido else "")


# --- Índice de carga y velocidad ---------------------------------------------
def indice_carga(texto: str | None) -> Regla:
    t = _limpio(texto).translate(str.maketrans({"O": "0", "I": "1", "S": "5", "B": "8"}))
    if not t:
        return Regla("vacio")
    m = re.search(r"\d{2,3}", t)
    if not m:
        return Regla("invalido", motivo=f"índice de carga no numérico: {texto!r}")
    i = int(m.group())
    if i not in INDICE_CARGA_KG:
        return Regla("invalido", str(i), motivo=f"índice {i} fuera de tabla (60-126)")
    return Regla("ok", str(i), {"kg": INDICE_CARGA_KG[i]})


def velocidad(texto: str | None) -> Regla:
    t = re.sub(r"[^A-Z]", "", _limpio(texto))
    if not t:
        return Regla("vacio")
    c = t[-1]
    if c not in VELOCIDAD_KMH:
        return Regla("invalido", c, motivo=f"código de velocidad {c!r} no existe")
    return Regla("ok", c, {"kmh": VELOCIDAD_KMH[c]})


# --- DOT ----------------------------------------------------------------------
# El TIN del DOT no usa G, I, O, Q, S ni Z: si aparecen, son confusiones con dígitos.
_DOT_FIX = str.maketrans({"O": "0", "Q": "0", "I": "1", "S": "5", "Z": "2", "G": "6"})


def dot(texto: str | None, hoy: date | None = None) -> Regla:
    t = _limpio(texto)
    if not t:
        return Regla("vacio")
    cuerpo = re.sub(r"^D\s*[O0]\s*T\s*", "", t)  # quita el prefijo "DOT"
    fijo = cuerpo.translate(_DOT_FIX)
    corregido = fijo != cuerpo
    bloques = re.findall(r"[A-Z0-9]+", fijo)
    if not bloques:
        return Regla("invalido", motivo=f"DOT vacío: {texto!r}")
    fecha = bloques[-1]
    valor = "DOT " + " ".join(bloques)
    if not re.fullmatch(r"\d{4}", fecha):
        return Regla("invalido", valor, motivo=f"el DOT debe acabar en 4 dígitos (semana+año), no {fecha!r}")
    semana, anio = int(fecha[:2]), 2000 + int(fecha[2:])
    hoy = hoy or date.today()
    extra = {"semana": semana, "anio": anio}
    if not 1 <= semana <= 53:
        return Regla("invalido", valor, extra, f"semana {semana} fuera de 01-53")
    try:
        fabricado = date.fromisocalendar(anio, min(semana, 52), 1)
    except ValueError:
        return Regla("invalido", valor, extra, "fecha DOT imposible")
    if fabricado > hoy:
        return Regla("invalido", valor, extra, f"fecha de fabricación futura ({semana:02d}/{anio})")
    extra["antiguedad_anios"] = round((hoy - fabricado).days / 365.25, 1)
    return Regla("corregido" if corregido else "ok", valor, extra,
                 "letras imposibles en el DOT corregidas (O->0, I->1...)" if corregido else "")


# --- Marca --------------------------------------------------------------------
def marca(texto: str | None) -> Regla:
    t = (texto or "").strip()
    if not t:
        return Regla("vacio")
    consulta = t.replace("0", "O")  # G00DYEAR -> GOODYEAR
    m = process.extractOne(consulta, MARCAS, scorer=fuzz.WRatio, processor=utils.default_process)
    if m and m[1] >= 85:
        nombre = m[0]
        return Regla("ok" if nombre.lower() == t.lower() else "corregido", nombre,
                     motivo="" if nombre.lower() == t.lower() else f"{t!r} -> {nombre} (similitud {m[1]:.0f})")
    return Regla("invalido", t, motivo=f"marca {t!r} no está en la lista de marcas conocidas")


def modelo(texto: str | None) -> Regla:
    t = (texto or "").strip()
    return Regla("ok", t) if t else Regla("vacio")
