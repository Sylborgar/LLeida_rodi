"""Rectificación («desenrollado») de la banda con homografías reversibles.

La banda es un cilindro: una sola homografía (quad -> rectángulo) es una aproximación. Por eso
se usa una homografía POR FRANJA horizontal (n_strips). Con n_strips=1 se obtiene la homografía
única del quad. Todas son reversibles: H_i (imagen -> rect) y H_i⁻¹ (rect -> imagen), y así el
mapa de calor se proyecta después sobre la foto original.

Convención del quad: 4 puntos [x, y] en píxeles de la imagen, orden TL, TR, BR, BL.
"""
from __future__ import annotations

import cv2
import numpy as np


def order_quad(pts) -> np.ndarray:
    """Ordena 4 puntos como TL, TR, BR, BL."""
    p = np.asarray(pts, dtype=np.float64).reshape(4, 2)
    s, d = p.sum(1), np.diff(p, axis=1).ravel()
    return np.array([p[np.argmin(s)], p[np.argmin(d)], p[np.argmax(s)], p[np.argmax(d)]])


def edges_from_mask(mask: np.ndarray, top_margin: float = 0.04, smooth: int = 31,
                    y_range: tuple[int, int] | None = None):
    """Bordes izquierdo/derecho de la rueda, fila a fila, a partir de una máscara binaria.

    Devuelve (ys, left_x, right_x) suavizados. `top_margin` recorta la parte superior, donde la
    banda se curva hacia el horizonte y no se puede medir.
    """
    rows = np.where(mask.any(1))[0]
    if rows.size < 20:
        raise ValueError("máscara de la rueda vacía o demasiado pequeña")
    y0, y1 = int(rows.min()), int(rows.max())
    if y_range is not None:
        y0, y1 = max(y0, int(y_range[0])), min(y1, int(y_range[1]))
    y0 = int(y0 + top_margin * (y1 - y0))
    ys = np.arange(y0, y1 + 1)
    L = np.array([np.argmax(mask[y]) for y in ys], float)
    R = np.array([mask.shape[1] - 1 - np.argmax(mask[y][::-1]) for y in ys], float)
    k = max(3, smooth | 1)
    from scipy.ndimage import median_filter, uniform_filter1d

    L = uniform_filter1d(median_filter(L, k, mode="nearest"), k, mode="nearest")
    R = uniform_filter1d(median_filter(R, k, mode="nearest"), k, mode="nearest")
    return ys, L, R


