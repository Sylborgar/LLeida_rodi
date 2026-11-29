"""Método de sombras (B) + estado del TWI (E) + desgaste alrededor de la rueda, con sintéticos."""
import numpy as np
import pytest

from analisis_stade.pipeline_shadow import analyze_shadow, analyze_shadow_safe
from analisis_stade.session import analyze_tire, circumferential
from analisis_stade.shadow import synth as S
from analisis_stade.shadow.calibrate import fit_edge_offset
from analisis_stade.shadow.measure import GrooveShadow, ShadowParams, profile_shadow, twi_ratio
from analisis_stade.twi_state import rules as R


def _run(name, seed=1, lights=("ambient", "left", "right"), **kw):
    s = S.scenario(name, seed=seed, **kw) if not lights else S.make_shots(
        S.TreadSpec(seed=seed, **S.SCENARIOS[name]), kw.get("shot"), lights)
    r, d = analyze_shadow(s["images"]["left"] if "left" in s["images"] else s["images"]["right"],
                          ambient=s["images"].get("ambient"), lit2=s["images"].get("right") if "left" in s["images"] else None,
                          mask_json=s["mask_json"], save=False, use_model=False)
    return s, r, d


def test_area_is_linear_under_blur():
    """La longitud por área no depende del desenfoque (la anchura al 50 % sí)."""
    from scipy.ndimage import gaussian_filter1d

    for true_s in (2.0, 4.0, 12.0):
        p = np.ones(120)
        p[40:40 + int(true_s)] = 0.0
        frac = true_s - int(true_s)
        for blur in (0.0, 1.0, 2.0):
            q = gaussian_filter1d(p, blur) if blur else p
            a, b, _ = profile_shadow(q, 45, 40, 0.08, 0.0)
            assert abs((b - a) - (true_s - frac)) < 0.6, (true_s, blur, b - a)


def test_twi_ratio_recovers_depth_with_edge_offset():
    """s = D·g + c  ->  D = 1,6·(s_b − c)/(s_b − s_t) para cualquier escala g y canto c."""
    H = 1000
    ys = np.arange(0, H, 3) + 2.5
    for D, g, c in ((2.0, 4.0, 1.5), (5.0, 3.0, 2.0), (7.0, 5.5, 0.0)):
        s = np.full(ys.shape, D * g + c)
        tw = (ys > 600) & (ys < 650)
        s[tw] = (D - 1.6) * g + c
        gs = GrooveShadow("left", ys, s, ys * 0, ys * 0, np.ones_like(ys), width_px=10 * g + 20)
        out = twi_ratio(gs, (600, 650), H, ShadowParams(edge_step_mm=0.0), c_px=c)
        assert out["D"] == pytest.approx(D, abs=0.05)
        assert out["k"] == pytest.approx(1 / g, rel=0.03)


@pytest.mark.parametrize("name,tol", [("cambiar", 0.4), ("medio", 0.5)])
def test_synthetic_depth_and_status(name, tol):
    s, r, _ = _run(name)
    gt = s["gt"]["depth_mm_by_groove"]
    est = [g["depth_mm"] for g in r["details"]["grooves"]]
    assert len(est) == len(gt)
    assert all(e is not None and abs(e - g) < tol for e, g in zip(est, gt)), (est, gt)
    assert r["status"] == s["gt"]["status"]
    assert r["method"] == "shadow_twi"
    assert r["twi_detected"] == 4


def test_feathering_detected_with_two_lights():
    s, r, _ = _run("feathering")
    assert "feathering" in r["wear_pattern"]
    fe = [g["feather_mm"] for g in r["details"]["grooves"] if g["feather_mm"] is not None]
    assert np.median(fe) == pytest.approx(1.4, abs=0.5)


def test_light_side_auto_right():
    s = S.make_shots(S.TreadSpec(depth_mm=(4, 4, 4, 4), seed=2), None, ("ambient", "right"))
    r, _ = analyze_shadow(s["images"]["right"], ambient=s["images"]["ambient"], mask_json=s["mask_json"],
                          save=False, use_model=False)
    assert r["details"]["lights"] == ["right"]
    assert r["status"] == "correcto" or r["status"] == "planificar"


def test_dirt_does_not_fake_twi():
    s, r, _ = _run("suciedad")
    assert r["twi_detected"] == 4
    y = r["details"]["y_twi_rect"]
    for g in r["details"]["grooves"]:
        for v in g["by_light"].values():
            if v["twi"]["found"]:
                assert abs(v["twi"]["y"] - y) < 60


def test_never_crashes():
    r = analyze_shadow_safe(np.zeros((50, 50, 3), np.uint8), mask_json={"tread_quad_px": [[0, 0], [1, 0], [1, 1], [0, 1]]},
                            save=False)
    assert r["needs_review"] and r["reason"]
    r = analyze_shadow_safe("no_existe.jpg", save=False)
    assert r["method"] == "error"


