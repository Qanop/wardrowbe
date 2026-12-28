"""An ironed garment gets exactly the colour its owner picked, and nothing else changes."""

from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw

from app.services.color_match import match_color

BACKGROUND, LOGO = (240, 240, 242), (250, 250, 250)


def _picture(*stripes: tuple[int, int, int]) -> bytes:
    """A garment on a light background, with a small white logo and a bit of noise."""
    image = Image.new("RGB", (300, 400), BACKGROUND)
    draw = ImageDraw.Draw(image)
    height = 300 // len(stripes)
    for n, color in enumerate(stripes):
        draw.rectangle((60, 50 + n * height, 239, 49 + (n + 1) * height), fill=color)
    draw.rectangle((180, 90, 195, 105), fill=LOGO)
    noise = np.random.default_rng(1).integers(-3, 4, (400, 300, 1))
    pixels = np.clip(np.asarray(image).astype(int) + noise, 0, 255).astype(np.uint8)
    output = BytesIO()
    Image.fromarray(pixels).save(output, "PNG")
    return output.getvalue()


def _around(picture: bytes, x: int, y: int) -> np.ndarray:
    with Image.open(BytesIO(picture)) as image:
        return np.asarray(image.crop((x - 5, y - 5, x + 5, y + 5))).reshape(-1, 3).mean(0)


def _is(picture: bytes, x: int, y: int, color: tuple[int, int, int]) -> bool:
    return bool(np.abs(_around(picture, x, y) - color).max() <= 3)


def test_the_cloth_gets_the_colour_and_the_rest_stays():
    result = match_color(_picture((30, 30, 32)), "#2f4a36")
    assert _is(result, 120, 200, (0x2F, 0x4A, 0x36))
    assert _is(result, 188, 98, LOGO)
    assert _is(result, 20, 200, BACKGROUND)


def test_a_light_garment_does_not_take_the_background_along():
    result = match_color(_picture((214, 200, 172)), "#c9b28a")
    assert _is(result, 120, 200, (0xC9, 0xB2, 0x8A))
    assert _is(result, 20, 200, BACKGROUND)


def test_only_the_stripe_that_was_picked_changes():
    result = match_color(_picture((30, 45, 90), (170, 40, 40)), "#8c1f2b")
    assert _is(result, 120, 120, (30, 45, 90))
    assert _is(result, 120, 280, (0x8C, 0x1F, 0x2B))


def test_a_picture_without_a_garment_stays():
    empty = BytesIO()
    Image.new("RGB", (100, 100), "white").save(empty, "PNG")
    assert match_color(empty.getvalue(), "#2f4a36") == empty.getvalue()
