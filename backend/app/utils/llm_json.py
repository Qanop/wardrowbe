"""Reads JSON out of a model's reply, which may wrap it in prose or code fences."""

import json
import re

_JSON_OPENER = re.compile(r"[\[{]")


def json_values(text: str) -> list[object]:
    """Every JSON object or array in the text, in order; the whole text when it is JSON itself."""
    try:
        return [json.loads(text.strip())]
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    values: list[object] = []
    position = 0
    while match := _JSON_OPENER.search(text, position):
        try:
            value, position = decoder.raw_decode(text, match.start())
        except json.JSONDecodeError:
            position = match.start() + 1
            continue
        values.append(value)
    return values
