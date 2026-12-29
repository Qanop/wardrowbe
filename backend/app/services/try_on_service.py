import logging
import math
import re
from collections.abc import Collection
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID, uuid4

from arq import ArqRedis
from PIL import Image, ImageOps
from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inspo import InspoLook
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem
from app.models.preference import UserPreference
from app.models.try_on import NewLook, ShopTryOn, TryOnPhoto, TryOnPicture
from app.services.comfyui import PictureServer, picture_server
from app.services.improve import WEARS, idea_words, improve
from app.services.item_words import seen_colors, seen_pattern
from app.utils.garment_vocabulary import ITEM_ROLE, LAYERABLE_TOP_TYPES
from app.workers.queues import TAGGING_QUEUE

logger = logging.getLogger(__name__)

BOARD_PIXELS = 1024
BOARD_GAP = 16

# The one fact taken from the description, in every language the app writes it in. Without it,
# short sleeves came out long. The rest is left out: a wrong "wide leg" made slim trousers wide.
SLEEVES = {
    "short sleeves": r"short[- ]sleeve|kurzärm|kurzarm|kurze[nr]? ärmel|manches courtes"
    r"|maniche corte|半袖|반팔|반소매|짧은 소매|短袖",
    "long sleeves": r"long[- ]sleeve|langärm|langarm|lange[nr]? ärmel|manches longues"
    r"|maniche lunghe|長袖|긴팔|긴소매|긴 소매|长袖",
    "no sleeves": r"sleeveless|ärmellos|sans manches|senza maniche|smanicat|袖なし|ノースリーブ"
    r"|민소매|无袖|無袖",
}

# In words, because a picture of a dummy in the pose changed nothing in the result.
POSES = {
    "photo": None,
    "pocket": "standing relaxed in a three-quarter view, one hand in the trouser pocket",
    "hips": "standing with both hands on the hips",
    "walking": "walking towards the camera, taking a small step",
    "sitting": "sitting on a simple wooden chair, knees together, hands resting on the thighs",
    "back": "standing with the back to the camera, seen from behind",
}


def described(item: ClothingItem, sleeves: bool = True) -> str:
    """For example "blue and white plaid flannel shirt with short sleeves"."""
    kind = item.type if item.type == "t-shirt" else item.type.replace("-", " ")
    subtype = (item.subtype or "").replace("-", " ")
    # "Chinos" and "loafers" stand alone, "midi" and "chelsea" do not.
    stands_alone = kind in subtype or (kind.endswith("s") and subtype.endswith("s"))
    if not stands_alone:
        subtype = f"{subtype} {kind}"
    color = " and ".join(seen_colors(item)).replace("-", " ")
    words = " ".join(word for word in (color, seen_pattern(item), subtype.strip()) if word)
    length = sleeve_length(item.ai_description) if sleeves else None
    return f"{words} with {length}" if length else words


def sleeve_length(description: str | None) -> str | None:
    found = [
        words
        for words, pattern in SLEEVES.items()
        if re.search(pattern, description or "", re.IGNORECASE)
    ]
    return found[0] if len(found) == 1 else None


def _has_long_sleeves(item: ClothingItem) -> bool:
    return sleeve_length(item.ai_description) == "long sleeves"


# Worn open, so that what is under them shows at the front.
OPEN_LAYERS = frozenset({"blazer", "jacket", "cardigan", "coat"})
# How to wear a layer that says itself where it goes.
OWN_LAYERING = frozenset({"shirtOpen", "sweaterShoulders"})
SHOWS_ARMS = frozenset({"vest", "poncho"})
# Without a collar, nothing of them is left to see under a closed layer.
COLLARLESS = frozenset({"t-shirt", "top", "tank-top", "camisole", "bodysuit"})


def _layer(item: ClothingItem) -> int | None:
    """How far out on the upper body the piece is worn, 0 next to the skin."""
    role = ITEM_ROLE.get(item.type)
    if role in ("base_top", "full_body"):
        return int(item.type in LAYERABLE_TOP_TYPES)
    return {"mid_layer": 2, "outer_layer": 3}.get(role)


def _layers(items: list[ClothingItem]) -> list[ClothingItem]:
    """The pieces on the upper body, from the inside out."""
    worn = [(layer, item) for item in items if (layer := _layer(item)) is not None]
    return [item for _, item in sorted(worn, key=lambda pair: pair[0])]


def _covers_arms(layer: ClothingItem) -> bool:
    short = sleeve_length(layer.ai_description) in ("short sleeves", "no sleeves")
    return layer.type not in SHOWS_ARMS and not short


