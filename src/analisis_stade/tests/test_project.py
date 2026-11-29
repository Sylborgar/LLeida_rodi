import cv2
import numpy as np
import pytest

from analisis_stade.geometry.rectify import TreadRectifier

QUAD = [[420, 450], [860, 440], [930, 1580], [290, 1590]]


@pytest.mark.parametrize("n", [1, 8])
def test_points_roundtrip(n):
    r = TreadRectifier.from_quad(QUAD, n_strips=n)
    pts = np.array([[300, 600], [10, 10], [590, 1190], [300, 1199.5]], float)
    back = r.img_to_rect(r.rect_to_img(pts))
    assert np.allclose(back, pts, atol=1e-6)


def test_h_hinv_identity():
    r = TreadRectifier.from_quad(QUAD, n_strips=1)
    assert np.allclose(r.H_global @ r.Hinv_global, np.eye(3), atol=1e-9)
    for H, Hi in zip(r.Hs, r.Hinvs):
        assert np.allclose(H @ Hi, np.eye(3), atol=1e-9)


def test_image_roundtrip():
    rng = np.random.default_rng(0)
    img = cv2.GaussianBlur((rng.random((1600, 1200)) * 255).astype(np.float32), (0, 0), 8)
    yy = np.arange(1600)[:, None]
    xx = np.arange(1200)[None, :]
    mask = (yy >= 500) & (yy < 1550) & (xx > 350 + 0.05 * (yy - 500)) & (xx < 900)
    r = TreadRectifier.from_mask(mask, n_strips=10, top_margin=0.0)
    rect = r.rectify(img)
    back, valid = r.unrectify(rect, img.shape)
    inner = cv2.erode(valid.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    assert inner.sum() > 100000
    assert np.median(np.abs(back[inner] - img[inner])) < 1.0


def test_json_roundtrip():
    r = TreadRectifier.from_quad(QUAD, n_strips=4)
    r2 = TreadRectifier.from_json(r.to_json())
    assert np.allclose(r.outer_quad, r2.outer_quad)
    p = [[300.0, 700.0]]
    assert np.allclose(r.rect_to_img(p), r2.rect_to_img(p))
