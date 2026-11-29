from pathlib import Path

import numpy as np
import pytest

from analisis_stade.pipeline import analyze_safe

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "tread_v2_example.jpg"
KEYS = {"photo_id", "tire_position", "depth_mm", "status", "uncertainty_mm", "confidence", "method",
        "twi_detected", "scale_cv", "rf_state", "wear_pattern", "recommendations", "needs_review",
        "artifacts", "model_version"}


def check_schema(r):
    assert KEYS <= set(r)
    assert set(r["depth_mm"]) == {"zone_a", "center", "zone_b"}
    assert r["status"] in (None, "ilegal", "cambiar", "planificar", "correcto")
    assert 0.0 <= r["confidence"] <= 1.0
    assert isinstance(r["needs_review"], bool)
    assert isinstance(r["wear_pattern"], list) and isinstance(r["recommendations"], list)


def test_never_crashes_on_bad_input(tmp_path):
    r = analyze_safe(str(tmp_path / "no_existe.jpg"), photo_id="x")
    check_schema(r)
    assert r["needs_review"] and r["reason"]
    r = analyze_safe(np.zeros((50, 50, 3), np.uint8), photo_id="y", use_roboflow=False, save=False)
    check_schema(r)
    assert r["needs_review"]


@pytest.mark.skipif(not SAMPLE.is_file(), reason="sin foto de ejemplo")
def test_sample_end_to_end(tmp_path):
    r = analyze_safe(str(SAMPLE), photo_id="sample", out_dir=tmp_path, use_roboflow=False)
    check_schema(r)
    assert r["method"] == "twi_scale"
    assert r["twi_detected"] >= 3
    for k in ("overlay", "heatmap", "heatmap3d", "grid"):
        assert k in r["artifacts"]
    assert (tmp_path / "overlay.png").is_file()
