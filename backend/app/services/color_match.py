"""Gives a garment in a picture exactly the colour its owner picked.

The model that irons follows a colour code only roughly: in tests it missed by 12 to 22 (Lab
distance), and a difference of 2 can be seen. So the cloth is shifted the rest of the way here.
"""

from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

_TO_XYZ = np.array(
    [[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]
)
_WHITE = np.array([0.9505, 1.0, 1.089])
# Folds change how light a cloth is far more than its hue, so lightness counts for less.
_LIGHTNESS = 1 / 3
# Up to here a pixel is surely the same cloth, and from there on surely something else.
_SAME, _OTHER = 10.0, 20.0
# Smaller areas are labels, buttons or prints.
_MIN_SHARE = 0.1
_MAX_CLOTHS = 4
_BACKGROUND_TOLERANCE = 24
_LIGHT, _TINTED = 60.0, 6.0


def _to_lab(rgb: np.ndarray) -> np.ndarray:
    c = rgb.astype(np.float32) / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ _TO_XYZ.T / _WHITE
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    x, y, z = f[..., 0], f[..., 1], f[..., 2]
    return np.stack([116 * y - 16, 500 * (x - y), 200 * (y - z)], -1)


def _to_rgb(lab: np.ndarray) -> np.ndarray:
    y = (lab[..., 0] + 16) / 116
    f = np.stack([y + lab[..., 1] / 500, y, y - lab[..., 2] / 200], -1)
    xyz = np.where(f > 0.206893, f**3, (f - 16 / 116) / 7.787) * _WHITE
    c = np.clip(xyz @ np.linalg.inv(_TO_XYZ).T, 0, 1)
    c = np.where(c > 0.0031308, 1.055 * c ** (1 / 2.4) - 0.055, 12.92 * c)
    return np.round(np.clip(c, 0, 1) * 255).astype(np.uint8)


def _distance(lab: np.ndarray, color: np.ndarray) -> np.ndarray:
    return np.linalg.norm((lab - color) * [_LIGHTNESS, 1, 1], axis=-1)


def _garment(image: Image.Image) -> np.ndarray:
    """What lies in the middle and is not connected to the edge by the colour of the background."""
    background, inside = (255, 0, 255), (0, 255, 255)
    filled = image.filter(ImageFilter.GaussianBlur(1))
    w, h = image.size
    step = max(w // 16, 1)
    # From many places, because the light is not the same everywhere on the background.
    edge = [(x, y) for y in (0, h - 1) for x in range(0, w, step)]
    edge += [(x, y) for x in (0, w - 1) for y in range(0, h, step)]
    for spot in edge:
        if filled.getpixel(spot) != background:
            ImageDraw.floodfill(filled, spot, background, thresh=_BACKGROUND_TOLERANCE)
    found = np.any(np.asarray(filled) != background, axis=-1)
    # Without the specks that are left of the background.
    mask = Image.fromarray((found * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(5))
    mask = mask.convert("RGB")
    for x, y in ((w // 2, h // 2), (w // 2, h // 3), (w // 3, h // 2), (2 * w // 3, h // 2)):
        if mask.getpixel((x, y)) == (255, 255, 255):
            ImageDraw.floodfill(mask, (x, y), inside)
    whole = np.all(np.asarray(mask) == inside, axis=-1)
    grown = Image.fromarray((whole * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(7))
    return found & (np.asarray(grown) > 0)


def _cloths(lab: np.ndarray) -> list[np.ndarray]:
    """The colours that cover a good part of the garment, the largest first."""
    found: list[np.ndarray] = []
    left, total = lab, len(lab)
    while len(found) < _MAX_CLOTHS and len(left) >= max(total * _MIN_SHARE, 1):
        cells, counts = np.unique(np.round(left / [12, 6, 6]), axis=0, return_counts=True)
        color = cells[counts.argmax()] * [12, 6, 6]
        for _ in range(2):
            near = _distance(left, color) < _SAME
            if not near.any():
                return found
            color = np.median(left[near], axis=0)
        near = _distance(left, color) < _SAME
        if near.sum() >= total * _MIN_SHARE:
            found.append(color)
        left = left[~near] if near.any() else left[:0]
    return found


def _not_shadow(lab: np.ndarray, garment: np.ndarray, cloth: np.ndarray) -> np.ndarray | float:
    """0 for the shadow a light garment throws. It is as light as the cloth but has the hue of the
    background. Without that difference in hue there is no telling, and all of it counts as cloth.
    """
    background = np.median(lab[~garment], axis=0) if not garment.all() else cloth
    way = (cloth - background)[1:]
    if cloth[0] < _LIGHT or np.linalg.norm(way) < _TINTED:
        return 1.0
    along = (lab[..., 1:] - background[1:]) @ way / (way @ way)
    return np.clip((along - 0.3) / 0.4, 0, 1)


def match_color(picture: bytes, color: str) -> bytes:
    """The picture with the cloth that comes closest to `color` (#rrggbb) in exactly that colour."""
    with Image.open(BytesIO(picture)) as opened:
        image = opened.convert("RGB")
    target = _to_lab(np.array([int(color[i : i + 2], 16) for i in (1, 3, 5)]))
    lab = _to_lab(np.asarray(image))
    garment = _garment(image)
    cloths = _cloths(lab[garment])
    if not cloths:
        return picture
    # Of a striped shirt, the stripe that was picked.
    cloth = min(cloths, key=lambda c: float(np.linalg.norm(c - target)))
    share = np.clip((_OTHER - _distance(lab, cloth)) / (_OTHER - _SAME), 0, 1) * garment
    share = share * _not_shadow(lab, garment, cloth)
    soft = Image.fromarray((share * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1))
    lab += (np.asarray(soft, np.float32) / 255)[..., None] * (target - cloth)
    output = BytesIO()
    Image.fromarray(_to_rgb(lab)).save(output, "PNG")
    return output.getvalue()
