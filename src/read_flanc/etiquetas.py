"""Ground truth (data/wheels/labels/labels.csv). Formato explicado en data/README.md."""
from __future__ import annotations

import csv
from pathlib import Path

from .config import ETIQUETAS_CSV

CAMPOS = ["foto", "rol", "neumatico_id", "foto_valida", "motivo_no_valida", "rotacion", "marca", "modelo",
          "medida", "indice_carga", "velocidad", "dot", "dot_semana", "dot_anio", "verificado", "notas"]


def cargar(ruta: Path = ETIQUETAS_CSV) -> dict[str, dict[str, str]]:
    """{nombre_fichero: fila}. Celdas vacías -> ''."""
    if not ruta.exists():
        return {}
    with open(ruta, encoding="utf-8-sig", newline="") as f:  # utf-8-sig: tolera el BOM que mete Excel
        return {r["foto"]: {k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)}


def anadir_pendientes(fotos: list[Path], ruta: Path = ETIQUETAS_CSV) -> int:
    """Añade al CSV una fila vacía por cada foto que aún no esté etiquetada. Devuelve cuántas."""
    existentes = cargar(ruta)
    nuevas = [p.name for p in fotos if p.name not in existentes]
    if not nuevas:
        return 0
    ruta.parent.mkdir(parents=True, exist_ok=True)
    escribir_cabecera = not ruta.exists()
    with open(ruta, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        if escribir_cabecera:
            w.writeheader()
        for n in nuevas:
            w.writerow({"foto": n, "verificado": "no"})
    return len(nuevas)
