"""Entrada vs salida del taller: daños nuevos por (pieza, clase).

    python -m src.damage_360.compare data/damage/results/entrada/damages.json data/damage/results/sortida/damages.json
Escribe compare.json junto al segundo archivo y marca los daños nuevos con "new": true.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config as C


def compare(a: dict, b: dict) -> dict:
    before = {(d["part"], d["class"]) for d in a["damages"]}
    new = [d for d in b["damages"] if (d["part"], d["class"]) not in before]
    gone = [d for d in a["damages"] if (d["part"], d["class"]) not in {(x["part"], x["class"]) for x in b["damages"]}]
    return {"entrada": a["session"], "sortida": b["session"],
            "nous": [{"id": d["id"], "part": d["part"], "class": d["class"],
                      "text": f"{C.CLASS_CA.get(d['class'], d['class'])} {C.part_phrase_ca(d['part'])}"} for d in new],
            "no_vistos_a_la_sortida": [{"part": d["part"], "class": d["class"]} for d in gone]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("entrada")
    ap.add_argument("sortida")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    da = json.loads(Path(a.entrada).read_text(encoding="utf-8"))
    pb = Path(a.sortida)
    db = json.loads(pb.read_text(encoding="utf-8"))
    res = compare(da, db)
    new_ids = {n["id"] for n in res["nous"]}
    for d in db["damages"]:  # el visor pinta "new" con otro color
        d["new"] = d["id"] in new_ids
    pb.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
    (pb.parent / "compare.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Danys nous ({len(res['nous'])}):")
    for n in res["nous"]:
        print(f"  {n['id']} {n['text']}")


if __name__ == "__main__":
    main()
