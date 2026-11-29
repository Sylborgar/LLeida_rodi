"""Servicio FastAPI (uvicorn 127.0.0.1:8000, detrás de Apache en /api/).

    uvicorn src.analisis_stade.api:app --host 127.0.0.1 --port 8000

Los modelos se cargan una sola vez en el arranque (lifespan).
"""
from __future__ import annotations

import json
import logging
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
import numpy as np
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config as C
from . import db
from .config import Params
from .depth import depth_anything as DA

log = logging.getLogger("rodi.stade")
UPLOADS = C.DATA_DIR / "uploads"
_status: dict[str, str] = {}
_lock = threading.Lock()  # un análisis a la vez: CPU


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO)
    DA.load()
    log.info("Depth Anything cargado (%s)", C.DEPTH_MODEL_ID)
    yield


app = FastAPI(title="Rodi Vision · análisis de la banda", version=C.MODEL_VERSION, lifespan=lifespan)
if C.DATA_DIR.is_dir():  # en producción lo sirve Apache (Alias /data/); en local, FastAPI
    app.mount("/data", StaticFiles(directory=str(C.DATA_DIR)), name="data")
app.mount("/stade", StaticFiles(directory=str(C.PKG_DIR / "web"), html=True), name="web")


# ---------------------------------------------------------------------------
def _photo(photo_id: str) -> dict:
    meta = UPLOADS / f"{photo_id}.json"
    if meta.is_file():
        return json.loads(meta.read_text(encoding="utf-8"))
    try:
        p = db.get_photo(photo_id)
    except Exception as e:
        raise HTTPException(503, f"MySQL no disponible: {e}")
    if p is None:
        raise HTTPException(404, "photo_id desconocido")
    return p


def _run(photo_id: str, markers=None, depth_size: int | None = None):
    from .pipeline import analyze_safe

    _status[photo_id] = "running"
    with _lock:
        try:
            p = _photo(photo_id)
            params = Params()
            if depth_size:
                params.depth_input_size = depth_size
            res = analyze_safe(p["path"], mask_json=p.get("mask_json"), photo_id=photo_id,
                               tire_position=p.get("tire_position"), markers=markers or p.get("markers"),
                               params=params)
        except HTTPException as e:
            res = {"photo_id": photo_id, "needs_review": True, "reason": e.detail, "method": "error"}
        out = C.RESULTS_DIR / photo_id
        out.mkdir(parents=True, exist_ok=True)
        (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            hom = None
            gj = out / "grid.json"
            if gj.is_file():
                hom = json.loads(gj.read_text(encoding="utf-8")).get("homography")
            db.save_analysis(res, hom, res.get("artifacts", {}))
        except Exception as e:
            log.warning("no se guarda en MySQL: %s", e)
    _status[photo_id] = "done"


# ---------------------------------------------------------------------------
@app.get("/api/health")
def health():
    return {"ok": True, "model_version": C.MODEL_VERSION, "roboflow": bool(C.ROBOFLOW_API_KEY)}


@app.post("/api/tread/upload")
async def upload(file: UploadFile = File(...), tire_position: str | None = None, mask_json: str | None = None):
    """Subida directa (sin módulo de captura / sin MySQL): devuelve un photo_id."""
    data = await file.read()
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "imagen no válida")
    pid = str(uuid.uuid4())
    UPLOADS.mkdir(parents=True, exist_ok=True)
    ext = Path(file.filename or "").suffix.lower()
    path = UPLOADS / f"{pid}{ext if ext in ('.jpg', '.jpeg', '.png', '.webp') else '.jpg'}"
    path.write_bytes(data)  # bytes originales: recomprimir cambia el resultado
    meta = {"id": pid, "path": str(path), "kind": "tread", "tire_position": tire_position,
            "mask_json": json.loads(mask_json) if mask_json else None}
    (UPLOADS / f"{pid}.json").write_text(json.dumps(meta), encoding="utf-8")
    return {"photo_id": pid}


@app.post("/api/tread/{photo_id}/analyze")
def analyze_endpoint(photo_id: str, bg: BackgroundTasks, markers: str | None = None, depth_size: int | None = None):
    _photo(photo_id)  # 404 pronto si no existe
    _status[photo_id] = "queued"
    bg.add_task(_run, photo_id, markers, depth_size)
    return {"status": "queued", "photo_id": photo_id}


