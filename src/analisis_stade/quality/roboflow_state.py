"""Estado global del neumático con Roboflow `tire-tread/5` (BAD / BALD / NORMAL_Tyres).

- Primera valoración rápida para la UI y control de coherencia con los mm.
- Caché por sha256 de la imagen (JSON en CACHE_DIR/roboflow/).
- Sin red o sin API key -> devuelve None (el pipeline sigue con rf_state: null).
"""
from __future__ import annotations

import hashlib
import json
import logging

import cv2
import numpy as np

from ..config import CACHE_DIR, ROBOFLOW_API_KEY, ROBOFLOW_API_URL, ROBOFLOW_MODEL_ID

log = logging.getLogger(__name__)
CLASSES = ("BAD_Tyres", "BALD_Tyres", "NORMAL_Tyres")
ROUGH_MM = {"NORMAL_Tyres": 5.5, "BAD_Tyres": 3.0, "BALD_Tyres": 1.5}
_client = None


def _get_client():
    global _client
    if _client is None and ROBOFLOW_API_KEY:
        from inference_sdk import InferenceHTTPClient

        _client = InferenceHTTPClient(api_url=ROBOFLOW_API_URL, api_key=ROBOFLOW_API_KEY)
        try:  # clave en cabecera (no en la URL): evita que quede en logs de proxies
            from inference_sdk import InferenceConfiguration

            _client.configure(InferenceConfiguration(api_key_transport="header"))
        except Exception:
            pass
    return _client


def _sha(img: np.ndarray) -> str:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return hashlib.sha256(buf.tobytes()).hexdigest()


def _parse(resp) -> dict | None:
    """Acepta respuesta de detección (predictions: lista con caja) o de clasificación."""
    if isinstance(resp, list):
        resp = resp[0] if resp else {}
    preds = resp.get("predictions")
    if isinstance(preds, list) and preds:
        best = max(preds, key=lambda p: p.get("confidence", 0))
        box = None
        if "x" in best and "width" in best:
            box = [best["x"] - best["width"] / 2, best["y"] - best["height"] / 2,
                   best["x"] + best["width"] / 2, best["y"] + best["height"] / 2]
        return {"class": best.get("class") or best.get("class_name"), "confidence": round(float(best.get("confidence", 0)), 3),
                "box_px": box, "n": len(preds)}
    if isinstance(preds, dict) and preds:  # clasificación multiclase
        k, v = max(preds.items(), key=lambda kv: kv[1].get("confidence", 0))
        return {"class": k, "confidence": round(float(v.get("confidence", 0)), 3), "box_px": None, "n": 1}
    if "top" in resp:
        return {"class": resp["top"], "confidence": round(float(resp.get("confidence", 0)), 3), "box_px": None, "n": 1}
    return None


def infer(img: np.ndarray, use_cache: bool = True) -> dict | None:
    cdir = CACHE_DIR / "roboflow"
    key = _sha(img)
    f = cdir / f"{key}.json"
    if use_cache and f.is_file():
        return json.loads(f.read_text())
    cli = _get_client()
    if cli is None:
        return None
    try:
        resp = cli.infer(img, model_id=ROBOFLOW_MODEL_ID)
    except Exception as e:  # sin red, cuota, etc.
        log.warning("Roboflow no disponible: %s", e)
        return None
    out = _parse(resp)
    try:
        cdir.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out))
    except OSError:
        pass
    return out


def state(img: np.ndarray, zone_crops: dict[str, np.ndarray] | None = None, min_zone_conf: float = 0.4) -> dict | None:
    """{"global": {...}, "by_zone": {...} | None, "by_zone_note": str}. None si no hay servicio."""
    g = infer(img)
    if g is None or g.get("class") is None:
        return None
    out = {"global": {"class": g["class"], "confidence": g["confidence"]}, "box_px": g.get("box_px"),
           "by_zone": None, "by_zone_note": None}
    if zone_crops:
        res = {z: infer(c) for z, c in zone_crops.items() if c is not None and c.size}
        ok = all(r is not None and r.get("class") in CLASSES and r.get("confidence", 0) >= min_zone_conf
                 for r in res.values()) and len(res) == 3
        if ok:
            out["by_zone"] = {z: r["class"] for z, r in res.items()}
            out["by_zone_conf"] = {z: r["confidence"] for z, r in res.items()}
        else:
            out["by_zone_note"] = "recortes por zona poco fiables (sin detección o confianza baja): solo global"
            out["by_zone_raw"] = res
    return out


def rough_mm(rf: dict | None) -> float | None:
    if not rf:
        return None
    return ROUGH_MM.get(rf["global"]["class"])
