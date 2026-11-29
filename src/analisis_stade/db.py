"""Acceso a MySQL (SQLAlchemy + PyMySQL). Tablas: photos (módulo de captura), tread_analysis,
gauge_measurements (sql/002_tread.sql).

Si MySQL no está disponible, las medidas del profundímetro se guardan en un CSV local
(DATA_DIR/gauge_local.csv) para no perder datos durante la sesión de etiquetado.
"""
from __future__ import annotations

import csv
import json
import logging
from pathlib import Path

from . import config as C

log = logging.getLogger(__name__)
_engine = None
GAUGE_COLS = ["photo_id", "tire_id", "groove_idx", "zone", "px_x", "px_y", "depth_gauge_mm", "measured_by"]
LOCAL_GAUGE = C.DATA_DIR / "gauge_local.csv"


def engine():
    global _engine
    if _engine is None:
        from sqlalchemy import create_engine

        _engine = create_engine(C.MYSQL_URL, pool_pre_ping=True, pool_recycle=3600)
    return _engine


def available() -> bool:
    try:
        from sqlalchemy import text

        with engine().connect() as c:
            c.execute(text("SELECT 1"))
        return True
    except Exception as e:
        log.warning("MySQL no disponible: %s", e)
        return False


def _first(row: dict, *keys):
    for k in keys:
        if k in row and row[k] is not None:
            return row[k]
    return None


def get_photo(photo_id: str) -> dict | None:
    """Fila de `photos` normalizada: {id, path, kind, mask_json(dict), tire_position, markers}."""
    from sqlalchemy import text

    with engine().connect() as c:
        r = c.execute(text("SELECT * FROM photos WHERE id = :id"), {"id": photo_id}).mappings().first()
    if r is None:
        return None
    r = dict(r)
    mask = _first(r, "mask_json", "mask")
    if isinstance(mask, (str, bytes)):
        mask = json.loads(mask)
    path = _first(r, "path", "file_path", "image_path", "storage_path")
    if path and not Path(path).is_absolute():
        path = str(C.DATA_DIR / path)
    return {"id": r.get("id", photo_id), "path": path, "kind": r.get("kind"), "mask_json": mask,
            "tire_position": _first(r, "tire_position", "position", "wheel_position"),
            "markers": _first(r, "rotation_markers", "markers")}


def list_tread_photos(limit: int = 50) -> list[dict]:
    from sqlalchemy import text

    with engine().connect() as c:
        rows = c.execute(text("SELECT * FROM photos WHERE kind = 'tread' ORDER BY created_at DESC LIMIT :n"),
                         {"n": limit}).mappings().all()
    return [{"id": r["id"], "tire_position": _first(dict(r), "tire_position", "position")} for r in rows]


def save_analysis(res: dict, homography: dict | None, artifact_paths: dict):
    from sqlalchemy import text

    d = res.get("depth_mm") or {}
    params = {
        "photo_id": res["photo_id"], "a": d.get("zone_a"), "c": d.get("center"), "b": d.get("zone_b"),
        "status": res.get("status"), "unc": res.get("uncertainty_mm"), "conf": res.get("confidence"),
        "method": res.get("method"), "twi": res.get("twi_detected"), "cv": res.get("scale_cv"),
        "rf": json.dumps(res.get("rf_state")), "wp": json.dumps(res.get("wear_pattern")),
        "rec": json.dumps(res.get("recommendations"), ensure_ascii=False),
        "nr": bool(res.get("needs_review")), "H": json.dumps(homography) if homography else None,
        "grid": artifact_paths.get("grid"), "ov": artifact_paths.get("overlay"),
        "hm": artifact_paths.get("heatmap"), "mv": res.get("model_version"),
    }
    sql = text("""
        REPLACE INTO tread_analysis (photo_id, depth_zone_a, depth_center, depth_zone_b, status, uncertainty_mm,
            confidence, method, twi_detected, scale_cv, rf_state, wear_pattern, recommendations, needs_review,
            homography, grid_path, overlay_path, heatmap_path, model_version)
        VALUES (:photo_id, :a, :c, :b, :status, :unc, :conf, :method, :twi, :cv, :rf, :wp, :rec, :nr, :H,
            :grid, :ov, :hm, :mv)""")
    with engine().begin() as c:
        c.execute(sql, params)


def get_analysis(photo_id: str) -> dict | None:
    from sqlalchemy import text

    with engine().connect() as c:
        r = c.execute(text("SELECT * FROM tread_analysis WHERE photo_id = :id"), {"id": photo_id}).mappings().first()
    return dict(r) if r else None


def insert_gauge(m: dict) -> str:
    """Devuelve 'mysql' o 'csv' según dónde se haya guardado."""
    row = {k: m.get(k) for k in GAUGE_COLS}
    try:
        from sqlalchemy import text

        with engine().begin() as c:
            c.execute(text("INSERT INTO gauge_measurements (photo_id, tire_id, groove_idx, zone, px_x, px_y, "
                           "depth_gauge_mm, measured_by) VALUES (:photo_id, :tire_id, :groove_idx, :zone, :px_x, "
                           ":px_y, :depth_gauge_mm, :measured_by)"), row)
        return "mysql"
    except Exception as e:
        log.warning("gauge -> CSV local (%s)", e)
        new = not LOCAL_GAUGE.is_file()
        LOCAL_GAUGE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOCAL_GAUGE, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, GAUGE_COLS)
            if new:
                w.writeheader()
            w.writerow(row)
        return "csv"


def export_gauge(path: Path | None = None) -> Path:
    """Exporta todas las medidas (MySQL + CSV local) a reports/gauge_export.csv."""
    path = path or (C.REPORTS_DIR / "gauge_export.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    try:
        from sqlalchemy import text

        with engine().connect() as c:
            rows += [dict(r) for r in c.execute(text("SELECT * FROM gauge_measurements")).mappings()]
    except Exception as e:
        log.warning("export sin MySQL: %s", e)
    if LOCAL_GAUGE.is_file():
        with open(LOCAL_GAUGE, encoding="utf-8") as f:
            rows += list(csv.DictReader(f))
    cols = GAUGE_COLS + ["created_at"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path
