"""Medida de la profundidad con la sombra de una luz lateral, autocalibrada con el TWI.

Con una linterna a un lado (elevación θ), la pared del surco proyecta sobre el fondo una sombra de
longitud s = d / tan θ (en px: s = d · px_mm / tan θ). Sobre el TWI (1,6 mm de alto) la sombra es más
corta: s_twi = (d − 1,6) · px_mm / tan θ. Por tanto, sin conocer θ ni la escala:

    D = 1,6 / (1 − s_twi / s_fondo)          k = 1,6 / (s_fondo − s_twi)  [mm/px]   →  d(y) = k · s(y)

Todo se mide en la banda rectificada (surcos verticales). Luz 'left' = la linterna está a la
izquierda de la foto: la sombra empieza en el borde izquierdo del surco y crece hacia la derecha.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter

from ..config import TWI_HEIGHT_MM


@dataclass
class ShadowParams:
    rect_w: int | None = None        # None = automático (≈ resolución nativa de la banda en la foto)
    rect_h: int | None = None        # None = 1,4 × rect_w
    rect_w_range: tuple = (800, 2000)
    n_strips: int = 12
    band_px: int = 5                 # filas promediadas por muestra
    stride_px: int = 3
    win_frac: float = 1.3            # ventana a cada lado del centro del surco (× anchura)
    min_contrast: float = 0.03       # por debajo no hay sombra (TWI a ras); las sombras cortas se miden por área
    twi_len_frac: tuple = (0.012, 0.12)   # longitud plausible del TWI (fracción de la altura rectificada)
    twi_consensus_frac: float = 0.04       # alineación de los TWI entre surcos
    twi_q_min_drop: float = 0.07           # caída mínima relativa de la sombra en el TWI
    flush_ratio: float = 0.04              # (s_twi−c)/(s_fondo−c) por debajo: TWI a ras (≈ 1,6 mm)
    min_twi_step_px: float = 5.0           # s_fondo − s_twi mínimo para fiarse de la escala
    # sombra propia del canto redondeado del nervio: desplaza todas las sombras c = f·anchura del surco.
    # ÚNICO parámetro a calibrar con el profundímetro (shadow/calibrate.py; 3-5 medidas bastan).
    edge_offset_frac: float | None = None  # None = calibrado si existe, si no el valor por defecto
    saturation_frac: float = 0.8           # sombra ≥ 80 % del surco: cerca de la otra pared -> cota inferior
    frontier_mm: tuple = (1.4, 2.0)        # zona ilegal/cambiar no resoluble con sombras -> revisión
    edge_step_mm: float = 1.0              # escalones < h0 dan menos sombra de canto (ver solve_depth)
    local_frac: float = 0.10               # filas a cada lado del TWI para el fondo local
    measure_half_frac: float = 0.25        # zona de medida: TWI ± esta fracción de la altura
    n_grooves_expected: int = 4
    grid_rows: int = 24
    grid_cols: int = 60
    model_floor_mm: float = 0.2            # error de modelo (paredes no verticales, bordes redondeados)
    overlay_alpha: float = 0.45
    wear_diff_mm: float = 1.0
    feather_mm: float = 0.8                # diferencia izquierda-derecha para feathering
    mm_plausible: tuple = (0.0, 12.0)


@dataclass
class GrooveShadow:
    side: str
    ys: np.ndarray                    # filas (centro de cada muestra)
    s: np.ndarray                     # longitud de la sombra (px rectificados), NaN = sin medida
    xl: np.ndarray                    # inicio de la sombra (px, coordenadas de la imagen rectificada)
    xs: np.ndarray                    # fin de la sombra
    contrast: np.ndarray
    width_px: float
    twi: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
def _cross(p, i, thr, step):
    """Primer cruce de `thr` desde i en la dirección step (interpolación lineal, subpíxel)."""
    n = len(p)
    j = i
    while 0 <= j + step < n and p[j + step] <= thr:
        j += step
    k = j + step
    if not (0 <= k < n):
        return None
    a, b = p[j], p[k]
    t = (thr - a) / (b - a) if b != a else 0.5
    return j + step * float(np.clip(t, 0, 1))


def profile_shadow(p: np.ndarray, center: float, width: float, min_contrast: float, dark: float = 0.0):
    """Perfil transversal con la luz a la IZQUIERDA. Devuelve (x_ini, x_fin, contraste) en coords del perfil.

    1) Localización: tramo oscuro que contiene el mínimo cerca del surco (umbral al 50 %).
    2) Longitud: ÁREA del déficit de luz, Σ (B(x) − p(x)) / (B(x) − dark), con B = nivel iluminado a la
       izquierda (nervio) y a la derecha (fondo o TWI). El desenfoque conserva el área, así que la medida
       es lineal también para sombras de pocos píxeles (la anchura al 50 % no lo es).
    `dark` = nivel de sombra total (0 si se ha restado la foto ambiente).
    """
    p = gaussian_filter1d(p.astype(float), 0.8)
    n = len(p)
    B = float(np.percentile(p, 80))
    lo, hi = int(max(0, center - 0.8 * width)), int(min(n, center + 0.8 * width))
    if hi - lo < 3 or B - dark <= 1e-6:
        return None, None, 0.0
    i = lo + int(np.argmin(p[lo:hi]))
    dmin = float(p[i])
    contrast = (B - dmin) / max(B - dark, 1e-6)
    if contrast < min_contrast:
        return float(center), float(center), contrast  # sin sombra (TWI a ras o sin luz)
    thr = 0.5 * (B + dmin)
    a = _cross(p, i, thr, -1)
    b = _cross(p, i, thr, +1)
    if a is None or b is None:
        return None, None, contrast
    m = max(3, int(0.2 * width))
    ia, ib = int(np.floor(a)), int(np.ceil(b))
    left = p[max(0, ia - 2 * m):max(1, ia - 1)]
    # meseta derecha: SOLO el fondo (o el TWI) entre el final de la sombra y la otra pared; si se
    # mira más allá se coge el nervio de enfrente (otro albedo) y la sombra del fondo se infla
    xr = a + 0.95 * width                      # otra pared (aprox.)
    r1 = int(min(n, max(ib + 3, min(ib + 1 + 0.15 * width, xr))))
    right = p[min(n - 1, ib + 1):r1]
    BL = float(np.median(left)) if left.size else B
    BR = float(np.median(right)) if right.size else B
    x0, x1 = max(0, ia - m), min(n, max(r1, ib + m + 1))  # integrar más allá (cola del desenfoque)
    xs = np.arange(x0, x1)
    Bref = np.where(xs < 0.5 * (a + b), BL, BR)
    den = np.maximum(Bref - dark, 1e-6)
    s = float(np.sum(np.clip((Bref - p[x0:x1]) / den, 0, 1)))
    return a, a + s, contrast


def measure_groove(img_rect: np.ndarray, groove, side: str, P: ShadowParams, dark: float = 0.0) -> GrooveShadow:
    """Longitud de la sombra fila a fila a lo largo de un surco (imagen rectificada, float, 1 canal)."""
    H, W = img_rect.shape[:2]
    w = float(max(groove.width, 0.02 * W))
    ys0 = np.arange(0, H - P.band_px, P.stride_px)
    s = np.full(len(ys0), np.nan)
    xl = np.full(len(ys0), np.nan)
    xe = np.full(len(ys0), np.nan)
    con = np.zeros(len(ys0))
    xs_row = groove.xs_by_row if groove.xs_by_row is not None else np.full(H, groove.x)
    for i, y0 in enumerate(ys0):
        c = float(xs_row[min(H - 1, y0 + P.band_px // 2)])
        lo, hi = int(max(0, c - P.win_frac * w)), int(min(W, c + P.win_frac * w + 1))
        if hi - lo < 6:
            continue
        p = img_rect[y0:y0 + P.band_px, lo:hi].mean(0)
        cc = c - lo
        if side == "right":
            p = p[::-1]
            cc = (hi - lo - 1) - cc
        a, b, k = profile_shadow(p, cc, w, P.min_contrast, dark)
        con[i] = k
        if a is None:
            continue
        if side == "right":
            a, b = (hi - lo - 1) - a, (hi - lo - 1) - b  # ahora a > b: la sombra crece hacia la izquierda
            xl[i], xe[i] = lo + a, lo + b
        else:
            xl[i], xe[i] = lo + a, lo + b
        s[i] = abs(b - a)
    return GrooveShadow(side, ys0 + P.band_px / 2, s, xl, xe, con, w)


# ---------------------------------------------------------------------------
def _fill(v):
    v = np.asarray(v, float)
    ok = np.isfinite(v)
    if ok.sum() < 2:
        return np.where(ok, v, np.nanmedian(v) if ok.any() else 0.0)
    return np.interp(np.arange(len(v)), np.where(ok)[0], v[ok])


def twi_candidates(gs: GrooveShadow, H: int, P: ShadowParams, top: int = 3):
    """Tramos donde la sombra es claramente más corta que alrededor (TWI). Devuelve [(y0, y1, score)]."""
    s = _fill(gs.s)
    n = len(s)
    if n < 10 or not np.isfinite(gs.s).any():
        return []
    win = max(5, int(0.15 * H / P.stride_px)) | 1
    s_med = median_filter(s, size=win, mode="nearest")
    q = s / np.maximum(s_med, 1e-6)
    # ruido relativo de q fuera de los candidatos
    mad = 1.4826 * np.median(np.abs(q - np.median(q)))
    thr = 1 - max(P.twi_q_min_drop, 4 * mad)
    cand = q < thr
    # cerrar huecos de 1-2 muestras
    c2 = cand.copy()
    for g in (1, 2):
        c2[g:-g] |= cand[:-2 * g] & cand[2 * g:]
    runs = []
    i = 0
    Lmin, Lmax = P.twi_len_frac[0] * H, P.twi_len_frac[1] * H
    while i < n:
        if c2[i]:
            j = i
            while j + 1 < n and c2[j + 1]:
                j += 1
            L = (j - i + 1) * P.stride_px
            if Lmin <= L <= Lmax:
                depth = float(1 - np.mean(q[i:j + 1]))
                runs.append((float(gs.ys[i]), float(gs.ys[j]), depth * np.sqrt(L / Lmin)))
            i = j + 1
        else:
            i += 1
    runs.sort(key=lambda r: -r[2])
    return runs[:top]


def consensus_twi(all_cands: list[list], H: int, P: ShadowParams):
    """Fila del TWI común a todos los surcos (los TWI de una misma posición están alineados)."""
    tol = P.twi_consensus_frac * H
    pts = [(0.5 * (a + b), sc) for cands in all_cands for (a, b, sc) in cands]
    if not pts:
        return None
    best, best_sc = None, -1
    for yc, _ in pts:
        sc = 0.0
        for cands in all_cands:
            near = [c[2] for c in cands if abs(0.5 * (c[0] + c[1]) - yc) <= tol]
            sc += max(near) if near else 0.0
        if sc > best_sc:
            best, best_sc = yc, sc
    return best


def twi_ratio(gs: GrooveShadow, run, H: int, P: ShadowParams, c_px: float = 0.0, rng=None):
    """Relación de sombras en el TWI y en el fondo cercano -> D, k y su incertidumbre (Monte Carlo).

        k = 1,6 / (s_fondo − s_twi)          (el desplazamiento del canto se cancela)
        D = k · (s_fondo − c)                c = sombra propia del canto (px)
    """
    y0, y1 = run
    L = y1 - y0
    core = (gs.ys >= y0 + 0.2 * L) & (gs.ys <= y1 - 0.2 * L)
    m = max(0.3 * L, 2 * P.stride_px)
    span = P.local_frac * H
    bot = ((gs.ys < y0 - m) & (gs.ys > y0 - m - span)) | ((gs.ys > y1 + m) & (gs.ys < y1 + m + span))
    sb = gs.s[bot]
    sb = sb[np.isfinite(sb)]
    run_s = gs.s[(gs.ys >= y0) & (gs.ys <= y1)]
    run_s = run_s[np.isfinite(run_s)]
    if run_s.size < 2 or sb.size < 4:
        return None
    s_b = float(np.median(sb))
    # meseta del TWI: filas por debajo del punto medio entre el mínimo y el fondo (los extremos del TWI
    # son transiciones con sombra intermedia y no deben entrar en la mediana)
    thr = 0.5 * (float(np.percentile(run_s, 25)) + s_b)
    st = run_s[run_s <= thr]
    if st.size < 2:
        st = gs.s[core]
        st = st[np.isfinite(st)]
        if st.size < 2:
            return None
    s_t = float(np.median(st))
    se = lambda v: 1.4826 * np.median(np.abs(v - np.median(v))) / np.sqrt(max(1, v.size / 2)) + 0.05
    se_t, se_b = se(st), se(sb)
    r = max(0.0, s_t - c_px) / (s_b - c_px) if s_b - c_px > 0 else np.nan
    # a ras = (casi) sin sombra sobre el TWI; un escalón pequeño ya da algo de sombra aunque menos que c
    flush = bool(s_t < max(0.8, 0.4 * c_px) or s_b < 1.0)
    saturated = bool(s_b >= P.saturation_frac * gs.width_px)
    out = {"y0": y0, "y1": y1, "y": 0.5 * (y0 + y1), "s_twi": s_t, "s_bottom": s_b, "se_twi": se_t,
           "se_bottom": se_b, "ratio": r, "flush": flush, "saturated": saturated, "c_px": c_px,
           "w_px": gs.width_px}
    rng = rng or np.random.default_rng(0)
    bs = rng.normal(s_b, se_b, 2000)
    ts = np.clip(rng.normal(s_t, se_t, 2000), 0, None)
    cs = np.clip(rng.normal(c_px, 0.3 * c_px + 0.2, 2000), 0, None)  # el canto también es incierto
    Ds = solve_depth(bs, ts, cs, P.edge_step_mm)
    D = float(solve_depth(np.array([s_b]), np.array([s_t]), np.array([c_px]), P.edge_step_mm)[0])
    if s_b - s_t > 0.3 and np.isfinite(D):
        out["D"] = max(0.0, D)
        out["k"] = out["D"] / max(s_b - c_px, 1e-6)          # mm por px de sombra (para el resto del surco)
        if saturated:  # el área se infla cerca de la otra pared: se da la cota inferior
            out["D"] = min(out["D"], out["k"] * (P.saturation_frac * gs.width_px - c_px))
        out["D_sd"] = float(np.nanstd(np.clip(Ds, 0, 20)))
    else:
        out["k"], out["D"], out["D_sd"] = None, None, None
    out["D_samples"] = Ds[np.isfinite(Ds)]
    return out


def solve_depth(s_b, s_t, c, h0: float = 1.0, iters: int = 15):
    """D a partir de las sombras del fondo (s_b) y del TWI (s_t) con el canto c (px).

    El canto del nervio da una sombra propia c; sobre el TWI el escalón es D − 1,6 y, si es pequeño
    (< h0 mm), su canto da menos sombra: c_twi = c · min(1, (D − 1,6)/h0). Punto fijo:
        (s_t − c_twi) / (s_b − c) = (D − 1,6) / D
    """
    s_b, s_t, c = (np.asarray(v, float) for v in (s_b, s_t, c))
    den = s_b - c
    ok = den > 0.3
    D = np.where(ok, TWI_HEIGHT_MM * den / np.where(ok, np.maximum(s_b - s_t, 0.3), 1), np.nan)
    for _ in range(iters):
        ct = c * np.clip((D - TWI_HEIGHT_MM) / h0, 0, 1) if h0 > 0 else c
        r = np.clip(s_t - ct, 0, None) / np.where(ok, den, 1)
        D = np.where(ok & (r < 0.97), TWI_HEIGHT_MM / np.clip(1 - r, 0.03, None), np.nan)
    return D


def edge_offset_px(gs: GrooveShadow, P: ShadowParams) -> float:
    f = P.edge_offset_frac
    if f is None:
        from .calibrate import load_edge_offset

        f = load_edge_offset()
    return float(f) * gs.width_px


def find_groove_twis(shadows: list[GrooveShadow], H: int, P: ShadowParams):
    """TWI de cada surco con consenso entre surcos. Devuelve (y_consenso, [twi_dict | None])."""
    cands = [twi_candidates(g, H, P) for g in shadows]
    yc = consensus_twi(cands, H, P)
    tol = P.twi_consensus_frac * H
    res = []
    for g, cs in zip(shadows, cands):
        near = [c for c in cs if yc is not None and abs(0.5 * (c[0] + c[1]) - yc) <= tol]
        if not near:
            res.append(None)
            continue
        c = max(near, key=lambda c: c[2])
        t = twi_ratio(g, (c[0], c[1]), H, P, edge_offset_px(g, P))
        if t is not None:
            t["score"] = c[2]
            t["outliers_discarded"] = [list(map(float, x[:2])) for x in cs if x is not c and x not in near]
        res.append(t)
    return yc, res


def k_by_groove(xs: list[float], twis: list[dict | None]):
    """mm/px por surco. Los surcos sin TWI usan la interpolación (la linterna está a un lado: k cambia
    suavemente a lo ancho). Devuelve (ks, fuente)."""
    xs = np.asarray(xs, float)
    kk = np.array([t["k"] if (t and t.get("k") and not t["flush"]) else np.nan for t in twis], float)
    ok = np.isfinite(kk)
    if not ok.any():
        return [None] * len(xs), ["none"] * len(xs)
    if ok.sum() == 1:
        return [float(kk[ok][0])] * len(xs), ["twi" if o else "propagated" for o in ok]
    # 1/k es lineal en la distancia a la linterna -> interpolación en 1/k
    inv = np.interp(xs, xs[ok], 1 / kk[ok])
    return [float(kk[i]) if ok[i] else float(1 / inv[i]) for i in range(len(xs))], \
        ["twi" if o else "interpolated" for o in ok]


# ---------------------------------------------------------------------------
def led_component(lit: np.ndarray, ambient: np.ndarray | None, mask: np.ndarray | None = None) -> np.ndarray:
    """Parte de la imagen debida solo a la linterna: lit − g·ambient (g compensa la exposición)."""
    lit = lit.astype(np.float32)
    if ambient is None:
        return lit
    amb = ambient.astype(np.float32)
    sel = (amb > 8) if mask is None else (mask & (amb > 8))
    ratio = lit[sel] / amb[sel]
    g = float(np.percentile(ratio, 3)) if ratio.size else 0.0
    return np.clip(lit - g * amb, 0, None)


def align_to(ref_gray: np.ndarray, mov_gray: np.ndarray, mov_full=None, scale_w: int = 500):
    """Alinea `mov` con `ref` (homografía ECC sobre bordes suavizados). Devuelve (alineada, ok, H)."""
    h, w = ref_gray.shape[:2]
    s = scale_w / w
    def prep(g):
        g = cv2.resize(g, (scale_w, int(h * s)), interpolation=cv2.INTER_AREA).astype(np.float32)
        gx = cv2.Sobel(g, cv2.CV_32F, 1, 0)
        gy = cv2.Sobel(g, cv2.CV_32F, 0, 1)
        m = cv2.GaussianBlur(np.sqrt(gx ** 2 + gy ** 2), (0, 0), 2)
        return m / (m.max() + 1e-6)
    a, b = prep(ref_gray), prep(mov_gray)
    Hm = np.eye(3, dtype=np.float32)
    try:
        _, Hm = cv2.findTransformECC(a, b, Hm, cv2.MOTION_HOMOGRAPHY,
                                     (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 80, 1e-5), None, 5)
    except cv2.error:
        return (mov_full if mov_full is not None else mov_gray), False, np.eye(3)
    S = np.diag([s, s, 1]).astype(np.float32)
    Hf = np.linalg.inv(S) @ Hm @ S
    src = mov_full if mov_full is not None else mov_gray
    out = cv2.warpPerspective(src, Hf, (w, h), flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_REPLICATE)
    shift = float(np.hypot(Hf[0, 2], Hf[1, 2]))
    return out, shift < 0.08 * w, Hf


def _dark_com(img_rect, g, rows, W):
    """Centro de masas de la oscuridad alrededor de un surco (px, coordenadas de la imagen)."""
    w = max(g.width, 0.02 * W)
    lo, hi = max(0, int(g.x - 1.2 * w)), min(W, int(g.x + 1.2 * w))
    prof = img_rect[rows, lo:hi].mean(0)
    if prof.size < 6:
        return None
    d = np.clip(np.percentile(prof, 85) - prof, 0, None)
    return None if d.sum() <= 0 else lo + float(np.sum(d * np.arange(prof.size)) / d.sum())


def detect_light_side(img_rect: np.ndarray, grooves, rows: slice, ref_rect: np.ndarray | None = None) -> str:
    """¿Linterna a la izquierda o a la derecha? La sombra queda pegada a la pared del lado de la luz.

    Con referencia (foto ambiente u otra luz) se compara el centro de la oscuridad de ambas: es robusto
    aunque el centro detectado del surco esté desplazado. Sin referencia, mitad izquierda vs derecha.
    """
    W = img_rect.shape[1]
    votes = 0.0
    for g in grooves:
        if ref_rect is not None:
            a, b = _dark_com(img_rect, g, rows, W), _dark_com(ref_rect, g, rows, W)
            if a is None or b is None:
                continue
            votes += np.sign(b - a)  # oscuridad más a la izquierda que en la referencia -> luz izquierda
        else:
            w = max(g.width, 0.02 * W)
            prof = img_rect[rows, max(0, int(g.x - w)):min(W, int(g.x + w))].mean(0)
            if prof.size < 6:
                continue
            h = prof.size // 2
            votes += 1 if prof[:h].mean() < prof[h:].mean() else -1
    return "left" if votes >= 0 else "right"


def lateral_evidence(lit_rect: np.ndarray, ref_rect: np.ndarray, grooves, rows: slice, side: str) -> dict:
    """¿La foto con linterna tiene de verdad una sombra lateral? Desplazamiento de la oscuridad de cada surco
    respecto a la referencia (ambiente u otra luz) hacia el lado de la luz, en fracción de la anchura."""
    W = lit_rect.shape[1]
    shifts = []
    for g in grooves:
        a, b = _dark_com(lit_rect, g, rows, W), _dark_com(ref_rect, g, rows, W)
        if a is None or b is None:
            continue
        sh = (b - a) / max(g.width, 1.0)  # > 0: oscuridad desplazada a la izquierda
        shifts.append(sh if side == "left" else -sh)
    if not shifts:
        return {"ok": False, "consistent": 0.0, "median_shift": 0.0}
    sh = np.asarray(shifts)
    cons = float(np.mean(sh > 0.03))
    med = float(np.median(sh))
    # sin luz lateral el desplazamiento es ~0; con surcos profundos (sombra casi de todo el surco) baja a ~0,06
    return {"ok": bool(cons >= 0.5 and med >= 0.035), "consistent": round(cons, 2), "median_shift": round(med, 3)}
