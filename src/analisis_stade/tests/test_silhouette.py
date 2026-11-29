"""Método clásico de la silueta superior: muescas sintéticas de profundidad conocida + foto de ejemplo."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from analisis_stade.silhouette import SilParams, analyze

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "tread_v2_example.jpg"


def _synthetic(tmp_path, depths_px, W=1200, H=1600, tire_w=600):
    """Rueda gris oscura (acromática) sobre fondo beige, con muescas rectangulares en la corona."""
    img = np.full((H, W, 3), (170, 200, 215), np.uint8)          # BGR beige (croma alta)
    x0, y0 = (W - tire_w) // 2, 400
    # corona redondeada (elipse) sobre el cuerpo rectangular
    cv2.ellipse(img, (W // 2, y0 + 150), (tire_w // 2, 150), 0, 180, 360, (60, 60, 60), -1)
    cv2.rectangle(img, (x0, y0 + 150), (x0 + tire_w, H), (60, 60, 60), -1)
    xs = np.linspace(x0 + 150, x0 + tire_w - 150, len(depths_px)).astype(int)
    def surf(x):                                                 # superficie de la corona
        return y0 + 150 - 150 * np.sqrt(1 - ((x - W // 2) / (tire_w / 2)) ** 2)

    for x, d in zip(xs, depths_px):                              # fondo paralelo a la superficie
        cols = np.arange(x - 10, x + 11)
        poly = [(c, int(round(surf(c) - 5))) for c in cols] + [(c, int(round(surf(c) + d - 1))) for c in cols[::-1]]
        cv2.fillPoly(img, [np.array(poly, np.int32)], (170, 200, 215))
    img = cv2.GaussianBlur(img, (3, 3), 0)
    p = tmp_path / "synt.png"
    cv2.imwrite(str(p), img)
    return p, tire_w


def test_synthetic_depths(tmp_path):
    depths = [8, 4, 6]
    path, tire_w = _synthetic(tmp_path, depths)
    mm_px = 0.4
    r = analyze(path, SilParams(section_width_mm=mm_px * (tire_w + 1)))
    got = sorted(g["depth_mm"] for g in r["grooves"])
    assert len(got) == 3
    np.testing.assert_allclose(got, sorted(d * mm_px for d in depths), atol=0.25)
    assert r["classification"]["status"] == "cambiar"          # mín 1,6 mm → justo en el límite
    assert r["classification"]["needs_review"]


@pytest.mark.skipif(not SAMPLE.exists(), reason="sin foto de ejemplo")
def test_sample_photo():
    r = analyze(SAMPLE)
    d = [g["depth_mm"] for g in r["grooves"] if g["main_groove_zone"]]
    assert len(d) >= 3
    assert 1.4 < min(d) < 2.4                                   # profundímetro/pipeline: ≈ 1,9 mm
    assert r["classification"]["legal_status"] in ("CUMPLE", "DUDOSO")
