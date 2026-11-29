"""Evalúa el detector y el juez Gemini contra las fichas de referencia (data/video_360/*.txt).

    python scripts/eval_damage.py                 # usa lo ya calculado en data/damage/eval/<video>/
    python scripts/eval_damage.py --run           # (re)ejecuta el pipeline con juez donde falte
    python scripts/eval_damage.py --rejudge       # repite SOLO el juez sobre los candidatos guardados

Un daño detectado cuenta como acierto si coincide en el tiempo (±TOL s) con una fila de la ficha
y la zona es compatible (delante / detrás / izquierda / derecha / techo). Las fichas no se pasan
nunca a Gemini: solo sirven para medir.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

VIDEOS = {p.stem: p for p in [*sorted((ROOT / "data/video_360").glob("*.mp4")), ROOT / "data/inspection_example/sergi.mp4"]}
OUT = ROOT / "data/damage/eval"
TOL = 1.5
STRONG = {"alta", "media-alta", "media"}  # filas que se cuentan para el recall


# --------------------------------------------------------------------------- fichas
def _secs(t: str) -> float:
    m, s = t.split(":")
    return int(m) * 60 + float(s)


def _ranges(txt: str, dur: float) -> list[tuple[float, float]]:
    if "todo" in txt.lower():
        return [(0, dur)]
    out = []
    for a, b in re.findall(r"(\d+:\d{2})(?:\s*-\s*(\d+:\d{2}))?", txt):
        out.append((_secs(a), _secs(b) if b else _secs(a)))
    return out


def gt_regions(zona: str) -> set[str]:
    z = zona.lower()
    r: set[str] = set()
    if "izquierd" in z:
        r.add("left")
    if "derech" in z or "dcha" in z:
        r.add("right")
    lateral = any(k in z for k in ("puerta", "estribo", "bajo de puerta", "retrovisor"))
    if "techo" in z:
        r.add("roof")
    if not lateral:
        if any(k in z for k in ("delanter", "frontal", "capó", "faro")):
            r.add("front")
        if any(k in z for k in ("traser", "portón", "maletero", "piloto")):
            r.add("back")
    if "retrovisor" in z and not r & {"left", "right"}:
        r |= {"left", "right"}
    return r


def load_gt(name: str, dur: float) -> list[dict]:
    p = VIDEOS[name].with_suffix(".txt")
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(\d+)\s*\|(.*)$", line)
        if not m:
            continue
        cols = [c.strip() for c in m.group(2).split("|")]
        if len(cols) < 4:
            continue
        zona, desc, seg, cuando = cols[0], cols[1], cols[2].lower(), cols[3]
        rows.append({"n": int(m.group(1)), "zona": zona, "desc": desc, "seguridad": seg,
                     "ranges": _ranges(cuando, dur), "regions": gt_regions(zona)})
    return rows


# --------------------------------------------------------------------------- predicciones
def pred_regions(part: str) -> set[str]:
    r = set()
    if "left" in part:
        r.add("left")
    if "right" in part:
        r.add("right")
    if part == "roof":
        r.add("roof")
    if any(k in part for k in ("front_bumper", "grille", "hood", "windshield", "headlight", "fender")) \
            and "back_windshield" not in part:
        r.add("front")
    if any(k in part for k in ("back_bumper", "trunk", "back_windshield", "tail_light", "quarter_panel")):
        r.add("back")
    if part == "license_plate":
        r |= {"front", "back"}
    if "wheel" in part:
        r.add("front" if part.startswith("front") else "back")
    return r or {"front", "back", "left", "right", "roof"}


def matches(pred: dict, row: dict) -> bool:
    t0, t1 = pred["time_s"]
    in_time = any(t0 <= b + TOL and t1 >= a - TOL for a, b in row["ranges"])
    return in_time and bool(pred_regions(pred["part"]) & row["regions"])


def score(preds: list[dict], gt: list[dict]) -> dict:
    tp = [p for p in preds if any(matches(p, r) for r in gt)]
    strong = [r for r in gt if r["seguridad"] in STRONG]
    found = [r for r in strong if any(matches(p, r) for p in preds)]
    return {"pred": len(preds), "tp": len(tp), "fp": len(preds) - len(tp),
            "precision": round(len(tp) / len(preds), 2) if preds else None,
            "gt": len(strong), "found": len(found), "recall": round(len(found) / len(strong), 2) if strong else None,
            "found_rows": [r["n"] for r in found]}


# --------------------------------------------------------------------------- ejecución
def run(name: str) -> None:
    from src.damage_360 import pipeline
    pipeline.run(VIDEOS[name], OUT / name, session=f"eval_{name}", use_judge=True)


def rejudge(name: str) -> None:
    from src.damage_360 import aggregate, config as C, export, gemini_scan, judge, models, pipeline
    cands, images, kf, kr = pipeline.load_judge_input(OUT / name)
    ok, rej, avisos = judge.judge(cands, images)
    if C.GEMINI_SCAN_ENABLED and kf:
        found, imgs, av2 = gemini_scan.scan(kf, kr)
        images.update(imgs)
        ok += found
        avisos += av2
    ok = aggregate.renumber(ok, C.MAX_DAMAGES)
    doc = json.loads((OUT / name / "damages.json").read_text(encoding="utf-8"))
    doc2 = export.write_session(OUT / name, doc["session"], doc["video"], ok, images, {}, doc["models"],
                                avisos, doc["meta"], rejected=rej)
    print(f"  {name}: {len(ok)} aceptados, {len(rej)} rechazados")
    return doc2


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--rejudge", action="store_true")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    names = a.only or list(VIDEOS)
    tot = {"cand": [0, 0, 0, 0], "judge": [0, 0, 0, 0]}
    for name in names:
        d = OUT / name / "damages.json"
        if a.run or not d.is_file():
            print(f"pipeline {name}…", flush=True)
            run(name)
        elif a.rejudge:
            rejudge(name)
        doc = json.loads(d.read_text(encoding="utf-8"))
        gt = load_gt(name, doc["meta"]["duration_s"])
        acc = doc["damages"]
        cand = acc + doc.get("rejected", [])
        sc, sj = score(cand, gt), score(acc, gt)
        print(f"\n== {name}: ficha {len(gt)} filas ({sc['gt']} con seguridad ≥ media)")
        print(f"   detector solo : {sc['pred']:2d} candidatos, {sc['tp']} aciertos, {sc['fp']} falsos · "
              f"recall {sc['found']}/{sc['gt']} {sc['found_rows']}")
        print(f"   + juez Gemini : {sj['pred']:2d} aceptados,  {sj['tp']} aciertos, {sj['fp']} falsos · "
              f"recall {sj['found']}/{sj['gt']} {sj['found_rows']}")
        for p in acc:
            ok = "✔" if any(matches(p, r) for r in gt) else "✘"
            src = "G" if (p.get("judge") or {}).get("verdict") == "gemini_detected" else "Y"
            print(f"     {ok} [{src}] {p['label_es']:8s} {p['part_es']:30s} {p['time_s']} {(p.get('judge') or {}).get('reason', '')[:90]}")
        for p in doc.get("rejected", []):
            ok = "(era real)" if any(matches(p, r) for r in gt) else ""
            print(f"     · rechazado {p['label_es']:8s} {p['part_es']:24s} {p['time_s']} {ok} {(p.get('judge') or {}).get('reason', 'sin veredicto (Gemini no respondió)')[:80]}")
        for k, s_ in (("cand", sc), ("judge", sj)):
            for i, f in enumerate(("pred", "tp", "gt", "found")):
                tot[k][i] += s_[f]
    for k, lab in (("cand", "detector solo"), ("judge", "+ juez Gemini")):
        p, tp, g, f = tot[k]
        print(f"\nTOTAL {lab}: precisión {tp}/{p} = {tp / max(p, 1):.0%} · recall {f}/{g} = {f / max(g, 1):.0%}")


if __name__ == "__main__":
    main()
