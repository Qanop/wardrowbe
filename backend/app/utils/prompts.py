import json
import logging
import re
from collections.abc import Iterable, Mapping
from itertools import islice
from pathlib import Path
from uuid import UUID

from app.models.item import ClothingItem
from app.utils.garment_vocabulary import ITEM_ROLE

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"
PAIRS_WELL_WITH = "pairs well with:"


def load_prompt(name: str) -> str:
    prompt_path = PROMPTS_DIR / f"{name}.txt"
    if not prompt_path.exists():
        raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
    return prompt_path.read_text().strip()


def _json(value: object) -> object:
    while isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return value
    return value


def _decoded(value: object) -> object:
    value = _json(value)
    while isinstance(value, list) and len(value) == 1:
        value = _json(value[0])
    return value


# Prompts label items as "[12] description", and some models echo the label (or the whole line)
# back as [12], "[12]" or "[12] description". The partner labels a line lists are not picks.
def _numbers_named(text: str) -> list[str]:
    if re.fullmatch(r"[\d\s,]*", text):
        return re.findall(r"\d+", text)
    text = re.sub(rf"{re.escape(PAIRS_WELL_WITH)}(\s*\[\s*\d+\s*\]\s*,?)+", "", text)
    if not re.match(r"\s*\[\s*\d+\s*\]", text):
        return []
    return re.findall(r"\[\s*(\d+)\s*\]", text)


def _item_number(value: object) -> int | None:
    value = _decoded(value)
    if isinstance(value, str):
        named = _numbers_named(value)
        value = named[0] if len(named) == 1 else value
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return None


def _names_several_items(entry: object) -> bool:
    if isinstance(entry, list):
        return len(entry) > 1
    return isinstance(entry, str) and len(_numbers_named(entry)) > 1


# An entry naming several items is a separate look or a run-on line, so no outfit is built from
# the answer; a prose answer is not read either, because one line would leave the rest behind.
def _entries(numbers: object) -> list[object] | None:
    numbers = _json(numbers)
    if isinstance(numbers, int | float):
        numbers = [numbers]
    if not isinstance(numbers, list):
        return None
    if len(numbers) == 1 and isinstance(inner := _decoded(numbers[0]), list):
        numbers = inner
    entries = [_decoded(entry) for entry in numbers]
    if any(_names_several_items(entry) for entry in entries):
        return None
    return entries


def picked_item_ids(numbers: object, number_map: dict[int, UUID]) -> list[UUID]:
    entries = _entries(numbers)
    if entries is None:
        logger.warning(f"AI returned items that are not one list of item numbers: {numbers!r}")
        entries = []
    picked: list[UUID] = []
    for num in entries:
        num_int = _item_number(num)
        if num_int is None:
            logger.warning(f"AI returned non-numeric item: {num}")
        elif num_int not in number_map:
            logger.warning(f"AI selected invalid item number: {num}")
        elif number_map[num_int] not in picked:
            picked.append(number_map[num_int])
    return picked


def closing_instructions(language: str, style_rules: str | None, note: str | None = None) -> str:
    """The user's language and wishes, for the very end of a prompt.

    A small model ignored the language in the rules and in the answer format, and followed it
    here every time.
    """
    lines = [f"Write every headline, highlight and styling_tip in {language}."]
    if style_rules:
        lines.append(
            "EVERY outfit MUST follow the user's own rules when the available items allow it: "
            f"{style_rules}"
        )
    if note:
        lines.append(f"For this request the user asks: {note}")
    return "\n\n" + "\n".join(lines)


# Small models take the first items they read, so a flat list ranked by fit gives them three
# coats. Under headings they pick one from each group. The order is the order of dressing.
ROLE_HEADINGS = {
    "base_top": "TOPS",
    "bottom": "BOTTOMS",
    "full_body": "ONE-PIECES (instead of a top and a bottom)",
    "suit": "SUITS (instead of a bottom)",
    "footwear": "FOOTWEAR",
    "mid_layer": "MID LAYERS",
    "outer_layer": "OUTERWEAR",
    "legwear": "LEGWEAR",
    "socks": "SOCKS",
    "neckwear": "NECKWEAR",
    "accessory": "ACCESSORIES",
}
OTHER_HEADING = "OTHER"
# Kept in the prompt, because the user may ask for one of them in a note.
POOR_FIT_HEADING = "POOR FIT FOR TODAY (only when the user asks for it)"
# For an outfit that already has a top. As plain TOPS, a small model picks one of these first and
# then forgets the shoes.
SECOND_TOP_HEADING = "SECOND TOP (optional)"
_HEADING_ORDER = [*ROLE_HEADINGS.values(), SECOND_TOP_HEADING, OTHER_HEADING, POOR_FIT_HEADING]


def group_by_role(
    items: Iterable[ClothingItem], special: Mapping[UUID, str] | None = None
) -> dict[str, list[ClothingItem]]:
    """Items under the heading they get in an outfit prompt, in the order they came in.

    `special` gives single items another heading than the one of their role.
    """
    special = special or {}
    groups: dict[str, list[ClothingItem]] = {heading: [] for heading in _HEADING_ORDER}
    for item in items:
        role = ITEM_ROLE.get((item.type or "").lower())
        heading = ROLE_HEADINGS.get(role, OTHER_HEADING)
        groups[special.get(item.id, heading)].append(item)
    return {heading: group for heading, group in groups.items() if group}


def render_groups(groups: dict[str, list[ClothingItem]], lines: Iterable[str]) -> str:
    """`lines` holds one line per item, in the order of the groups."""
    remaining = iter(lines)
    return "\n\n".join(
        "\n".join([f"{heading}:", *islice(remaining, len(group))])
        for heading, group in groups.items()
    )
