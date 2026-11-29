from analisis_stade.wear_map import diagnose, tire_type


def z(a, c, b):
    return {"zone_a": a, "center": c, "zone_b": b}


def test_even_wear():
    d = diagnose(z(5, 5.2, 5.1))
    assert d["wear_pattern"] == [] and d["status"] == "correcto"


def test_lateral_a():
    d = diagnose(z(3.0, 5.0, 5.0))
    assert "desgaste_lateral_a" in d["wear_pattern"]
    assert any("alineación" in r for r in d["recommendations"])
    assert d["status"] == "planificar"


def test_lateral_b():
    assert "desgaste_lateral_b" in diagnose(z(5, 5, 3.5))["wear_pattern"]


def test_low_pressure():
    d = diagnose(z(3, 5, 3.2))
    assert "presion_baja" in d["wear_pattern"]
    assert "desgaste_lateral_a" not in d["wear_pattern"]


def test_high_pressure():
    assert "presion_alta" in diagnose(z(5, 3.5, 5))["wear_pattern"]


def test_threshold_configurable():
    assert diagnose(z(4.5, 5, 5), diff_mm=1.0)["wear_pattern"] == []
    assert "desgaste_lateral_a" in diagnose(z(4.5, 5, 5), diff_mm=0.4)["wear_pattern"]


def test_irregular():
    d = diagnose(z(5, 5, 5), row_profile_mm=[5, 5.2, 3.8, 5.1])
    assert "desgaste_irregular" in d["wear_pattern"]


def test_status_illegal():
    d = diagnose(z(1.2, 2, 2))
    assert d["status"] == "ilegal" and "legal" in d["recommendations"][0]


def test_rotation_constraints():
    assert tire_type(None)["known"] is False
    t = tire_type("OUTSIDE")
    assert t["asymmetric"] and not t["directional"]
    rd = diagnose(z(3, 5, 5), markers=["ROTATION"])["recommendations"]
    assert any("no cambiarla de lado" in r for r in rd)
    ra = diagnose(z(3, 5, 5), markers="OUTSIDE")["recommendations"]
    assert any("vuelta en la llanta" in r for r in ra)
    ru = diagnose(z(3, 5, 5))["recommendations"]
    assert any("no se sabe" in r for r in ru)