def in_sight(items: list[ClothingItem], changes: dict | None = None) -> list[ClothingItem]:
    """The pieces to show the model. It drew the sleeves of a T-shirt on top of those of the
    sweater over it, whatever the words said, because it saw a photo of the whole T-shirt."""
    if (changes or {}).get("wear") in OWN_LAYERING:
        return items
    layers = _layers(items)
    hidden = {
        id(item)
        for depth, item in enumerate(layers)
        if item.type in COLLARLESS
        and any(over.type not in OPEN_LAYERS and _covers_arms(over) for over in layers[depth + 1 :])
    }
    return [item for item in items if id(item) not in hidden]


def _layering(layers: list[ClothingItem]) -> str:
    """Which piece goes over which. Without it, the short sleeves of a T-shirt cut off those of
    the blazer over it, and a hoodie and a polo became one garment."""
    sentences = []
    for under, over in zip(layers, layers[1:], strict=False):
        inner, outer = described(under, sleeves=False), described(over, sleeves=False)
        if over.type in OPEN_LAYERS:
            shows = f"worn open, so that the {inner} shows between its two front edges"
        elif over.type in SHOWS_ARMS:
            shows = "with its own cut"
        else:
            shows = f"and covers its body, so that of the {inner} only the neckline shows"
        sentences.append(f"The {outer} goes over the {inner}, {shows}.")
        if _covers_arms(over):
            sentences.append(
                f"The {outer} is one whole garment: its own long sleeves run in one piece from the "
                f"shoulders to the wrists and hide the sleeves of the {inner} completely."
            )
    return " ".join(sentences) + " " if sentences else ""


def try_on_prompt(
    items: list[ClothingItem], pose: str = "photo", changes: dict | None = None
) -> str:
    changes = changes or {}
    posed = POSES.get(pose)
    new_pose = f"New pose: {posed}. " if posed else ""
    # Without this, socks turned into shoes in four of ten new poses.
    wears_shoes = any(ITEM_ROLE.get(item.type) == "footwear" for item in items)
    feet = (
        ""
        if wears_shoes
        else "The feet stay as in the first picture, with the same socks or shoes. "
    )
    wear = changes.get("wear")
    sleeves = "" if wear == "sleevesRolled" else "Sleeves are not rolled up. "
    worn = f"Styling: {WEARS[wear]}. " if wear else ""
    ideas = idea_words(changes)
    added = f"Also add {' and '.join(ideas)}. " if ideas else ""
    has_belt = any(
        kind == "belt"
        for kind in [*(i.type for i in items), *(i["type"] for i in changes.get("ideas", []))]
    )
    unlisted = "anything" if has_belt else "a belt or anything"
    layers = _layers(items)
    layering = "" if wear in OWN_LAYERING else _layering(layers)
    # Their sleeves are out of sight, and naming them made those of the outer piece short.
    hidden = {
        id(item)
        for depth, item in enumerate(layers)
        if layering and any(map(_covers_arms, layers[depth + 1 :]))
    }
    pieces = "; ".join(described(item, sleeves=id(item) not in hidden) for item in items)
    kept = "full body shape and size" if posed else "full body shape and size, pose"
    return (
        "Dress the person in the first picture in the clothes shown in the second picture: "
        f"{pieces}. {layering}Match the exact colours, darkness, patterns, sleeve length and "
        f"cut of these clothes in the second picture. {sleeves}{worn}{added}"
        f"{feet}Do not add {unlisted} else that is not listed. No price tag, no label, no hanger. "
        f"{new_pose}Keep the face, hair, skin, {kept} and background exactly as they are, and whatever "
        "the person wears that the listed clothes do not replace. Realistic photo."
    )


def shop_prompt(piece: ClothingItem, own: list[ClothingItem]) -> str:
    """The user in a piece from a shop, with these items of their own."""
    prompt = try_on_prompt([piece, *own])
    if own:
        return prompt
    # Blue trousers turned black under an olive jacket, and a grey T-shirt blue above boots.
    kept = (
        "The person keeps wearing the other clothes from the first picture, in the same colours. "
    )
    return prompt.replace("Do not add ", kept + "Do not add ", 1)


def garment_board(photos: list[bytes]) -> bytes:
    """All pieces of an outfit close together in one picture, so one workflow fits any outfit.

    The model sees a shrunken board, so every bit of white costs it detail in the clothes.
    """
    columns = math.ceil(math.sqrt(len(photos)))
    pieces = []
    for photo in photos:
        with Image.open(BytesIO(photo)) as opened:
            opened.draft("RGB", (BOARD_PIXELS, BOARD_PIXELS))
            pieces.append(ImageOps.contain(opened.convert("RGB"), (BOARD_PIXELS, BOARD_PIXELS)))
    widths = [max(p.width for p in pieces[c::columns]) for c in range(columns)]
    heights = [
        max(p.height for p in pieces[start : start + columns])
        for start in range(0, len(pieces), columns)
    ]
    room = BOARD_PIXELS - BOARD_GAP * max(len(widths), len(heights))
    scale = room / max(sum(widths), sum(heights))
    widths = [int(width * scale) + BOARD_GAP for width in widths]
    heights = [int(height * scale) + BOARD_GAP for height in heights]
    board = Image.new("RGB", (sum(widths), sum(heights)), "white")
    for position, piece in enumerate(pieces):
        row, column = divmod(position, columns)
        piece = piece.resize(
            (max(1, int(piece.width * scale)), max(1, int(piece.height * scale))),
            Image.Resampling.LANCZOS,
        )
        board.paste(
            piece,
            (
                sum(widths[:column]) + (widths[column] - piece.width) // 2,
                sum(heights[:row]) + (heights[row] - piece.height) // 2,
            ),
        )
    output = BytesIO()
    board.save(output, "JPEG", quality=92)
    return output.getvalue()


