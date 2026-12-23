"""JSON schemas for the model's answers, sent as `response_format`.

A server that supports them cannot answer in another shape, which is where small models fail most:
a missing bracket, a list instead of an object, or a list that never ends.

Garment types and colours stay open. The parsers know colour aliases and drop unknown types, while
a closed list would turn a piece the app has no type for into a wrong one.
"""

from collections.abc import Iterable

from app.utils.garment_vocabulary import (
    FITS,
    FORMALITY,
    MATERIALS,
    PATTERNS,
    SEASONS,
    STYLES,
)

MAX_OUTFIT_PIECES = 10
_TEXT = {"type": "string"}


def _object(**properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _list_of(entry: dict, most: int, least: int = 0) -> dict:
    return {"type": "array", "items": entry, "minItems": least, "maxItems": most}


def _one_of(values: Iterable[str]) -> dict:
    return {"type": "string", "enum": list(values)}


def _maybe(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


def _garments(most: int) -> dict:
    # The prompts ask for null where the photo does not show it, unlike for the tags of one piece.
    garment = _object(
        type=_TEXT,
        color=_maybe(_TEXT),
        pattern=_maybe(_one_of(PATTERNS)),
        formality=_maybe(_one_of(FORMALITY)),
        fit=_maybe(_one_of(FITS)),
    )
    return _list_of(garment, most)


OUTFIT = _object(
    items=_list_of({"type": "integer"}, MAX_OUTFIT_PIECES, 1),
    headline=_TEXT,
    highlights=_list_of(_TEXT, 3, 1),
    styling_tip=_TEXT,
)
OUTFITS = _object(outfits=_list_of(OUTFIT, 3, 1))
TAGS = _object(
    type=_TEXT,
    subtype=_maybe(_TEXT),
    primary_color=_TEXT,
    colors=_list_of(_TEXT, 5),
    pattern=_one_of(PATTERNS),
    material=_maybe(_one_of(MATERIALS)),
    formality=_one_of(FORMALITY),
    style=_list_of(_one_of(STYLES), 2),
    season=_list_of(_one_of(SEASONS), len(SEASONS)),
    fit=_maybe(_one_of(FITS)),
)
LOOK = _object(garments=_garments(10))
MIRROR = _object(garments=_garments(10), comment=_maybe(_TEXT))


def pairings(count: int) -> dict:
    return _object(pairings=_list_of(OUTFIT, count, 1))


def response_format(schema: dict) -> dict:
    return {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}
