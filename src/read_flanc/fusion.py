"""Paso 5: fusión de las lecturas de Gemini + reglas -> valor, confianza y nivel por campo.

Gemini no da una probabilidad calibrada, así que la confianza de cada campo combina 3 señales:

    confianza = 0.4 * modelo   (confianza que declara Gemini, media de las lecturas)
              + 0.4 * acuerdo  (fracción de lecturas independientes que dan el mismo valor normalizado)
              + 0.2 * regla    (ok = 1, corregido = 0.7, inválido = 0)

    - Si la regla dice "inválido", la confianza se limita a 0.4 (siempre "baja").
    - Con una sola lectura, `acuerdo` vale 0.75 (no se puede comprobar).

El nivel (alta/media/baja -> verde/ámbar/rojo en la UI) sale de config.UmbralesConfianza.
Es una heurística: hay que calibrarla con labels.csv (notebook 02). Lo que se busca es que
en "alta" casi no haya errores.
"""
from __future__ import annotations

import re
import statistics

from . import reglas
from .config import UMBRALES_CONF, UmbralesConfianza
from .schemas import Campo, CampoLeido, LecturaGemini, LecturaRueda

REGLAS = {
    "marca": reglas.marca,
    "modelo": reglas.modelo,
    "medida": reglas.medida,
    "indice_carga": reglas.indice_carga,
    "velocidad": reglas.velocidad,
    "dot": reglas.dot,
}
CAMPOS_CLAVE = ("medida", "indice_carga", "velocidad", "dot")
PESO_MODELO, PESO_ACUERDO, PESO_REGLA = 0.4, 0.4, 0.2
PUNTOS_REGLA = {"ok": 1.0, "corregido": 0.7, "invalido": 0.0}
TOPE_INVALIDO = 0.4
ACUERDO_SIN_COMPARAR = 0.75


def _norm(v: str | None) -> str:
    return re.sub(r"[\s'’\-]", "", (v or "").upper())


def combinar_campo(nombre: str, leidos: list[CampoLeido], u: UmbralesConfianza = UMBRALES_CONF) -> Campo:
    regla_fn = REGLAS[nombre]
    evals = [(c, regla_fn(c.texto)) for c in leidos]
    textos = [c.texto for c in leidos]
    utiles = [(c, r) for c, r in evals if r.estado != "vacio"]
    if not utiles:
        return Campo(valor=None, confianza=0.0, nivel="baja", lecturas=textos, regla="vacio",
                     motivos=["no se ha leído en ninguna foto"])

    # Valor elegido: primero el que cumple las reglas (ok o corregido cuentan igual: corregir O->0
    # es seguro), después el de más confianza del modelo
    orden = {"ok": 1, "corregido": 1, "invalido": 0}
    c_sel, r_sel = max(utiles, key=lambda cr: (orden[cr[1].estado], cr[0].confianza))
    valor = r_sel.valor if r_sel.valor is not None else c_sel.texto

    motivos: list[str] = []
    if len(leidos) > 1:
        iguales = sum(1 for _, r in evals if r.valor is not None and _norm(r.valor) == _norm(valor))
        acuerdo = iguales / len(leidos)
        if acuerdo < 1:
            motivos.append("las lecturas no coinciden: " + " | ".join(str(t) for t in textos))
    else:
        acuerdo = ACUERDO_SIN_COMPARAR

    c_modelo = min(max(statistics.fmean(c.confianza for c, _ in utiles), 0.0), 1.0)
    if c_modelo < 0.8:
        motivos.append(f"Gemini no lo lee con seguridad ({c_modelo:.2f})")

    conf = PESO_MODELO * c_modelo + PESO_ACUERDO * acuerdo + PESO_REGLA * PUNTOS_REGLA[r_sel.estado]
    if r_sel.estado == "invalido":
        conf = min(conf, TOPE_INVALIDO)
    if r_sel.motivo:
        motivos.append(r_sel.motivo)
    conf = round(conf, 3)
    return Campo(valor=valor, confianza=conf, nivel=u.nivel(conf), extra=r_sel.extra, lecturas=textos,
                 regla=r_sel.estado, motivos=motivos, foto=c_sel.foto)


def fusionar(lecturas: list[LecturaGemini], captura: str = "", posicion: str = "", modelo: str = "",
             fotos: dict[str, str] | None = None, u: UmbralesConfianza = UMBRALES_CONF) -> LecturaRueda:
    campos = {n: combinar_campo(n, [getattr(l, n) for l in lecturas], u) for n in REGLAS}
    conf_global = min(campos[n].confianza for n in CAMPOS_CLAVE)
    return LecturaRueda(
        captura=captura, posicion=posicion, campos=campos,
        confianza_global=round(conf_global, 3),
        needs_review=any(campos[n].nivel != "alta" for n in CAMPOS_CLAVE),
        umbrales={"alta": u.alta, "media": u.media},
        modelo=modelo, lecturas=len(lecturas), fotos=fotos or {},
    )
