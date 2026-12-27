"""Whole new styles the user could try, made of clothes they do not own.

A look is picked at random from a fixed set of styles, so it needs no AI: the weather, the user's
colours and the rules of the outfit mirror decide what may be picked. The picture shows whether the
style suits them.
"""

import random
from collections.abc import Collection
from dataclasses import dataclass, field
from itertools import product
from typing import Literal

from app.models.item import ClothingItem
from app.services.color_season import NEAR_FACE_ROLES, ColorSeason
from app.services.outfit_mirror import WornGarment, review_outfit
from app.utils.garment_vocabulary import ITEM_ROLE, normalize_color

LOOKS_A_DAY = 3
# One look a day is no style of the list but a mix of pieces from several.
SURPRISE = "surprise"
SURPRISE_TRIES = 40
COLD_BELOW = 12
WARM_FROM = 22
# From behind or sitting, too little of the clothes can be seen.
NEW_LOOK_POSES = ("photo", "pocket", "hips", "walking")
# Styles with a dress or a skirt are only for users who wear such things.
DRESSY = frozenset({"dress", "skirt", "blouse", "heels", "camisole"})

Weather = Literal["cold", "mild", "warm"]


@dataclass(frozen=True)
class Piece:
    """What to buy, in words of the garment vocabulary, and how the picture is asked for it."""

    type: str
    words: str
    colors: tuple[str, ...]
    subtype: str | None = None
    pattern: str = "solid"


@dataclass(frozen=True)
class Style:
    weather: frozenset[Weather]
    pieces: tuple[Piece, ...]
    dressy: bool = False


@dataclass(frozen=True)
class NewPiece:
    type: str
    color: str
    words: str
    subtype: str | None = None
    pattern: str = "solid"

    def stored(self) -> dict:
        return {
            "type": self.type,
            "subtype": self.subtype,
            "color": self.color,
            "pattern": self.pattern,
            "words": self.words,
        }


@dataclass(frozen=True)
class NewLook:
    style: str
    pieces: list[NewPiece] = field(default_factory=list)
    pose: str = "photo"


def _style(weather: str, *pieces: Piece, dressy: bool = False) -> Style:
    return Style(frozenset(weather.split()), pieces, dressy)


