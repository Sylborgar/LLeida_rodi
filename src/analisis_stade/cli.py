"""CLI para el script de corrección: JSON por imagen / por rueda, sin MySQL ni máscara.

Método de sombras (recomendado; foto con linterna lateral + opcional ambiente y otra luz):
    python -m src.analisis_stade.cli --lit p1_left.jpg --ambient p1_amb.jpg [--lit2 p1_right.jpg] --out out.json
Rueda completa (una foto por TWI; carpeta con p<N>_amb.jpg, p<N>_left.jpg, p<N>_right.jpg):
    python -m src.analisis_stade.cli --session fotos/rueda1 --out out.json
Método monocular (Depth Anything; una foto normal; poco fiable en mm):
    python -m src.analisis_stade.cli --images a.jpg [b.jpg ...] --out out.json

Nunca peta: si algo falla, el JSON lleva needs_review=true y `reason`.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import RESULTS_DIR, Params


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Rodi Vision · profundidad del dibujo + mapa de desgaste")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--images", nargs="+", help="método monocular (Depth Anything)")
    src.add_argument("--lit", nargs="+", help="método de sombras: foto(s) con linterna lateral")
    src.add_argument("--session", help="carpeta de una rueda: p<N>_<amb|left|right>.jpg")
    ap.add_argument("--ambient", nargs="*", help="foto(s) sin linterna (mismo orden que --lit)")
    ap.add_argument("--lit2", nargs="*", help="foto(s) con la linterna al otro lado")
    ap.add_argument("--light", default="auto", choices=["auto", "left", "right"], help="lado de la linterna en --lit")
    ap.add_argument("--out", required=True, help="JSON de salida")
    ap.add_argument("--mask", help="mask_json opcional (tread_quad_px...)")
    ap.add_argument("--markers", help="OUTSIDE/INSIDE/ROTATION leídos en el flanco, separados por comas")
    ap.add_argument("--tire-position", default=None)
    ap.add_argument("--tire-id", default=None)
    ap.add_argument("--depth-size", type=int, default=None, help="monocular: 518 o 770")
    ap.add_argument("--artifacts-dir", default=None, help=f"por defecto {RESULTS_DIR}/<id>")
    ap.add_argument("--no-artifacts", action="store_true")
    ap.add_argument("--no-roboflow", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING)
    mask = json.loads(Path(a.mask).read_text(encoding="utf-8")) if a.mask else None
    save = not a.no_artifacts

    def art(name):
        return Path(a.artifacts_dir) / name if a.artifacts_dir else None

    if a.session:
        from .session import analyze_tire, scan_folder

        tid = a.tire_id or Path(a.session).name
        pos = scan_folder(a.session)
        if not pos:
            out = {"tire_id": tid, "needs_review": True, "reason": "carpeta sin fotos p<N>_<luz>.jpg", "positions": []}
        else:
            out = analyze_tire(pos, markers=a.markers, tire_position=a.tire_position, tire_id=tid,
                               out_dir=art(tid), save=save, mask_json=mask)
        print(f"{tid}: estado={out.get('status')} medias={out.get('depth_mm_mean')} patrones={out.get('wear_pattern')}",
              file=sys.stderr)
    elif a.lit:
        from .pipeline_shadow import analyze_shadow_safe

        out = []
        amb = a.ambient or []
        l2 = a.lit2 or []
        for i, lit in enumerate(a.lit):
            stem = Path(lit).stem
            r = analyze_shadow_safe(lit, ambient=amb[i] if i < len(amb) else None, lit2=l2[i] if i < len(l2) else None,
                                    light=a.light, mask_json=mask, photo_id=stem, tire_position=a.tire_position,
                                    markers=a.markers, out_dir=art(stem), save=save)
            r["image"] = str(lit)
            out.append(r)
            print(f"{lit}: {r.get('depth_mm')} status={r.get('status')} conf={r.get('confidence')} "
                  f"review={r.get('needs_review')}", file=sys.stderr)
    else:
        from .pipeline import analyze_safe

        params = Params()
        if a.depth_size:
            params.depth_input_size = a.depth_size
        out = []
        for img in a.images:
            stem = Path(img).stem
            r = analyze_safe(img, mask_json=mask, photo_id=stem, tire_position=a.tire_position, markers=a.markers,
                             params=params, out_dir=art(stem), save=save, use_roboflow=not a.no_roboflow)
            r["image"] = str(img)
            out.append(r)
            print(f"{img}: {r.get('depth_mm')} status={r.get('status')} conf={r.get('confidence')} "
                  f"review={r.get('needs_review')}", file=sys.stderr)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
