"""Integración «Estado de la rueda» en la API principal (api/estado.py) + fusión."""
import json

import cv2
import pytest

pytest.importorskip("read_flanc")

from analisis_stade.fusion import fuse
from analisis_stade.shadow import synth as S


def _sil(dmin, unc=0.25, conf=1.0):
    return {"depth_mm": {"min": dmin, "uncertainty": unc}, "confidence": conf, "grooves": [],
            "classification": {"legal_status": "CUMPLE"}, "warnings": []}


def _som(zmin, unc=0.2, twi="visible", bound=None, status="cambiar", method="shadow_twi"):
    return {"depth_mm": {"zone_a": zmin, "center": zmin + 0.3, "zone_b": zmin + 0.2}, "uncertainty_mm": unc,
            "twi_state": {"class": twi, "text": twi}, "depth_bound": {"zone_a": bound, "center": None, "zone_b": None},
            "status": status, "method": method, "wear_pattern": [], "confidence": 0.7}


def test_fusion_rules():
    fl = {"ancho_mm": 205, "ancho_fuente": "flanco", "ancho_nivel": "alta"}
    # coinciden -> media ponderada, dos fuentes
    f = fuse(_sil(2.1), _som(2.0), fl)["fusion"]
    assert f["fuente"] == ["silueta", "sombra"] and 2.0 <= f["min_mm"] <= 2.1
    # no coinciden -> la más baja + revisar
    f = fuse(_sil(4.0, 0.2), _som(2.0, 0.2), fl)["fusion"]
    assert f["min_mm"] == 2.0 and f["needs_review"] and any("más baja" in m for m in f["motivos"])
    # el TWI manda
    f = fuse(_sil(2.4), _som(1.5, twi="a_ras", bound="<=", status="ilegal"), fl)["fusion"]
    assert f["status"] == "ilegal" and f["legal"] == "NO_CUMPLE"
    # sombra sin verificar: no cuenta
    f = fuse(_sil(3.0), _som(1.0, status=None, method="shadow_unverified"), fl)["fusion"]
    assert f["fuente"] == ["silueta"] and f["status"] == "planificar"
    # profundímetro manda
    f = fuse(_sil(3.0), _som(2.0), fl, profundimetro_mm=4.5)["fusion"]
    assert f["fuente"] == ["profundimetro"] and f["status"] == "correcto"
    # nada
    f = fuse(None, None, None)["fusion"]
    assert f["status"] is None and f["needs_review"]
    # margen pequeño sobre 1,6 -> DUDOSO
    assert fuse(_sil(1.8, 0.2), None, fl)["fusion"]["legal"] == "DUDOSO"


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from api import estado as E
    from api.main import app

    monkeypatch.setattr(E, "INFO_DIR", tmp_path / "info")
    monkeypatch.setattr(E, "PROCESADAS_DIR", tmp_path / "processed")
    monkeypatch.setattr(E, "ETIQUETAS_DIR", tmp_path / "labels")
    return TestClient(app), tmp_path


def test_estado_end_to_end(client):
    c, tmp = client
    s = S.scenario("cambiar", seed=3)
    d = tmp / "info" / "EXP-9999" / "FL"
    d.mkdir(parents=True)
    cv2.imwrite(str(d / "estado.jpg"), s["images"]["ambient"])        # la foto que sube la app
    (tmp / "processed" / "EXP-9999" / "FL").mkdir(parents=True)
    (tmp / "processed" / "EXP-9999" / "FL" / "lectura.json").write_text(json.dumps(
        {"campos": {"medida": {"valor": "205/55R16", "nivel": "alta", "extra": {"ancho_mm": 205}},
                    "dot": {"valor": "DOT XX 2125", "extra": {"antiguedad_anios": 1.5}}}}), encoding="utf-8")

    r = c.get("/estado/EXP-9999")
    assert r.status_code == 200 and "FL" in r.json()["ruedas"]
    f = c.get("/estado/EXP-9999/FL").json()
    assert f["flanco"]["ancho_mm"] == 205 and f["silueta"] is not None   # la silueta se lanza sola

    jpg = lambda im: cv2.imencode(".jpg", im)[1].tobytes()
    r = c.post("/estado/EXP-9999/FL/sombra", files={"linterna": ("l.jpg", jpg(s["images"]["left"]), "image/jpeg"),
                                                     "linterna2": ("r.jpg", jpg(s["images"]["right"]), "image/jpeg")},
               data={"lado": "left"})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["sombra"]["verified"], f["sombra"]
    assert f["sombra"]["min_mm"] == pytest.approx(2.0, abs=0.45)
    assert "sombra" in f["fusion"]["fuente"]
    assert f["fusion"]["status"] in ("cambiar", "ilegal")
    assert c.get("/estado/EXP-9999/FL/img/sombra").status_code == 200

    r = c.post("/estado/EXP-9999/FL/profundimetro", json={"mm": 2.05, "zona": "zone_a"})
    assert r.json()["fusion"]["fuente"] == ["profundimetro"]
    assert (tmp / "labels" / "profundimetro.csv").is_file()
    assert c.post("/estado/EXP-9999/FL/confirmar").json()["confirmado"] is True

    assert c.post("/estado/EXP-9999/FL/sombra", files={"linterna": ("x.jpg", b"no", "image/jpeg")}).status_code == 415
    assert c.get("/estado/EXP-9999/BL").status_code == 400
    assert c.get("/estado/?captura=EXP-9999").status_code == 200
