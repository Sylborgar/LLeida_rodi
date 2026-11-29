"""Endpoints de daños en vídeo 360° (se montan en api/main.py con install(app)).

  POST /damage/analyze          (multipart: video | demo=<nombre> [, session=EXP-0003] [, wait=true])
                                -> {session_id, status}  asíncrono: el análisis tarda 1-3 min en CPU.
                                   Con demo= no se sube nada y, si ese vídeo ya se analizó, sale al instante.
  GET  /damage/demo-videos                         -> [{name, file, size_mb, duration_s, analyzed}]
  GET  /damage/{session_id}/status                 -> {status: processing|done|error, progress, ...}
  GET  /damage/sessions                            -> [{session_id, video, created_at, n_damages}]
  GET  /damage/{session_id}                        -> damages.json
  GET  /damage/results/<sessio>/crops/dmg_001.jpg  -> fotos (vista general, ampliación, vistas del coche)
  GET  /damage/viewer/                             -> visor 3D (three.js, sin CDN)
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, FastAPI, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles

from damage_360 import config as C

log = logging.getLogger("rodi.damage")
router = APIRouter(prefix="/damage", tags=["damage"])
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp"}
_lock = threading.Lock()  # un análisis a la vez: CPU


def _doc(session_id: str) -> dict:
    if not _ID.match(session_id):
        raise HTTPException(400, "session_id inválido")
    p = C.RESULTS_DIR / session_id / "damages.json"
    if not p.is_file():
        raise HTTPException(404, "sesión desconocida")
    return json.loads(p.read_text(encoding="utf-8"))


def _status_path(session: str) -> Path:
    return C.RESULTS_DIR / session / "status.json"


def _write_status(session: str, **kw) -> None:
    p = _status_path(session)
    p.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({**old, **kw, "updated_at": datetime.now().isoformat(timespec="seconds")},
                              ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)  # atómico: los otros workers nunca leen un JSON a medias


def _run(session: str, video_path: Path, cache_to: Path | None = None, use_judge: bool | None = None,
         demo_marks: bool = False) -> None:
    from damage_360 import pipeline  # import perezoso: ultralytics/torch solo si se usa

    def progress(i: int, n: int) -> None:
        if i % 5 == 0 or i == n:
            _write_status(session, progress=round(i / max(n, 1), 3), frames=n)

    with _lock:
        try:
            doc = pipeline.run(video_path, C.RESULTS_DIR / session, session=session, progress=progress,
                               use_judge=use_judge, demo_marks=demo_marks)
            _write_status(session, status="done", progress=1.0, n_damages=len(doc["damages"]))
            if cache_to is not None:  # vídeo de demo: la próxima vez sale al instante
                if cache_to.exists():
                    shutil.rmtree(cache_to)
                shutil.copytree(C.RESULTS_DIR / session, cache_to, ignore=shutil.ignore_patterns("status.json"))
        except Exception as e:  # vídeo ilegible, faltan pesos...
            log.exception("análisis de %s fallido", session)
            _write_status(session, status="error", error=str(e))


def _demo_videos() -> dict[str, Path]:
    """Vídeos de demo (C.DEMO_VIDEO_DIRS): nombre sin extensión -> ruta."""
    out = {}
    for d in C.DEMO_VIDEO_DIRS:
        for p in sorted(Path(d).glob("*")):
            if p.suffix.lower() in _VIDEO_EXT:
                out.setdefault(p.stem, p)
    return out


def _marks_for(name: str) -> bool:
    return any(w in name.lower() for w in C.DEMO_MARKS_VIDEOS)


def _cache_dir(name: str, use_judge: bool, marks: bool) -> Path:
    """La caché depende de cómo se analizó: con o sin juez, con o sin marcas negras."""
    return C.DEMO_CACHE_DIR / f"{name}__judge{int(use_judge)}_marks{int(marks)}"


def _from_cache(session: str, src: Path) -> bool:
    """Copia el análisis guardado de un vídeo de demo a la sesión. False si no hay."""
    if not (src / "damages.json").is_file():
        return False
    out = C.RESULTS_DIR / session
    shutil.copytree(src, out)
    doc = json.loads((out / "damages.json").read_text(encoding="utf-8"))
    doc["session"] = session
    (out / "damages.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_status(session, status="done", progress=1.0, n_damages=len(doc["damages"]), video=doc.get("video"),
                  cached=True)
    return True


def _judge_default() -> bool:
    from damage_360 import judge
    return judge.enabled()


@router.get("/demo-videos")
def demo_videos() -> list[dict]:
    """Para el desplegable de la demo: vídeos 360° ya presentes en el servidor."""
    import cv2

    out = []
    for name, p in _demo_videos().items():
        cap = cv2.VideoCapture(str(p))
        fps, n = cap.get(cv2.CAP_PROP_FPS) or 0, cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        cap.release()
        marks = _marks_for(name)
        out.append({"name": name, "file": p.name, "size_mb": round(p.stat().st_size / 1e6, 1),
                    "duration_s": round(n / fps, 1) if fps else None, "demo_marks": marks,
                    "analyzed": (_cache_dir(name, _judge_default(), marks) / "damages.json").is_file()})
    return out


@router.post("/analyze")
def analyze(video: UploadFile | None = None, demo: str | None = Form(None), session: str | None = Form(None),
            wait: bool = Form(False), reuse: bool = Form(True), judge: bool | None = Form(None),
            demo_marks: bool | None = Form(None)) -> dict:
    """Analiza un vídeo subido (video) o uno de demo del servidor (demo=<nombre>), en segundo plano.

    session: id a reutilizar (p.ej. el código del expediente); si ya existía, se rehace.
    reuse (solo demo): si ese vídeo de demo ya se analizó, copia el resultado al instante.
    judge: revisar con Gemini (por defecto, si hay GEMINI_API_KEY).
    demo_marks: las marcas negras (rotulador/cinta) cuentan como rayadas; por defecto, solo en los
    vídeos de demo cuyo nombre lo indique (C.DEMO_MARKS_VIDEOS).
    wait=true: espera a que acabe (para scripts; detrás de Apache el proxy corta a los 120 s).
    """
    from damage_360 import pipeline

    if (video is None) == (demo is None):
        raise HTTPException(400, "Manda un vídeo (video) o el nombre de uno de demo (demo), no los dos")
    if demo is not None:
        demos = _demo_videos()
        if demo not in demos:
            raise HTTPException(404, f"vídeo de demo desconocido; hay: {sorted(demos)}")
        src_name = demos[demo].name
    else:
        src_name = video.filename or "video.mp4"
        ext = Path(src_name).suffix.lower() or ".mp4"
        if ext not in _VIDEO_EXT and not (video.content_type or "").startswith("video/"):
            raise HTTPException(415, "No es un vídeo")
    if session is not None and not _ID.match(session):
        raise HTTPException(400, "session inválida (letras, números, - y _)")
    session = session or pipeline.session_id(src_name)
    st = _status_path(session)
    if st.is_file():
        prev = json.loads(st.read_text(encoding="utf-8"))
        fresh = datetime.now() - datetime.fromisoformat(prev.get("updated_at", "2000-01-01")) < timedelta(minutes=5)
        if prev.get("status") == "processing" and fresh:  # sin noticias en 5 min = se cayó
            raise HTTPException(409, "Ya se está analizando un vídeo de esta sesión")
    out = C.RESULTS_DIR / session
    if out.is_dir():
        shutil.rmtree(out)  # análisis nuevo: fuera crops/fichas antiguas
    use_judge = _judge_default() if judge is None else (judge and _judge_default())
    marks = bool(demo_marks) if demo_marks is not None else (demo is not None and _marks_for(demo))
    cache_to = None
    if demo is not None:
        cache_to = _cache_dir(demo, use_judge, marks)
        if reuse and _from_cache(session, cache_to):
            return {"session_id": session, "status": "done", "cached": True}
        dest = _demo_videos()[demo]
    else:
        C.RAW_VIDEO_DIR.mkdir(parents=True, exist_ok=True)
        dest = C.RAW_VIDEO_DIR / f"{session}{ext if ext in _VIDEO_EXT else '.mp4'}"
        with dest.open("wb") as f:
            shutil.copyfileobj(video.file, f)
    _write_status(session, status="processing", progress=0.0, video=src_name,
                  started_at=datetime.now().isoformat(timespec="seconds"))
    if wait:
        _run(session, dest, cache_to, use_judge, marks)
        return {"session_id": session, **json.loads(st.read_text(encoding="utf-8"))}
    threading.Thread(target=_run, args=(session, dest, cache_to, use_judge, marks), daemon=True).start()
    return {"session_id": session, "status": "processing"}


@router.get("/{session_id}/status")
def status(session_id: str) -> dict:
    if not _ID.match(session_id):
        raise HTTPException(400, "session_id inválido")
    p = _status_path(session_id)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    if (C.RESULTS_DIR / session_id / "damages.json").is_file():  # sesiones hechas con el CLI
        return {"status": "done", "progress": 1.0}
    return {"status": "none"}


@router.get("/sessions")
def sessions() -> list[dict]:
    out = []
    for p in C.RESULTS_DIR.glob("*/damages.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append({"session_id": p.parent.name, "video": d.get("video"), "created_at": d.get("created_at"),
                    "n_damages": len(d.get("damages", [])), "_m": p.stat().st_mtime})
    out.sort(key=lambda s: s.pop("_m"), reverse=True)
    return out


@router.get("/{session_id}")
def session(session_id: str) -> dict:
    return _doc(session_id)


def install(app: FastAPI) -> None:
    """Estáticos primero (si no, /damage/{session_id} se comería /damage/viewer)."""
    C.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    C.export_front_config()
    app.mount("/damage/results", StaticFiles(directory=str(C.RESULTS_DIR)), name="damage_results")
    app.mount("/damage/viewer", StaticFiles(directory=str(C.WEB_DIR / "viewer3d"), html=True), name="damage_viewer")
    app.include_router(router)