async def outfit_picture_paths(
    db: AsyncSession, user_id: UUID, outfit_ids: Collection[UUID]
) -> list[str]:
    """The files that lose their row when these outfits are deleted."""
    result = await db.scalars(
        select(TryOnPicture.image_path).where(
            TryOnPicture.user_id == user_id,
            TryOnPicture.outfit_id.in_(outfit_ids),
            TryOnPicture.image_path.is_not(None),
        )
    )
    return list(result)


class TryOnService:
    """Everything here is scoped to one user, so another user's rows are simply not found."""

    def __init__(self, db: AsyncSession, user_id: UUID):
        self.db = db
        self.user_id = user_id

    async def server(self) -> PictureServer | None:
        """The ComfyUI that makes this user's pictures, or None while try-on is switched off."""
        row = await self.db.execute(
            select(UserPreference.picture_server, UserPreference.ai_endpoints).where(
                UserPreference.user_id == self.user_id
            )
        )
        own, ai_endpoints = row.one_or_none() or (None, None)
        return picture_server(own, ai_endpoints)

    async def photo_path(self) -> str | None:
        return await self.db.scalar(
            select(TryOnPhoto.image_path).where(TryOnPhoto.user_id == self.user_id)
        )

    async def set_photo(self, image_path: str) -> str | None:
        """Keep this photo; returns the path of the one it replaces."""
        old = await self.photo_path()
        values = {"image_path": image_path, "created_at": datetime.now(UTC)}
        await self.db.execute(
            insert(TryOnPhoto)
            .values(user_id=self.user_id, **values)
            .on_conflict_do_update(index_elements=["user_id"], set_=values)
        )
        await self.db.commit()
        return old

    async def forget(self) -> list[str]:
        """Remove the photo and every picture made from it; returns the paths of their files."""
        photos = await self.db.scalars(
            delete(TryOnPhoto)
            .where(TryOnPhoto.user_id == self.user_id)
            .returning(TryOnPhoto.image_path)
        )
        pictures = await self.db.scalars(
            delete(TryOnPicture)
            .where(TryOnPicture.user_id == self.user_id)
            .returning(TryOnPicture.image_path)
        )
        looks = await self.db.scalars(
            delete(NewLook).where(NewLook.user_id == self.user_id).returning(NewLook.image_path)
        )
        shop = await self.db.execute(
            delete(ShopTryOn)
            .where(ShopTryOn.user_id == self.user_id)
            .returning(ShopTryOn.shop_path, ShopTryOn.image_path)
        )
        shop_files = [path for row in shop for path in row]
        board = await self.db.scalars(
            delete(InspoLook)
            .where(InspoLook.user_id == self.user_id, InspoLook.style.is_not(None))
            .returning(InspoLook.image_path)
        )
        paths = [p for p in [*photos, *pictures, *looks, *shop_files, *board] if p]
        await self.db.commit()
        return paths

    async def owns_outfit(self, outfit_id: UUID) -> bool:
        return (
            await self.db.scalar(
                select(Outfit.id).where(Outfit.id == outfit_id, Outfit.user_id == self.user_id)
            )
            is not None
        )

    async def outfit_items(self, outfit_id: UUID) -> list[ClothingItem]:
        result = await self.db.scalars(
            select(ClothingItem)
            .join(OutfitItem, OutfitItem.item_id == ClothingItem.id)
            .where(OutfitItem.outfit_id == outfit_id, ClothingItem.user_id == self.user_id)
            .order_by(OutfitItem.position)
        )
        return list(result)

    async def own_items(self, item_ids: list[UUID]) -> list[ClothingItem]:
        """In the order asked for; pieces deleted since are left out."""
        if not item_ids:
            return []
        found = await self.db.scalars(
            select(ClothingItem).where(
                ClothingItem.id.in_(item_ids), ClothingItem.user_id == self.user_id
            )
        )
        by_id = {item.id: item for item in found}
        return [by_id[item_id] for item_id in item_ids if item_id in by_id]

    async def improvement(self, outfit_id: UUID, wardrobe: list[ClothingItem]) -> dict:
        """Another idea for this outfit, in the form a picture keeps it."""
        outfit = await self.db.get(Outfit, outfit_id)
        last = await self.picture(outfit_id, "improved")
        return improve(
            await self.outfit_items(outfit_id),
            wardrobe,
            outfit.occasion,
            (outfit.weather_data or {}).get("temperature"),
            _has_long_sleeves,
            previous=last.changes if last else None,
        ).stored()

    async def picture(self, outfit_id: UUID, kind: str = "plain") -> TryOnPicture | None:
        return await self.db.scalar(
            select(TryOnPicture)
            .where(
                TryOnPicture.outfit_id == outfit_id,
                TryOnPicture.kind == kind,
                TryOnPicture.user_id == self.user_id,
            )
            .execution_options(populate_existing=True)
        )

    async def request(self, outfit_id: UUID, job_id: str, kind: str = "plain") -> bool:
        """Mark the outfit's picture as being made. False when it already is."""
        values = {"job_id": job_id, "error_code": None, "requested_at": datetime.now(UTC)}
        started = await self.db.scalar(
            insert(TryOnPicture)
            .values(outfit_id=outfit_id, kind=kind, user_id=self.user_id, **values)
            .on_conflict_do_update(
                index_elements=["outfit_id", "kind"],
                set_=values,
                where=TryOnPicture.job_id.is_(None),
            )
            .returning(TryOnPicture.outfit_id)
        )
        await self.db.commit()
        return started is not None

    async def queue(
        self,
        redis: ArqRedis,
        outfit_id: UUID,
        kind: str = "plain",
        pose: str = "photo",
        changes: dict | None = None,
    ) -> bool:
        """Have the worker make the picture, unless it is already at it. False if that fails."""
        job_id = f"try-on-{uuid4()}"
        if not await self.request(outfit_id, job_id, kind):
            return True
        try:
            await redis.enqueue_job(
                "make_try_on_picture",
                str(self.user_id),
                str(outfit_id),
                pose,
                changes,
                _job_id=job_id,
                _queue_name=TAGGING_QUEUE,
            )
        except Exception as e:
            logger.error("Could not queue a try-on picture: %s", e)
            await self.fail(outfit_id, job_id, "COMFYUI_FAILED")
            return False
        return True

    async def queue_missing(self, redis: ArqRedis, outfit_ids: Collection[UUID]) -> int:
        """Pictures for the outfits that have none, or whose computer was off or asleep."""
        if not outfit_ids or await self.server() is None or await self.photo_path() is None:
            return 0
        settled = set(
            await self.db.scalars(
                select(TryOnPicture.outfit_id).where(
                    TryOnPicture.outfit_id.in_(outfit_ids),
                    TryOnPicture.kind == "plain",
                    or_(
                        TryOnPicture.job_id.is_not(None),
                        TryOnPicture.image_path.is_not(None),
                        TryOnPicture.error_code.is_distinct_from("COMFYUI_UNREACHABLE"),
                    ),
                )
            )
        )
        missing = [outfit_id for outfit_id in outfit_ids if outfit_id not in settled]
        for outfit_id in missing:
            await self.queue(redis, outfit_id)
        return len(missing)

    async def is_wanted(self, outfit_id: UUID, job_id: str) -> bool:
        found = await self.db.scalar(
            select(TryOnPicture.outfit_id).where(
                TryOnPicture.outfit_id == outfit_id,
                TryOnPicture.user_id == self.user_id,
                TryOnPicture.job_id == job_id,
            )
        )
        return found is not None

    async def finish(
        self, outfit_id: UUID, job_id: str, image_path: str, changes: dict | None = None
    ) -> str | None:
        """Store a finished picture; returns the path of the file nobody needs any more.

        That is the picture it replaces, or this one when the user deleted it meanwhile.
        """
        old = await self.db.scalar(
            select(TryOnPicture.image_path)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.job_id == job_id)
            .with_for_update()
        )
        written = await self.db.execute(
            update(TryOnPicture)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.job_id == job_id)
            .values(job_id=None, error_code=None, image_path=image_path, changes=changes)
        )
        await self.db.commit()
        return old if written.rowcount else image_path

    async def fail(self, outfit_id: UUID, job_id: str, error_code: str) -> None:
        await self.db.execute(
            update(TryOnPicture)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.job_id == job_id)
            .values(job_id=None, error_code=error_code)
        )
        await self.db.commit()

    async def delete_picture(self, outfit_id: UUID, kind: str = "plain") -> str | None:
        path = await self.db.scalar(
            delete(TryOnPicture)
            .where(
                TryOnPicture.outfit_id == outfit_id,
                TryOnPicture.kind == kind,
                TryOnPicture.user_id == self.user_id,
            )
            .returning(TryOnPicture.image_path)
        )
        await self.db.commit()
        return path