@app.get("/api/tread")
def list_results(limit: int = 50):
    items = sorted(C.RESULTS_DIR.glob("*/result.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    return [{"photo_id": p.parent.name, "status": json.loads(p.read_text(encoding="utf-8")).get("status")} for p in items]


@app.get("/api/tread/{photo_id}")
def get_result(photo_id: str):
    f = C.RESULTS_DIR / photo_id / "result.json"
    if f.is_file():
        return json.loads(f.read_text(encoding="utf-8"))
    st = _status.get(photo_id)
    if st:
        return {"photo_id": photo_id, "status": st}
    raise HTTPException(404, "sin análisis para esta foto")


@app.get("/api/tread/{photo_id}/image")
def get_image(photo_id: str):
    p = _photo(photo_id)
    if not p.get("path") or not Path(p["path"]).is_file():
        raise HTTPException(404, "imagen no encontrada en disco")
    return FileResponse(p["path"])


@app.get("/api/tread/{photo_id}/grid")
def get_grid(photo_id: str):
    f = C.RESULTS_DIR / photo_id / "grid.json"
    if not f.is_file():
        raise HTTPException(404, "sin grid")
    return json.loads(f.read_text(encoding="utf-8"))


class Gauge(BaseModel):
    photo_id: str
    tire_id: str
    groove_idx: int | None = None
    zone: str | None = Field(None, pattern="^(zone_a|center|zone_b)$")
    px_x: int | None = None
    px_y: int | None = None
    depth_gauge_mm: float = Field(..., ge=0, le=20)
    measured_by: str | None = None


@app.post("/api/gauge")
def post_gauge(g: Gauge):
    where = db.insert_gauge(g.model_dump())
    return {"ok": True, "stored_in": where}


@app.get("/api/gauge/export.csv")
def export_gauge():
    p = db.export_gauge()
    return FileResponse(p, media_type="text/csv", filename="gauge_export.csv")


# --- método de sombras (B + E) ---------------------------------------------------
from fastapi import Form  # noqa: E402


async def _save_upload(f: UploadFile | None, pid: str, role: str) -> str | None:
    if f is None:
        return None
    data = await f.read()
    if cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) is None:
        raise HTTPException(400, f"imagen no válida: {role}")
    ext = Path(f.filename or "").suffix.lower()
    path = UPLOADS / f"{pid}_{role}{ext if ext in ('.jpg', '.jpeg', '.png', '.webp') else '.jpg'}"
    path.write_bytes(data)
    return str(path)


@app.post("/api/tread/shadow")
async def shadow_analyze(lit: UploadFile = File(..., description="foto con la linterna a un lado"),
                         ambient: UploadFile | None = File(None, description="misma foto sin linterna"),
                         lit2: UploadFile | None = File(None, description="linterna al otro lado"),
                         light: str = Form("auto"), light2: str | None = Form(None),
                         tire_id: str | None = Form(None), position: int | None = Form(None),
                         tire_position: str | None = Form(None), markers: str | None = Form(None),
                         mask_json: str | None = Form(None)):
    """Análisis síncrono por sombras (1-3 s en CPU). Si se da tire_id + position, cuenta para la rueda."""
    from .pipeline_shadow import analyze_shadow_safe

    UPLOADS.mkdir(parents=True, exist_ok=True)
    pid = f"{tire_id}_p{position}" if tire_id and position is not None else str(uuid.uuid4())
    paths = {r: await _save_upload(f, pid, r) for r, f in (("lit", lit), ("ambient", ambient), ("lit2", lit2))}
    mj = json.loads(mask_json) if mask_json else None
    meta = {"id": pid, "path": paths["ambient"] or paths["lit"], "kind": "tread_shadow", "tire_id": tire_id,
            "position": position, "tire_position": tire_position, "mask_json": mj, "files": paths}
    (UPLOADS / f"{pid}.json").write_text(json.dumps(meta), encoding="utf-8")
    with _lock:
        res = analyze_shadow_safe(paths["lit"], ambient=paths["ambient"], lit2=paths["lit2"], light=light,
                                  light2=light2, mask_json=mj, photo_id=pid, tire_position=tire_position,
                                  markers=markers, position=position, out_dir=C.RESULTS_DIR / pid)
    res["tire_id"] = tire_id
    (C.RESULTS_DIR / pid).mkdir(parents=True, exist_ok=True)
    (C.RESULTS_DIR / pid / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        db.save_analysis(res, None, res.get("artifacts", {}))
    except Exception as e:
        log.warning("no se guarda en MySQL: %s", e)
    return res


@app.get("/api/tire/{tire_id}")
def tire_summary(tire_id: str, markers: str | None = None):
    """Agrega las posiciones ya analizadas de una rueda: desgaste alrededor (plano, cupping...)."""
    from .session import aggregate, save_circumferential_png

    per = []
    for f in C.RESULTS_DIR.glob(f"{tire_id}_p*/result.json"):
        r = json.loads(f.read_text(encoding="utf-8"))
        if r.get("depth_mm"):
            per.append(r)
    if not per:
        raise HTTPException(404, "sin posiciones analizadas para esta rueda")
    res = aggregate(per, markers, tire_id, per[0].get("tire_position"))
    out = C.RESULTS_DIR / tire_id
    out.mkdir(parents=True, exist_ok=True)
    p = save_circumferential_png(res, out / "circumferential.png")
    try:
        res["artifacts"]["circumferential_png"] = f"{C.DATA_URL_PREFIX}/{p.relative_to(C.DATA_DIR).as_posix()}"
    except ValueError:
        res["artifacts"]["circumferential_png"] = str(p)
    return res
