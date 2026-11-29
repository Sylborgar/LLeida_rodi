import numpy as np
import pytest

from analisis_stade.depth.scale import bottom_value, combine_scales, depth_from_profile, fit_two_point, rib_value, to_mm
from analisis_stade.geometry.grooves import Groove
from analisis_stade.geometry.twi import find_twi


def synthetic(rib_mm=4.0, s=0.02, t=5.0, H=400, W=200, noise=0.0, seed=0):
    """Banda sintética: nervios a rib_mm, surcos a 0 mm y un TWI de 1,6 mm en y=200."""
    mm = np.full((H, W), rib_mm)
    gray = np.full((H, W), 120.0)
    for gx in (60, 140):
        mm[:, gx - 5:gx + 6] = 0.0
        gray[:, gx - 5:gx + 6] = 40.0
        mm[190:211, gx - 5:gx + 6] = 1.6
        gray[190:211, gx - 5:gx + 6] = 90.0
    d = s * mm + t + np.random.default_rng(seed).normal(0, noise, mm.shape)
    gr = [Groove(i, float(x), 11.0, 5.0, rib_left=float(x - 20), rib_right=float(x + 20))
          for i, x in enumerate((60, 140))]
    for g in gr:
        g.xs_by_row = np.full(H, g.x)
    return d.astype(np.float32), gray.astype(np.float32), gr


def test_two_point_fit():
    a, b = fit_two_point(10.0, 10.5)
    assert to_mm(10.0, a, b) == pytest.approx(0.0)
    assert to_mm(10.5, a, b) == pytest.approx(1.6)
    assert depth_from_profile(11.25, 10.0, 10.5) == pytest.approx(4.0)


@pytest.mark.parametrize("s", [0.02, -0.03])  # s<0: profundidad directa (no inversa)
@pytest.mark.parametrize("rib_mm", [2.0, 4.0, 7.5])
def test_recover_mm_from_twi(s, rib_mm):
    d, gray, grooves = synthetic(rib_mm, s=s)
    # el detector busca un máximo local: con profundidad directa se le pasa -d
    dd = d if s > 0 else -d
    for g in grooves:
        tw = find_twi(dd, gray, g, (0, 400), search_px=60, min_sigma=2.5, len_px=(6, 60))
        assert tw["found"] and 190 <= tw["y_rect"] <= 210  # dentro del TWI
        a, b = fit_two_point(tw["d_bottom"], tw["d_twi"])
        # la escala es invariante al signo: con d original también sale lo mismo
        rib = rib_value(d, g, (140, 260))
        bot = bottom_value(d, g, (140, 260), exclude=(185, 215))
        a2, _ = fit_two_point(np.median(d[150:180, int(g.x)]), np.median(d[195:206, int(g.x)]))
        assert a * (np.sign(s) * (rib - bot)) == pytest.approx(rib_mm, abs=0.05)
        assert a2 * (rib - bot) == pytest.approx(rib_mm, abs=0.05)


def test_recover_mm_with_noise():
    d, gray, grooves = synthetic(5.0, noise=0.001)
    g = grooves[0]
    tw = find_twi(d, gray, g, (0, 400), search_px=80, min_sigma=2.5, len_px=(6, 60))
    assert tw["found"]
    a, _ = fit_two_point(tw["d_bottom"], tw["d_twi"])
    mm = a * (rib_value(d, g, (120, 280)) - bottom_value(d, g, (120, 280), exclude=(185, 215)))
    assert mm == pytest.approx(5.0, abs=0.3)


def test_combine_scales():
    m, cv = combine_scales([10, 10, 10])
    assert m == 10 and cv == 0
    assert combine_scales([])[0] is None
