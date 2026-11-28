"""Modelos Pydantic: contrato entre pipeline, API y app."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .config import Rol


class Incidencia(BaseModel):
    codigo: str
    gravedad: Literal["error", "aviso"]
    mensaje: str  # texto para mostrar al recepcionista en la app


class MetricasImagen(BaseModel):
    ancho: int
    alto: int
    nitidez: float = Field(description="p90 de var(Laplaciano) en bloques 8x8, imagen normalizada a 1024 px")
    brillo: float
    rango_dinamico: float = Field(description="p99 - p1 del gris")
    frac_saturados: float
    frac_oscuros: float


class Circulo(BaseModel):
    cx: float
    cy: float
    r: float


class GeometriaRueda(BaseModel):
    """Resultado de localizar la rueda en la foto de rueda completa (px de la imagen original)."""
    centroide: tuple[float, float]
    radio_neumatico: float | None = None
    radio_llanta: float | None = None
    fuente: Literal["hough", "gemini", "hough+gemini"]
    confianza: float = Field(ge=0, le=1)
    circulos_hough: list[Circulo] = []
    centroide_gemini: tuple[float, float] | None = None
    desacuerdo: float | None = Field(None, description="dist(Hough, Gemini) / radio neumático")


class OCRCheck(BaseModel):
    """Respuesta estructurada de Gemini para el check de validez (no es la extracción final)."""
    tipo_imagen: Literal["rueda_completa", "flanco_primer_plano", "otro"] = Field(
        description="rueda_completa: se ve la rueda entera. flanco_primer_plano: zoom a una parte del flanco con texto.")
    neumatico_visible: bool
    texto_detectado: bool = Field(description="Hay texto en relieve en el flanco del neumático")
    textos: list[str] = Field(description="Fragmentos de texto legibles del neumático, tal cual se ven")
    contiene_medida: bool = Field(description="Se ve una medida tipo 205/55R16")
    contiene_dot: bool = Field(description="Se ve un código DOT (acaba en 4 dígitos semana+año)")
    legibilidad: float = Field(description="0 = ilegible, 1 = perfectamente legible")
    problemas: list[Literal["desenfocada", "oscura", "reflejo", "cortada", "lejos", "angulo", "suciedad", "otro"]]
    rotacion: Literal["0", "90", "180", "270"] = Field(
        "0", description="Grados en sentido HORARIO que hay que girar la imagen para que el texto principal quede derecho")
    bbox_texto: list[int] | None = Field(
        None, description="Caja del texto clave (medida o DOT) [ymin, xmin, ymax, xmax] normalizada 0-1000")
    bbox_neumatico: list[int] | None = Field(
        None, description="Caja del neumático entero [ymin, xmin, ymax, xmax] normalizada 0-1000, si se ve entero")
    bbox_llanta: list[int] | None = Field(
        None, description="Caja de la llanta metálica [ymin, xmin, ymax, xmax] normalizada 0-1000, si se ve entera")


class CheckImagen(BaseModel):
    ruta: str
    rol: Rol
    ok: bool
    metricas: MetricasImagen | None = None
    geometria: GeometriaRueda | None = None
    ocr: OCRCheck | None = None
    modelo_ocr: str | None = None
    incidencias: list[Incidencia] = []


class CheckRueda(BaseModel):
    captura: str
    posicion: str
    ok: bool
    imagenes: dict[Rol, CheckImagen] = {}
    faltan: list[Rol] = []
    repetir: list[Rol] = Field([], description="Fotos que la app debe pedir otra vez")


# --- Paso 3: extracción ------------------------------------------------------
class CampoLeido(BaseModel):
    """Lo que devuelve Gemini por campo: el texto TAL CUAL se ve (sin corregir)."""
    texto: str | None = Field(description="Texto exacto como aparece en el neumático; null si no se ve")
    confianza: float = Field(description="0-1: 1 = todos los caracteres se leen sin duda; baja si alguno es dudoso")
    foto: Literal["rueda", "medida", "dot"] | None = Field(None, description="Foto en la que se ha leído")


class LecturaGemini(BaseModel):
    """Respuesta estructurada de Gemini Flash para UNA rueda (todas sus fotos a la vez)."""
    marca: CampoLeido = Field(description="Fabricante, p.ej. NEXEN, GOODYEAR, MICHELIN")
    modelo: CampoLeido = Field(description="Nombre comercial, p.ej. N'blue S, EfficientGrip Performance 2")
    medida: CampoLeido = Field(description="Solo ancho/perfil, construcción y llanta, p.ej. 205/55R16")
    indice_carga: CampoLeido = Field(description="Número que sigue a la medida, p.ej. 94")
    velocidad: CampoLeido = Field(description="Letra que sigue al índice de carga, p.ej. V o W")
    dot: CampoLeido = Field(description="Código DOT completo, con los 4 dígitos finales de semana+año, p.ej. DOT 1A50F WX1R 2125")


NivelConfianza = Literal["alta", "media", "baja"]


class Campo(BaseModel):
    """Un campo de la ficha de la rueda, listo para la UI."""
    valor: str | None = Field(description="Valor normalizado (lo que se guarda si el técnico lo acepta)")
    confianza: float = Field(ge=0, le=1)
    nivel: NivelConfianza = Field(description="alta=verde, media=ámbar, baja=rojo (umbrales en config.UmbralesConfianza)")
    extra: dict = Field({}, description="Datos derivados: ancho_mm, kg, kmh, semana, anio, antiguedad_anios...")
    lecturas: list[str | None] = Field([], description="Texto crudo de cada lectura de Gemini")
    regla: Literal["ok", "corregido", "invalido", "vacio"]
    motivos: list[str] = Field([], description="Por qué la confianza no es máxima (para enseñar al técnico)")
    foto: str | None = None


class LecturaRueda(BaseModel):
    """Salida del pipeline por rueda. Se guarda en processed/<captura>/<pos>/lectura.json."""
    captura: str
    posicion: str
    campos: dict[str, Campo]
    confianza_global: float = Field(description="Mínimo de los campos clave (medida, índice, velocidad, dot)")
    needs_review: bool = Field(description="Algún campo clave no tiene confianza alta")
    umbrales: dict[str, float]
    modelo: str
    lecturas: int
    fotos: dict[str, str] = {}
    confirmado: bool = Field(False, description="Lo pone la UI cuando el técnico valida la ficha")
