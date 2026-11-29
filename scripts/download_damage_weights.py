"""Descarga los pesos del módulo de daños (vídeo 360°) a models/damage/.

    python scripts/download_damage_weights.py            # daños + piezas + coche
    python scripts/download_damage_weights.py --alt      # además el modelo de daños alternativo

Usa HF_TOKEN del .env solo si existe (los repos son públicos). Una vez descargado,
el pipeline funciona sin red.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from src.damage_360 import config as C  # noqa: E402


def _hf(repo: str, filename: str, dest: Path, extras: tuple[str, ...] = ()) -> None:
    from huggingface_hub import hf_hub_download

    token = os.getenv("HF_TOKEN") or None
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        print(f"  ya existe {dest.relative_to(ROOT)}")
    else:
        shutil.copy(hf_hub_download(repo, filename, token=token), dest)
        print(f"  {repo}/{filename} -> {dest.relative_to(ROOT)}")
    for extra in extras:  # catálogos/config que acompañan al modelo
        d = dest.parent / f"{dest.stem}.{extra}"
        if not d.is_file():
            shutil.copy(hf_hub_download(repo, extra, token=token), d)


def _ultralytics(name: str, dest: Path) -> None:
    """Pesos COCO oficiales: ultralytics los baja al cwd; los movemos a models/damage/."""
    if dest.is_file():
        print(f"  ya existe {dest.relative_to(ROOT)}")
        return
    from ultralytics import YOLO

    cwd = os.getcwd()
    os.chdir(dest.parent)
    try:
        YOLO(name)
    finally:
        os.chdir(cwd)
    print(f"  {name} -> {dest.relative_to(ROOT)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--alt", action="store_true", help="descarga también el modelo de daños alternativo")
    a = ap.parse_args()
    C.MODELS_DIR.mkdir(parents=True, exist_ok=True)

    print("Daños:")
    _hf(C.DAMAGE_REPO, C.DAMAGE_FILE, C.DAMAGE_WEIGHTS)
    if a.alt:
        _hf(C.DAMAGE_ALT_REPO, C.DAMAGE_ALT_FILE, C.MODELS_DIR / "damage_alt.pt")
    print("Piezas:")
    try:
        _hf(C.PARTS_REPO, C.PARTS_FILE, C.PARTS_WEIGHTS)
    except Exception as e:  # opcional: el pipeline tiene fallback heurístico
        print(f"  AVISO: no se pudo bajar el modelo de piezas ({e}); se usará la heurística")
    print("Coche (COCO):")
    for name in C.CAR_MODEL_CANDIDATES:
        try:
            _ultralytics(name, C.MODELS_DIR / name)
            break
        except Exception as e:
            print(f"  {name} no disponible ({e})")
    print("Hecho.")


if __name__ == "__main__":
    main()