def test_calibration_recovers_edge_offset():
    rng = np.random.default_rng(0)
    pts = []
    f_true = 0.07
    for _ in range(5):
        D, g, w = rng.uniform(2, 6), rng.uniform(3, 5), rng.uniform(40, 60)
        c = f_true * w
        pts.append({"s_bottom": D * g + c, "s_twi": (D - 1.6) * g + c, "w_px": w, "gauge_mm": D})
    fit = fit_edge_offset(pts, h0=0.0)
    assert fit["edge_offset_frac"] == pytest.approx(f_true, abs=1.5e-3)
    assert fit["mae_calibrated"] < 0.05


def test_rules_and_tire_state():
    assert R.class_of_mm(1.5) == "a_ras" and R.class_of_mm(1.6) == "casi"
    assert R.class_of_mm(2.2) == "casi" and R.class_of_mm(3.0) == "visible" and R.class_of_mm(4.5) == "hundido"
    st = [R.rule_state({"flush": True, "ratio": 0.0}), R.rule_state({"flush": False, "ratio": 0.7,
                                                                     "D_samples": np.full(100, 5.0), "D": 5.0})]
    t = R.tire_state(st)
    assert t["class"] == "a_ras" and t["status"] == "ilegal"


def test_circumferential_patterns():
    base = {"zone_a": 4.5, "center": 4.8, "zone_b": 4.5}
    mk = lambda off, p: {"position": p, "depth_mm": {z: v + off for z, v in base.items()}}
    flat = circumferential([mk(o, i + 1) for i, o in enumerate((0, 0, -1.8, 0, 0, 0))])
    assert flat["patterns"] == ["plano"]
    cup = circumferential([mk(o, i + 1) for i, o in enumerate((0.7, -0.7, 0.7, -0.7, 0.7, -0.7))])
    assert cup["patterns"] == ["cupping"]
    ok = circumferential([mk(o, i + 1) for i, o in enumerate((0, 0.1, -0.1, 0, 0.1, 0))])
    assert ok["patterns"] == []


def test_session_flat_spot_end_to_end():
    ses = S.tire_session(offsets=(0, 0, -1.8, 0, 0, 0), n_positions=4, seed=3)
    pos = [dict(position=s["position"], lit=s["images"]["left"], ambient=s["images"]["ambient"], light="left",
                mask_json=s["mask_json"]) for s in ses]
    r = analyze_tire(pos, tire_id="test", save=False)
    assert "plano" in r["wear_pattern"]
    assert r["n_positions"] == 4


def test_api_shadow_and_tire(tmp_path, monkeypatch):
    import cv2
    from fastapi.testclient import TestClient

    from analisis_stade import api, config as C

    monkeypatch.setattr(C, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(api, "UPLOADS", tmp_path / "uploads")
    import json

    client = TestClient(api.app)  # sin `with`: no carga Depth Anything (no hace falta con mask_json)
    for p, off in ((1, 0.0), (2, -1.8), (3, 0.0)):
        s = S.make_shots(S.TreadSpec(depth_mm=tuple(4.5 + off for _ in range(4)), seed=p), None, ("ambient", "left"))
        files = {k: (f"{k}.jpg", cv2.imencode(".jpg", s["images"][src])[1].tobytes(), "image/jpeg")
                 for k, src in (("lit", "left"), ("ambient", "ambient"))}
        r = client.post("/api/tread/shadow", files=files,
                        data={"light": "left", "tire_id": "t1", "position": str(p), "mask_json": json.dumps(s["mask_json"])})
        assert r.status_code == 200, r.text
        assert r.json()["method"] == "shadow_twi"
    t = client.get("/api/tire/t1")
    assert t.status_code == 200
    assert "plano" in t.json()["wear_pattern"]


def test_no_lateral_light_is_rejected():
    """Una foto sin linterna lateral (aquí la propia ambiente) no debe dar mm ni estado."""
    s = S.scenario("medio", seed=2)
    r, _ = analyze_shadow(s["images"]["ambient"], ambient=s["images"]["ambient"], mask_json=s["mask_json"],
                          save=False, use_model=False)
    assert r["status"] is None and r["needs_review"]


def test_single_lit_photo_publishes_no_status():
    s = S.scenario("medio", seed=2)
    r, _ = analyze_shadow(s["images"]["left"], mask_json=s["mask_json"], save=False, use_model=False)
    assert r["status"] is None and r["status_estimate"] is not None
    assert r["method"] == "shadow_unverified" and r["needs_review"]


def test_illegal_never_reported_as_legal_without_flag():
    """Un neumático ilegal sale ilegal o, como mínimo, en revisión con la alternativa «ilegal»."""
    for seed in (1, 4):
        s, r, _ = _run("ilegal", seed=seed)
        assert r["status"] == "ilegal" or (r["needs_review"] and r["status_alternative"] == "ilegal")