class TreadRectifier:
    """Conjunto de homografías por franjas entre la foto y el espacio rectificado (W x H)."""

    def __init__(self, left_pts: np.ndarray, right_pts: np.ndarray, rect_w: int = 600, rect_h: int = 1200):
        # left_pts/right_pts: (n_strips+1, 2), de arriba (t=0) abajo (t=1)
        self.left = np.asarray(left_pts, np.float64)
        self.right = np.asarray(right_pts, np.float64)
        self.W, self.H = int(rect_w), int(rect_h)
        self.n = len(self.left) - 1
        self.ys = np.linspace(0, self.H, self.n + 1)
        self.Hs, self.Hinvs, self.quads = [], [], []
        for i in range(self.n):
            src = np.float32([self.left[i], self.right[i], self.right[i + 1], self.left[i + 1]])
            dst = np.float32([[0, self.ys[i]], [self.W, self.ys[i]], [self.W, self.ys[i + 1]], [0, self.ys[i + 1]]])
            Hm = cv2.getPerspectiveTransform(src, dst)
            self.Hs.append(Hm)
            self.Hinvs.append(np.linalg.inv(Hm))
            self.quads.append(src)
        q = self.outer_quad
        self.H_global = cv2.getPerspectiveTransform(
            np.float32(q), np.float32([[0, 0], [self.W, 0], [self.W, self.H], [0, self.H]]))
        self.Hinv_global = np.linalg.inv(self.H_global)

    # --- constructores ------------------------------------------------------
    @classmethod
    def from_quad(cls, quad, n_strips: int = 1, rect_w: int = 600, rect_h: int = 1200):
        q = order_quad(quad)
        t = np.linspace(0, 1, n_strips + 1)[:, None]
        left = q[0] + t * (q[3] - q[0])
        right = q[1] + t * (q[2] - q[1])
        return cls(left, right, rect_w, rect_h)

    @classmethod
    def from_edges(cls, ys, L, R, n_strips: int = 12, rect_w: int = 600, rect_h: int = 1200):
        yk = np.linspace(ys[0], ys[-1], n_strips + 1)
        left = np.stack([np.interp(yk, ys, L), yk], 1)
        right = np.stack([np.interp(yk, ys, R), yk], 1)
        return cls(left, right, rect_w, rect_h)

    @classmethod
    def from_mask(cls, mask, n_strips=12, rect_w=600, rect_h=1200, top_margin=0.04, y_range=None):
        ys, L, R = edges_from_mask(mask, top_margin, y_range=y_range)
        return cls.from_edges(ys, L, R, n_strips, rect_w, rect_h)

    # --- propiedades --------------------------------------------------------
    @property
    def outer_quad(self) -> np.ndarray:
        return np.array([self.left[0], self.right[0], self.right[-1], self.left[-1]])

    def polygon(self) -> np.ndarray:
        """Contorno completo (bordes curvos incluidos) en píxeles de la imagen."""
        return np.vstack([self.left, self.right[::-1]]).astype(np.int32)

    def strip_of_row(self, y_rect: np.ndarray) -> np.ndarray:
        return np.clip(np.searchsorted(self.ys, y_rect, side="right") - 1, 0, self.n - 1)

    # --- puntos -------------------------------------------------------------
    def rect_to_img(self, pts) -> np.ndarray:
        p = np.asarray(pts, np.float64).reshape(-1, 2)
        out = np.empty_like(p)
        s = self.strip_of_row(p[:, 1])
        for i in np.unique(s):
            sel = s == i
            out[sel] = cv2.perspectiveTransform(p[sel][None].astype(np.float64), self.Hinvs[i])[0]
        return out

    def img_to_rect(self, pts) -> np.ndarray:
        p = np.asarray(pts, np.float64).reshape(-1, 2)
        out = np.full_like(p, np.nan)
        for i, q in enumerate(self.quads):
            r = cv2.perspectiveTransform(p[None], self.Hs[i])[0]
            # intervalo semiabierto [y_i, y_i+1) como en strip_of_row (la última franja, cerrada)
            upper = (r[:, 1] <= self.ys[i + 1] + 1e-6) if i == self.n - 1 else (r[:, 1] < self.ys[i + 1] - 1e-6)
            lower = r[:, 1] >= self.ys[i] - 1e-6
            inside = lower & upper & np.isnan(out[:, 0])
            out[inside] = r[inside]
        return out

    # --- imágenes -----------------------------------------------------------
    def maps(self):
        """mapx, mapy (rect -> imagen) para cv2.remap."""
        if getattr(self, "_maps", None) is None:
            xs, ys = np.meshgrid(np.arange(self.W) + 0.5, np.arange(self.H) + 0.5)
            pts = self.rect_to_img(np.stack([xs.ravel(), ys.ravel()], 1))
            self._maps = (pts[:, 0].reshape(self.H, self.W).astype(np.float32) - 0.5,
                          pts[:, 1].reshape(self.H, self.W).astype(np.float32) - 0.5)
        return self._maps

    def rectify(self, img: np.ndarray, interp=cv2.INTER_LINEAR) -> np.ndarray:
        mx, my = self.maps()
        return cv2.remap(img, mx, my, interp, borderMode=cv2.BORDER_REPLICATE)

    def unrectify(self, rect: np.ndarray, out_shape, interp=cv2.INTER_LINEAR):
        """Proyecta una imagen del espacio rectificado sobre la foto (H_i⁻¹ por franja).

        Devuelve (imagen proyectada, máscara de validez).
        """
        h, w = out_shape[:2]
        out = np.zeros((h, w) + rect.shape[2:], rect.dtype)
        valid = np.zeros((h, w), np.uint8)
        for i in range(self.n):
            warped = cv2.warpPerspective(rect, self.Hinvs[i], (w, h), flags=interp,
                                         borderMode=cv2.BORDER_REPLICATE)
            m = np.zeros((h, w), np.uint8)
            cv2.fillConvexPoly(m, np.round(self.quads[i]).astype(np.int32), 1)
            m &= (valid == 0)
            out[m > 0] = warped[m > 0]
            valid |= m
        return out, valid.astype(bool)

    def to_json(self) -> dict:
        return {
            "rect_size": [self.W, self.H],
            "quad_px": np.round(self.outer_quad, 2).tolist(),
            "H": self.H_global.tolist(),
            "H_inv": self.Hinv_global.tolist(),
            "strips": [{"y_rect": [float(self.ys[i]), float(self.ys[i + 1])],
                        "quad_px": np.round(self.quads[i], 2).tolist(),
                        "H": self.Hs[i].tolist()} for i in range(self.n)],
        }

    @classmethod
    def from_json(cls, d: dict):
        left = [s["quad_px"][0] for s in d["strips"]] + [d["strips"][-1]["quad_px"][3]]
        right = [s["quad_px"][1] for s in d["strips"]] + [d["strips"][-1]["quad_px"][2]]
        return cls(np.array(left), np.array(right), *d["rect_size"])