STYLES: dict[str, Style] = {
    "quietLuxury": _style(
        "cold mild",
        Piece("sweater", "fine {color} cashmere crewneck sweater", ("cream", "navy", "beige", "gray"), "crewneck"),
        Piece("pants", "pleated {color} wool trousers", ("beige", "gray", "navy"), "trousers"),
        Piece("shoes", "{color} suede loafers", ("brown", "tan"), "loafers"),
        Piece("belt", "slim {color} leather belt", ("brown",)),
    ),
    "streetwear": _style(
        "cold mild",
        Piece("hoodie", "heavy oversized {color} hoodie", ("gray", "black", "cream", "olive")),
        Piece("pants", "loose {color} cargo trousers", ("black", "olive", "beige"), "cargo"),
        Piece("sneakers", "chunky {color} sneakers", ("white", "black"), "chunky"),
        Piece("hat", "plain {color} beanie", ("black", "gray", "navy")),
    ),
    "workwear": _style(
        "cold mild",
        Piece("jacket", "boxy {color} canvas chore jacket", ("navy", "olive", "brown", "tan")),
        Piece("t-shirt", "heavy plain {color} t-shirt", ("white", "gray", "cream")),
        Piece("jeans", "straight {color} raw denim jeans", ("navy", "blue")),
        Piece("boots", "{color} leather lace-up work boots", ("brown", "tan"), "ankle"),
    ),
    "cityMinimal": _style(
        "cold",
        Piece("coat", "long single-breasted {color} wool coat", ("tan", "gray", "black", "navy")),
        Piece("sweater", "thin {color} turtleneck sweater", ("black", "cream", "gray"), "turtleneck"),
        Piece("pants", "tapered {color} wool trousers", ("gray", "black", "navy"), "trousers"),
        Piece("boots", "{color} leather chelsea boots", ("black", "brown"), "chelsea"),
    ),
    "scandinavian": _style(
        "cold mild",
        Piece("coat", "oversized {color} wool overcoat", ("gray", "beige", "navy")),
        Piece("sweatshirt", "plain {color} heavyweight sweatshirt", ("light-blue", "cream", "gray", "green")),
        Piece("pants", "wide {color} trousers", ("black", "cream", "navy"), "trousers"),
        Piece("sneakers", "clean {color} leather low-top sneakers", ("white",), "low-top"),
    ),
    "retroSport": _style(
        "mild",
        Piece("jacket", "retro {color} zip track jacket with white side stripes", ("navy", "green", "burgundy", "blue")),
        Piece("t-shirt", "plain {color} t-shirt", ("white", "cream")),
        Piece("pants", "straight {color} trousers", ("beige", "navy", "gray"), "trousers"),
        Piece("sneakers", "slim retro {color} suede sneakers", ("white", "tan"), "low-top"),
    ),
    "rock": _style(
        "cold mild",
        Piece("jacket", "fitted {color} leather biker jacket", ("black", "brown")),
        Piece("t-shirt", "washed {color} t-shirt", ("gray", "white", "black")),
        Piece("jeans", "slim {color} jeans", ("black", "gray")),
        Piece("boots", "{color} leather chelsea boots", ("black",), "chelsea"),
    ),
    "preppy": _style(
        "cold mild",
        Piece("shirt", "{color} oxford button-down shirt", ("light-blue", "white", "pink"), "oxford"),
        Piece("cardigan", "chunky {color} knit cardigan", ("navy", "burgundy", "cream", "green")),
        Piece("pants", "slim {color} chinos", ("beige", "navy", "olive"), "chinos"),
        Piece("shoes", "{color} leather penny loafers", ("brown", "burgundy"), "loafers"),
    ),
    "softTailoring": _style(
        "mild warm",
        Piece("blazer", "relaxed unstructured {color} blazer", ("navy", "beige", "olive", "gray")),
        Piece("t-shirt", "fine-knit {color} t-shirt", ("white", "cream", "navy")),
        Piece("pants", "relaxed {color} pleated trousers", ("beige", "navy", "gray"), "trousers"),
        Piece("sneakers", "minimal {color} leather sneakers", ("white",), "low-top"),
    ),
    "outdoor": _style(
        "cold",
        Piece("jacket", "matte {color} puffer jacket", ("orange", "black", "olive", "blue"), "puffer"),
        Piece("sweatshirt", "{color} fleece sweatshirt", ("cream", "gray", "beige")),
        Piece("pants", "technical {color} hiking trousers", ("black", "gray", "olive")),
        Piece("boots", "{color} hiking boots", ("brown", "black"), "ankle"),
    ),
    "western": _style(
        "cold mild",
        Piece("jacket", "{color} suede trucker jacket", ("tan", "brown"), "trucker"),
        Piece("shirt", "{color} denim western shirt with pearl snap buttons", ("light-blue", "navy"), "button-down"),
        Piece("jeans", "bootcut {color} jeans", ("navy", "black", "gray")),
        Piece("boots", "{color} leather cowboy boots", ("brown", "black"), "ankle"),
    ),
    "darkAcademia": _style(
        "cold mild",
        Piece("blazer", "{color} tweed blazer", ("brown", "gray", "olive")),
        Piece("sweater", "fine {color} turtleneck sweater", ("burgundy", "cream", "black", "green"), "turtleneck"),
        Piece("pants", "high-waisted {color} wool trousers", ("brown", "gray", "beige"), "trousers"),
        Piece("shoes", "{color} leather brogues", ("brown", "burgundy"), "oxfords"),
    ),
    "seventies": _style(
        "cold mild",
        Piece("jacket", "{color} corduroy jacket with a wide collar", ("tan", "brown", "orange", "burgundy")),
        Piece("polo", "fitted {color} knitted polo shirt with a long collar", ("cream", "orange", "yellow", "brown")),
        Piece("pants", "flared {color} trousers", ("brown", "beige", "navy"), "trousers"),
        Piece("boots", "{color} suede chelsea boots", ("tan", "brown"), "chelsea"),
    ),
    "techwear": _style(
        "cold mild",
        Piece("jacket", "{color} waterproof hooded shell jacket with taped zips", ("black", "gray", "olive")),
        Piece("sweatshirt", "plain {color} technical sweatshirt", ("black", "gray", "white")),
        Piece("pants", "tapered {color} technical cargo trousers", ("black", "gray"), "cargo"),
        Piece("sneakers", "{color} trail running sneakers", ("black", "orange", "white")),
    ),
    "colorPop": _style(
        "mild warm",
        Piece("shirt", "loose bright {color} shirt, worn open", ("yellow", "orange", "pink", "green", "blue", "red")),
        Piece("t-shirt", "plain {color} t-shirt", ("white",)),
        Piece("pants", "wide {color} trousers", ("white", "beige", "navy"), "trousers"),
        Piece("sneakers", "{color} leather sneakers", ("white",), "low-top"),
    ),
    "riviera": _style(
        "mild warm",
        Piece("polo", "knitted {color} polo shirt with an open collar", ("cream", "navy", "green", "light-blue")),
        Piece("pants", "straight {color} linen trousers", ("white", "beige", "navy"), "trousers"),
        Piece("shoes", "{color} suede loafers", ("tan", "brown"), "loafers"),
        Piece("watch", "{color} wristwatch on the left wrist", ("silver", "gold")),
    ),
    "sailor": _style(
        "mild warm",
        Piece("t-shirt", "{color} t-shirt with thin horizontal navy stripes and long sleeves", ("white",), None, "striped"),
        Piece("jeans", "straight ankle-length {color} jeans", ("white", "blue")),
        Piece("sneakers", "{color} canvas sneakers", ("white", "navy"), "low-top"),
    ),
    "resort": _style(
        "warm",
        Piece("shirt", "loose {color} short-sleeved camp-collar shirt with a tropical leaf print", ("green", "navy", "orange", "pink"), "camp-collar", "floral"),
        Piece("shorts", "pleated knee-length {color} linen shorts", ("beige", "white", "navy")),
        Piece("sandals", "{color} leather sandals", ("brown", "tan")),
    ),
    "cityShorts": _style(
        "warm",
        Piece("t-shirt", "boxy oversized {color} t-shirt", ("black", "white", "light-blue", "burgundy")),
        Piece("shorts", "wide knee-length {color} shorts", ("gray", "black", "olive", "beige")),
        Piece("sneakers", "{color} high-top sneakers", ("white", "black"), "high-top"),
    ),
    "summerDress": _style(
        "warm",
        Piece("dress", "flowing {color} midi dress with short sleeves", ("white", "green", "light-blue", "red"), "midi"),
        Piece("sandals", "flat {color} leather sandals", ("tan", "brown")),
        Piece("bag", "small woven {color} bag carried on one shoulder", ("tan", "beige")),
        dressy=True,
    ),
    "skirtAndKnit": _style(
        "cold mild",
        Piece("sweater", "chunky {color} knit sweater, tucked in at the front", ("cream", "burgundy", "green", "gray"), "pullover"),
        Piece("skirt", "pleated {color} midi skirt", ("beige", "black", "navy"), "midi"),
        Piece("boots", "{color} leather knee-high boots", ("black", "brown"), "knee-high"),
        dressy=True,
    ),
}  # fmt: skip


