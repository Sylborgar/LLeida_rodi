"""Dataset de TWI con pocos datos: recortes + hojas de contacto para anotar (a mano o pidiéndoselo a Claude).

    python -m src.analisis_stade.twi_state.dataset --session data/fotos/rueda1 --tire rueda1 --out data/stade/twi_crops
    python -m src.analisis_stade.twi_state.dataset --images a_left.jpg b_left.jpg --out data/stade/twi_crops

Genera en --out:
  crops/<crop_id>.png        recorte del TWI (foto con linterna, rectificada) con su sombra
  features/<crop_id>.npy     características para el clasificador
  sheets/sheet_NN.png        hojas de contacto con el crop_id grande (para revisar o para que Claude anote)
  labels.csv                 una fila por TWI: rellenar class_visual (a_ras|casi|visible|hundido) y/o gauge_mm

Flujo para anotar con Claude: «anota data/stade/twi_crops» -> Claude mira sheets/*.png y escribe
class_visual en labels.csv. Las etiquetas visuales son orientativas; gauge_mm (profundímetro) manda.
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import cv2
import numpy as np

from .classifier import features
from .rules import CLASSES, rule_state

log = logging.getLogger(__name__)
COLS = ["crop_id", "tire", "position", "photo", "groove", "zone", "light", "y_rect", "rule_class", "rule_mm",
        "class_visual", "gauge_mm", "notes"]


def _crop(led, g, tw, size=(160, 220)):
    H, W = led.shape
    w = max(g.width, 0.02 * W)
    L = max(tw["y1"] - tw["y0"], 10)
    x0, x1 = int(max(0, g.x - 1.6 * w)), int(min(W, g.x + 1.6 * w))
    y0, y1 = int(max(0, tw["y0"] - 2.5 * L)), int(min(H, tw["y1"] + 2.5 * L))
    c = led[y0:y1, x0:x1]
    c = np.clip(c / max(np.percentile(c, 99), 1e-6) * 235, 0, 255).astype(np.uint8)
    return cv2.resize(c, size, interpolation=cv2.INTER_AREA)


def export_from_debug(debug, result, out: Path, tire: str, position, photo: str) -> list[dict]:
    """Recortes y filas de labels.csv de un análisis (pipeline_shadow) ya hecho."""
    (out / "crops").mkdir(parents=True, exist_ok=True)
    (out / "features").mkdir(parents=True, exist_ok=True)
    rows = []
    H = debug["rect"].H
    for li, m in enumerate(debug["meas"]):
        led = debug["leds"][li]
        for i, g in enumerate(debug["grooves"]):
            tw = m["twis"][i]
            if tw is None:
                continue
            cid = f"{tire}_p{position}_g{g.idx}_{m['side']}"
            cv2.imwrite(str(out / "crops" / f"{cid}.png"), _crop(led, g, tw))
            ft = features(m["shadows"][i], tw, led, g, H)
            if ft is not None:
                np.save(out / "features" / f"{cid}.npy", ft)
            st = rule_state(tw)
            rows.append({"crop_id": cid, "tire": tire, "position": position, "photo": photo, "groove": g.idx,
                         "zone": g.zone, "light": m["side"], "y_rect": round(tw["y"], 1),
                         "rule_class": st["class"] if st else "", "rule_mm": st["mm_from_ratio"] if st else "",
                         "class_visual": "", "gauge_mm": "", "notes": ""})
    return rows


def contact_sheets(out: Path, rows: list[dict], per_sheet: int = 16, cols: int = 4) -> list[Path]:
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    paths = []
    for k in range(0, len(rows), per_sheet):
        tiles = []
        for r in rows[k:k + per_sheet]:
            im = cv2.imread(str(out / "crops" / f"{r['crop_id']}.png"))
            im = cv2.copyMakeBorder(im, 34, 4, 4, 4, cv2.BORDER_CONSTANT, value=(30, 30, 30))
            cv2.putText(im, f"#{rows.index(r)}", (6, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2, cv2.LINE_AA)
            cv2.putText(im, r["zone"][:6], (90, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1, cv2.LINE_AA)
            tiles.append(im)
        while len(tiles) % cols:
            tiles.append(np.zeros_like(tiles[0]))
        grid = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
        p = out / "sheets" / f"sheet_{k // per_sheet:02d}.png"
        cv2.imwrite(str(p), grid)
        paths.append(p)
    return paths


def write_labels(out: Path, rows: list[dict]) -> Path:
    """Añade filas nuevas a labels.csv sin borrar las etiquetas ya puestas."""
    import pandas as pd

    f = out / "labels.csv"
    new = pd.DataFrame(rows, columns=COLS)
    new.insert(0, "sheet_idx", range(len(new)))
    if f.is_file():
        old = pd.read_csv(f, dtype=str).fillna("")
        keep = old[~old["crop_id"].isin(new["crop_id"])]
        lab = old.set_index("crop_id")[["class_visual", "gauge_mm", "notes"]]
        new = new.set_index("crop_id")
        for c in ("class_visual", "gauge_mm", "notes"):
            new.loc[new.index.intersection(lab.index), c] = lab.loc[new.index.intersection(lab.index), c]
        new = pd.concat([keep.set_index("crop_id"), new]).reset_index()
    new.to_csv(f, index=False)
    return f


def main(argv=None):
    from ..pipeline_shadow import analyze_shadow
    from ..session import scan_folder

    ap = argparse.ArgumentParser(description="Recortes de TWI + hojas de contacto para anotar")
    ap.add_argument("--session", help="carpeta p<N>_<luz>.jpg de una rueda")
    ap.add_argument("--images", nargs="*", help="fotos con linterna sueltas (sin ambiente)")
    ap.add_argument("--tire", default="tire")
    ap.add_argument("--out", default="data/stade/twi_crops")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    out = Path(a.out)
    rows = []
    jobs = scan_folder(a.session) if a.session else [{"position": i + 1, "lit": p} for i, p in enumerate(a.images or [])]
    for e in jobs:
        try:
            res, dbg = analyze_shadow(e["lit"], ambient=e.get("ambient"), lit2=e.get("lit2"), light=e.get("light", "auto"),
                                      light2=e.get("light2"), save=False, use_model=False)
        except Exception as ex:
            log.warning("%s: %s", e["lit"], ex)
            continue
        rows += export_from_debug(dbg, res, out, a.tire, e["position"], str(e["lit"]))
    if not rows:
        print("ningún TWI detectado")
        return
    write_labels(out, rows)
    sheets = contact_sheets(out, rows)
    print(f"{len(rows)} TWI -> {out / 'labels.csv'}; hojas: {[str(s) for s in sheets]}")
    print("clases válidas para class_visual:", ", ".join(CLASSES))


if __name__ == "__main__":
    main()
