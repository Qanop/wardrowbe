"""Tags that the item's own description contradicts."""

import pytest

from app.models.item import ClothingItem, TaggedBy
from app.services.item_words import seen_colors, seen_pattern


def _item(color, description, colors=(), **change):
    return ClothingItem(
        type="hoodie",
        primary_color=color,
        colors=[color, *colors],
        ai_description=description,
        **change,
    )


@pytest.mark.parametrize(
    ("item", "colors"),
    [
        (_item("gray", "This navy blue hooded sweatshirt has a drawstring."), ["navy"]),
        (_item("gray", "These tan, slim-fit trousers have a button."), ["tan"]),
        (_item("gray", "This gray hoodie has blue cuffs.", ["blue"]), ["gray", "blue"]),
        (_item("black", "This dark gray polo has a collar."), ["black"]),
        # That may be the colour of a detail, so the photo decides.
        (_item("black", "These low sneakers have a padded collar and white soles."), []),
        (_item("gray", "Ein Pullover mit Kapuze."), ["gray"]),
        (_item("gray", None), ["gray"]),
        (_item("gray", "This navy blue hoodie.", tagged_by=TaggedBy.manual), ["gray"]),
        (ClothingItem(type="hoodie"), []),
    ],
)
def test_seen_colors(item, colors):
    assert seen_colors(item) == colors


@pytest.mark.parametrize(
    ("pattern", "description", "change", "seen"),
    [
        ("striped", "This dark gray polo shirt has a classic collar.", {}, None),
        ("striped", "This polo has thin white stripes.", {}, "striped"),
        ("plaid", "This checked flannel shirt is warm.", {}, "plaid"),
        ("striped", "Ein dunkelgraues Poloshirt.", {}, "striped"),
        ("striped", None, {}, "striped"),
        ("striped", "This polo is plain.", {"tagged_by": TaggedBy.manual}, "striped"),
        ("solid", "This polo has stripes.", {}, None),
        (None, "This polo.", {}, None),
    ],
)
def test_seen_pattern(pattern, description, change, seen):
    item = ClothingItem(type="polo", pattern=pattern, ai_description=description, **change)
    assert seen_pattern(item) == seen