def weather_for(temperature: float | None, season: str) -> Weather:
    if temperature is None:
        return {"winter": "cold", "summer": "warm"}.get(season, "mild")
    if temperature < COLD_BELOW:
        return "cold"
    return "warm" if temperature >= WARM_FROM else "mild"


@dataclass(frozen=True)
class Taste:
    """What the user owns and which colours are theirs."""

    owned: frozenset[tuple[str, str | None]] = frozenset()
    dressy: bool = False
    avoid: frozenset[str] = frozenset()
    favorites: frozenset[str] = frozenset()
    season: ColorSeason | None = None

    @classmethod
    def of(
        cls,
        items: Collection[ClothingItem],
        avoid: Collection[str] = (),
        favorites: Collection[str] = (),
        season: ColorSeason | None = None,
    ) -> "Taste":
        return cls(
            frozenset((i.type, normalize_color(i.primary_color or "")) for i in items),
            any(i.type in DRESSY for i in items),
            frozenset(avoid),
            frozenset(favorites),
            season,
        )

    def colors(self, piece: Piece) -> list[str]:
        """The colours this piece may have, new ones only when there are any."""
        near_face = ITEM_ROLE[piece.type] in NEAR_FACE_ROLES
        suited = [
            color
            for color in piece.colors
            if color not in self.avoid
            and not (near_face and self.season and self.season.match(color) == "avoid")
        ]
        return [c for c in suited if (piece.type, c) not in self.owned] or suited

    def likes(self, piece: Piece, color: str) -> bool:
        best = self.season is not None and self.season.match(color) == "best"
        return color in self.favorites or (best and ITEM_ROLE[piece.type] in NEAR_FACE_ROLES)


