"""Daños en vídeo 360° desde la línea de comandos.

    python -m src.damage_360.cli data/video_360/jordi.mp4 --out data/damage/results/jordi --debug
    python -m src.damage_360.cli data/video_360/jordi.mp4 --raw     # imprime las detecciones crudas
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from . import config as C  # noqa: E402
from . import pipeline  # noqa: E402


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Detección de daños en un vídeo 360° del coche")
    ap.add_argument("video")
    ap.add_argument("--out", help="carpeta de salida (por defecto data/damage/results/<video>_<fecha>)")
    ap.add_argument("--fps", type=float, default=C.SAMPLE_FPS)
    ap.add_argument("--conf", type=float, default=C.DAMAGE_CONF)
    ap.add_argument("--scales", default=",".join(map(str, C.DAMAGE_SCALES)),
                    help="escalas de inferencia de daños, p.ej. 896,1280 (más recall, ~3x más lento)")
    ap.add_argument("--judge", dest="judge", action="store_true", default=None,
                    help="revisar los candidatos con Gemini (por defecto, si hay GEMINI_API_KEY)")
    ap.add_argument("--no-judge", dest="judge", action="store_false")
    ap.add_argument("--demo-marks", action="store_true",
                    help="demo: las marcas negras (rotulador/cinta) cuentan como rayadas")
    ap.add_argument("--debug", action="store_true", help="guarda frames_debug/ con overlays")
    ap.add_argument("--raw", action="store_true", help="imprime cada detección cruda")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    out = a.out or str(C.RESULTS_DIR / pipeline.session_id(a.video))

    def progress(i, n):
        if i % 10 == 0 or i == n:
            print(f"  {i}/{n} fotogramas", flush=True)

    doc = pipeline.run(a.video, out, fps=a.fps, conf=a.conf, scales=tuple(int(x) for x in a.scales.split(",")),
                       use_judge=a.judge, demo_marks=a.demo_marks or C.JUDGE_DEMO_BLACK_MARKS, debug=a.debug, raw=a.raw, progress=progress)
    print()
    print(open(os.path.join(out, "fitxa.txt"), encoding="utf-8").read())
    print(f"-> {out}/damages.json  ({doc['meta']['processing_s']} s, sentido {doc['meta']['direction']})")


if __name__ == "__main__":
    main()
