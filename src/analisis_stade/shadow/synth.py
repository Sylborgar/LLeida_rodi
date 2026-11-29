"""Generador sintético de fotos de banda con profundidad conocida (demo y tests, sin datos reales).

Modelo: mapa de alturas en mm (fondo del surco = 0, nervio = profundidad del dibujo), TWI de 1,6 mm
dentro de cada surco, láminas transversales, suciedad, ondulación (cupping) y feathering. Se renderiza:
  - `ambient`: luz difusa (con oclusión en los surcos), como una foto normal;
  - `left` / `right`: luz lateral (linterna) a elevación θ con sombras proyectadas;
y se pega en perspectiva sobre un fondo (como una foto de móvil). Devuelve también la verdad (GT).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter, maximum_filter

from ..config import TWI_HEIGHT_MM, status_for


@dataclass
class TreadSpec:
    depth_mm: tuple = (5.0, 5.0, 5.0, 5.0)   # profundidad por surco (A ... B)
    width_mm: float = 200.0
    length_mm: float = 280.0
    ppm: float = 4.0                          # px por mm del render
    grooves_frac: tuple = (0.2, 0.4, 0.6, 0.8)
    groove_w_mm: float = 9.0
    twi_v: float = 0.72                       # posición del TWI a lo largo (0 = arriba)
    twi_len_mm: float = 10.0
    sipe_every_mm: float = 22.0               # láminas transversales en los nervios (0 = sin)
    sipe_w_mm: float = 1.0
    cupping_amp_mm: float = 0.0               # ondulación a lo largo de la banda
    cupping_period_mm: float = 70.0
    feather_mm: float = 0.0                   # nervio inclinado: borde derecho - borde izquierdo
    dirt: int = 0                             # piedras / suciedad dentro de los surcos
    seed: int = 0


@dataclass
class ShotSpec:
    theta_deg: float = 47.0                   # elevación de la linterna (protocolo: ≈ 45°)
    curvature_deg: float = 25.0               # inclinación de la superficie en la parte alta (cilindro)
    point_light_mm: float | None = None       # distancia lateral de la linterna (None = luz paralela)
    noise: float = 2.0                        # ruido (niveles de gris)
    jitter_px: float = 0.0                    # movimiento de la cámara entre fotos (px)
    blur_px: float = 0.7
    jpeg_q: int = 88
    canvas_wh: tuple = (1200, 1600)
    quad: tuple | None = None                 # TL, TR, BR, BL en la foto (None = por defecto)
    exposure: dict = field(default_factory=lambda: {"ambient": 1.0, "left": 1.0, "right": 1.0})


# ---------------------------------------------------------------------------
def heightmap(spec: TreadSpec):
    rng = np.random.default_rng(spec.seed)
    W, H = int(spec.width_mm * spec.ppm), int(spec.length_mm * spec.ppm)
    x = (np.arange(W) + 0.5) / spec.ppm
    y = (np.arange(H) + 0.5) / spec.ppm
    gc = np.asarray(spec.grooves_frac) * spec.width_mm
    hw = spec.groove_w_mm / 2
    dk = np.asarray(spec.depth_mm, float)
    Dx = np.interp(x, gc, dk)
    cup = spec.cupping_amp_mm * 0.5 * (1 - np.cos(2 * np.pi * y / spec.cupping_period_mm))
    Drib = Dx[None, :] - cup[:, None]                  # altura del nervio (sin feathering)
    Z = Drib.copy()
    # feathering: rampa dentro de cada nervio
    if spec.feather_mm:
        bounds = [0.0] + [b for c in gc for b in (c - hw, c + hw)] + [spec.width_mm]
        for a, b in zip(bounds[0::2], bounds[1::2]):
            sel = (x >= a) & (x < b)
            u = (x[sel] - a) / max(b - a, 1e-6)
            Z[:, sel] += spec.feather_mm * (u - 0.5)
    in_g = np.zeros(W, bool)
    for c in gc:
        in_g |= np.abs(x - c) < hw
    # láminas: cortes transversales finos en los nervios (70 % de la altura)
    if spec.sipe_every_mm:
        ph = rng.uniform(0, spec.sipe_every_mm)
        sipe_rows = ((y + ph) % spec.sipe_every_mm) < spec.sipe_w_mm
        Z[np.ix_(sipe_rows, ~in_g)] *= 0.3
    Z[:, in_g] = 0.0
    # TWI
    y_twi = spec.twi_v * spec.length_mm
    twi_rows = np.abs(y - y_twi) < spec.twi_len_mm / 2
    twi_mask = np.zeros((H, W), bool)
    for c in gc:
        cols = np.abs(x - c) < hw
        twi_mask[np.ix_(twi_rows, cols)] = True
    Z[twi_mask] = np.minimum(TWI_HEIGHT_MM, Drib[twi_mask])
    # suciedad: bultos dentro de los surcos (fuera del TWI)
    dirt_mask = np.zeros((H, W), np.float32)
    for _ in range(spec.dirt):
        c = gc[rng.integers(len(gc))] + rng.uniform(-hw * 0.5, hw * 0.5)
        yy = rng.uniform(0.1, 0.95) * spec.length_mm
        if abs(yy - y_twi) < spec.twi_len_mm * 2:
            yy += 3 * spec.twi_len_mm
        r = rng.uniform(2.5, 4.5)
        h = rng.uniform(1.0, 2.5)
        blob = np.exp(-(((x[None, :] - c) ** 2 + (y[:, None] - yy) ** 2) / (2 * r ** 2)))
        bump = h * blob * in_g[None, :]
        Z = np.maximum(Z, bump * (Z < 0.5) + Z * (Z >= 0.5))
        dirt_mask = np.maximum(dirt_mask, (blob > 0.3) * in_g[None, :])
    return Z, dict(x=x, y=y, gc=gc, Drib=Drib, twi_mask=twi_mask, dirt=dirt_mask, in_g=in_g, y_twi=y_twi)


def _tan_theta(spec: TreadSpec, shot: ShotSpec, x, y, side):
    """tan θ efectivo por píxel: elevación de la linterna, luz puntual y curvatura del cilindro."""
    t0 = np.tan(np.radians(shot.theta_deg))
    if shot.point_light_mm:
        # linterna a `point_light_mm` del borde de la banda, a la altura que da θ en el centro
        h = t0 * (shot.point_light_mm + spec.width_mm / 2)
        dist = (x + shot.point_light_mm) if side == "left" else (spec.width_mm - x + shot.point_light_mm)
        tx = h / dist
    else:
        tx = np.full_like(x, t0)
    v = y / spec.length_mm
    phi = np.radians(shot.curvature_deg) * (1 - v) ** 1.5
    return tx[None, :] * np.cos(phi)[:, None]


def render(Z, info, spec: TreadSpec, shot: ShotSpec, light: str | None, rng):
    """light: None (ambiente), 'left' o 'right'. Devuelve imagen float [0,1] del rectángulo de la banda."""
    ppm = spec.ppm
    Zs = gaussian_filter(Z, 0.35 * ppm)
    gy, gx = np.gradient(Zs * ppm)  # pendiente (mm/mm)
    nrm = np.sqrt(gx ** 2 + gy ** 2 + 1)
    nx, ny, nz = -gx / nrm, -gy / nrm, 1 / nrm
    alb = 0.33 * (1 + 0.06 * rng.standard_normal(Z.shape)) * (1 + 0.05 * gaussian_filter(rng.standard_normal(Z.shape), 12) * 8)
    alb = gaussian_filter(alb, 0.6)
    alb = np.where(info["in_g"][None, :] & (Z < 0.2), alb * 0.85, alb)
    alb = alb * (1 - 0.35 * info["dirt"]) + 0.12 * info["dirt"]
    D = np.maximum(info["Drib"], 0.3)
    occl = np.clip((maximum_filter(Z, size=int(spec.groove_w_mm * ppm * 1.2)) - Z) / D, 0, 1)
    amb = (0.30 + 0.25 * nz) * (1 - 0.55 * occl)
    if light is None:
        return np.clip(alb * amb * 2.0, 0, 1)
    H, W = Z.shape
    tan = _tan_theta(spec, shot, info["x"], info["y"], light)
    cos_t = 1 / np.sqrt(1 + tan ** 2)
    sin_t = tan * cos_t
    lx = -cos_t if light == "left" else cos_t
    lam = np.clip(nx * lx + nz * sin_t, 0, None)
    shadow = np.zeros((H, W), bool)
    T = int(np.ceil(Z.max() / max(tan.min(), 0.05) * ppm)) + 2
    for t in range(1, T + 1):
        if light == "left":
            occ = np.full_like(Z, -1e9)
            occ[:, t:] = Z[:, :-t]
        else:
            occ = np.full_like(Z, -1e9)
            occ[:, :-t] = Z[:, t:]
        shadow |= occ > Z + (t / ppm) * tan
    led = lam * (~shadow)
    led = gaussian_filter(led, 0.4)
    return np.clip(alb * (0.35 * amb + 1.25 * led) * 2.0, 0, 1)


def _background(wh, rng):
    W, H = wh
    yy = np.linspace(0, 1, H)[:, None]
    bg = 0.30 + 0.12 * yy + 0.03 * gaussian_filter(rng.standard_normal((H, W)), 25) * 10
    return np.clip(bg, 0, 1)


def default_quad(shot: ShotSpec):
    W, H = shot.canvas_wh
    return np.float32([[0.24 * W, 0.08 * H], [0.78 * W, 0.08 * H], [0.90 * W, 0.95 * H], [0.10 * W, 0.95 * H]])


def to_photo(rect_img, shot: ShotSpec, rng, shift=(0.0, 0.0), gain=1.0):
    Hr, Wr = rect_img.shape
    W, H = shot.canvas_wh
    quad = np.float32(shot.quad) if shot.quad is not None else default_quad(shot)
    quad = quad + np.float32(shift)
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [Wr, 0], [Wr, Hr], [0, Hr]]), quad)
    warped = cv2.warpPerspective(rect_img.astype(np.float32), M, (W, H), flags=cv2.INTER_AREA)
    m = cv2.warpPerspective(np.ones_like(rect_img, np.float32), M, (W, H), flags=cv2.INTER_LINEAR)
    bg = _background((W, H), np.random.default_rng(12345))  # el fondo no cambia entre fotos
    img = (m * warped + (1 - m) * bg) * gain
    if shot.blur_px:
        img = cv2.GaussianBlur(img, (0, 0), shot.blur_px)
    img = np.clip(img * 255 + rng.normal(0, shot.noise, img.shape), 0, 255).astype(np.uint8)
    bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, shot.jpeg_q])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR), quad


def gt_of(spec: TreadSpec, info) -> dict:
    """Verdad: profundidad por surco en la fila del TWI y perfil a lo largo de la banda."""
    x, y, gc, Drib = info["x"], info["y"], info["gc"], info["Drib"]
    j = int(np.argmin(np.abs(y - info["y_twi"])))
    hw = spec.groove_w_mm / 2
    by_groove = []
    left_wall, right_wall = [], []
    for c in gc:
        i = int(np.argmin(np.abs(x - c)))
        by_groove.append(float(Drib[j, i]))
        f = spec.feather_mm / 2
        left_wall.append(float(Drib[j, i] + f))
        right_wall.append(float(Drib[j, i] - f))
    n = len(by_groove)
    zones = {"zone_a": by_groove[0], "zone_b": by_groove[-1],
             "center": float(np.mean(by_groove[1:-1])) if n >= 3 else None}
    vals = [v for v in zones.values() if v is not None]
    prof_v = np.linspace(0, 1, 50)
    prof = [np.interp(prof_v * spec.length_mm, y, Drib[:, int(np.argmin(np.abs(x - c)))]).round(3).tolist() for c in gc]
    return {"depth_mm_by_groove": [round(v, 3) for v in by_groove], "depth_mm": {k: (None if v is None else round(v, 3))
                                                                              for k, v in zones.items()},
            "left_wall_mm": left_wall, "right_wall_mm": right_wall, "status": status_for(min(vals)),
            "twi_v": spec.twi_v, "grooves_u": list(spec.grooves_frac), "profile_v": prof_v.round(3).tolist(),
            "profile_mm_by_groove": prof}


def make_shots(spec: TreadSpec | None = None, shot: ShotSpec | None = None, lights=("ambient", "left", "right")):
    """Fotos sintéticas + mask_json (quad, como el módulo de captura) + verdad."""
    spec = spec or TreadSpec()
    shot = shot or ShotSpec()
    rng = np.random.default_rng(spec.seed + 1000)
    Z, info = heightmap(spec)
    images, quads = {}, {}
    for i, l in enumerate(lights):
        r = render(Z, info, spec, shot, None if l == "ambient" else l, rng)
        sh = (0.0, 0.0) if (i == 0 or not shot.jitter_px) else tuple(rng.normal(0, shot.jitter_px, 2))
        images[l], quads[l] = to_photo(r, shot, rng, sh, shot.exposure.get(l, 1.0))
    q0 = quads[lights[0]]
    y0 = q0[0, 1] + spec.twi_v * (q0[3, 1] - q0[0, 1])
    mask_json = {"tread_quad_px": q0.round(1).tolist()}
    gt = gt_of(spec, info)
    gt.update(spec=asdict(spec), shot=asdict(shot), twi_y_px_approx=float(y0))
    return {"images": images, "mask_json": mask_json, "gt": gt}


# --- escenarios para la demo ---------------------------------------------------
SCENARIOS = {
    "nuevo": dict(depth_mm=(7.5, 7.7, 7.7, 7.5)),
    "medio": dict(depth_mm=(4.6, 4.9, 4.9, 4.6)),
    "cambiar": dict(depth_mm=(2.0, 2.1, 2.1, 2.0)),
    "ilegal": dict(depth_mm=(1.2, 1.35, 1.35, 1.2)),
    "hombro_a_gastado": dict(depth_mm=(2.0, 4.0, 4.4, 4.8)),
    "presion_baja": dict(depth_mm=(2.8, 4.8, 4.8, 2.8)),
    "presion_alta": dict(depth_mm=(5.2, 3.0, 3.0, 5.2)),
    "feathering": dict(depth_mm=(4.5, 4.6, 4.6, 4.5), feather_mm=1.4),
    "suciedad": dict(depth_mm=(4.0, 4.2, 4.2, 4.0), dirt=5),
}


def scenario(name: str, seed: int = 0, shot: ShotSpec | None = None, **over):
    kw = dict(SCENARIOS[name])
    kw.update(over)
    return make_shots(TreadSpec(seed=seed, **kw), shot)


def tire_session(base_depth=(4.5, 4.8, 4.8, 4.5), offsets=(0, 0, -1.6, 0, 0, 0), n_positions: int = 6,
                 seed: int = 0, shot: ShotSpec | None = None, **over):
    """Una rueda: una foto (3 luces) en cada uno de los 6 TWI. `offsets` = mm restados en cada posición
    (p. ej. un plano de frenada en la posición 3, o +-0,6 alternado = cupping)."""
    out = []
    for p in range(n_positions):
        d = tuple(max(0.6, v + offsets[p % len(offsets)]) for v in base_depth)
        s = make_shots(TreadSpec(depth_mm=d, seed=seed * 100 + p, **over), shot)
        s["position"] = p + 1
        out.append(s)
    return out