def _goes_together(pieces: Collection[Piece], colors: Collection[str]) -> bool:
    """Whether the outfit mirror finds nothing wrong with it."""
    garments = [
        WornGarment(piece.type, color, piece.pattern)
        for piece, color in zip(pieces, colors, strict=True)
    ]
    return not any(finding.tone == "improve" for finding in review_outfit(garments, []))


def _colorings(style: Style, taste: Taste) -> list[tuple[str, ...]]:
    """Colours for all the pieces in which they go together."""
    return [
        colors
        for colors in product(*(taste.colors(piece) for piece in style.pieces))
        if _goes_together(style.pieces, colors)
    ]


def _look(name: str, pieces: Collection[Piece], colors: Collection[str], rng: random.Random):
    return NewLook(
        name,
        [
            NewPiece(
                piece.type,
                color,
                piece.words.format(color=color.replace("-", " ")),
                piece.subtype,
                piece.pattern,
            )
            for piece, color in zip(pieces, colors, strict=True)
        ],
        rng.choice(NEW_LOOK_POSES),
    )


def _surprise(names: list[str], taste: Taste, rng: random.Random) -> NewLook | None:
    """One style with its pieces swapped for the same kind from other styles, in random colours."""
    by_role: dict[str, list[Piece]] = {}
    for name in names:
        for piece in STYLES[name].pieces:
            by_role.setdefault(ITEM_ROLE[piece.type], []).append(piece)
    for _ in range(SURPRISE_TRIES):
        outline = STYLES[rng.choice(names)].pieces
        pieces = [rng.choice(by_role[ITEM_ROLE[piece.type]]) for piece in outline]
        choices = [taste.colors(piece) for piece in pieces]
        # Mostly one style again is no surprise.
        worn = {piece.words for piece in pieces}
        if any(len(worn & {p.words for p in STYLES[name].pieces}) > 2 for name in names):
            continue
        if not all(choices) or len({piece.type for piece in pieces}) < len(pieces):
            continue
        colors = [rng.choice(choice) for choice in choices]
        if _goes_together(pieces, colors):
            return _look(SURPRISE, pieces, colors, rng)
    return None


def _design(name: str, colorings: list[tuple[str, ...]], taste: Taste, rng: random.Random):
    pieces = STYLES[name].pieces
    weights = [
        1 + 2 * sum(taste.likes(p, c) for p, c in zip(pieces, colors, strict=True))
        for colors in colorings
    ]
    colors = rng.choices(colorings, weights)[0]
    return _look(name, pieces, colors, rng)


def design_looks(
    weather: Weather,
    taste: Taste,
    recent: Collection[str] = (),
    rng: random.Random | None = None,
    count: int = LOOKS_A_DAY,
) -> list[NewLook]:
    """`count` looks: a surprise, and the rest each in another style. `recent` are styles shown before, newest first."""
    rng = rng or random.Random()
    possible = {
        name: colorings
        for name, style in STYLES.items()
        if weather in style.weather
        and (taste.dressy or not style.dressy)
        and (colorings := _colorings(style, taste))
    }
    names = list(possible)
    rng.shuffle(names)
    # What was not shown lately comes first, then what was shown longest ago.
    order = {name: -position for position, name in reversed(list(enumerate(recent)))}
    names.sort(key=lambda name: order.get(name, -len(recent) - 1))
    surprise = _surprise(names, taste, rng) if names else None
    looks = [surprise] if surprise else []
    styles = names[: count - len(looks)]
    return [_design(name, possible[name], taste, rng) for name in styles] + looks


def _bought(piece: dict) -> str:
    pair = ITEM_ROLE[piece["type"]] == "footwear" or piece["type"] in ("pants", "jeans", "shorts")
    article = "an" if piece["words"][0] in "aeiou" else "a"
    return f"{'a pair of' if pair else article} {piece['words']}"


def new_look_prompt(pieces: list[dict], posed: str | None) -> str:
    """What the picture model is asked for. It gets the user's photo and no picture of the clothes."""
    pose = f"New pose: {posed}. " if posed else ""
    kept = "full body shape and size" if posed else "full body shape and size, pose"
    return (
        "Change all the clothes of the person in the picture into a new outfit. They now wear: "
        f"{'; '.join(map(_bought, pieces))}. None of the clothes and shoes from before are left. "
        "The new clothes fit well and are worn naturally. Do not add anything else that is not "
        f"listed. No price tag, no logo, no text. {pose}Keep the face, hair, skin, {kept} and "
        "background exactly as they are. Realistic photo."
    )
