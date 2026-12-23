import logging
import math
import re
from collections.abc import Collection
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID

from PIL import Image, ImageOps
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem
from app.models.preference import UserPreference
from app.models.try_on import TryOnPhoto, TryOnPicture
from app.services.comfyui import PictureServer, picture_server
from app.utils.garment_vocabulary import ITEM_ROLE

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


def _described(item: ClothingItem) -> str:
    """For example "blue and white plaid flannel shirt with short sleeves"."""
    kind = item.type if item.type == "t-shirt" else item.type.replace("-", " ")
    subtype = (item.subtype or "").replace("-", " ")
    # "Chinos" and "loafers" stand alone, "midi" and "chelsea" do not.
    stands_alone = kind in subtype or (kind.endswith("s") and subtype.endswith("s"))
    if not stands_alone:
        subtype = f"{subtype} {kind}"
    pattern = None if item.pattern == "solid" else item.pattern
    others = [color for color in item.colors or [] if color != item.primary_color]
    colors = [color for color in (item.primary_color, *others) if color]
    color = " and ".join(colors).replace("-", " ")
    words = " ".join(word for word in (color, pattern, subtype.strip()) if word)
    sleeves = _sleeves(item.ai_description)
    return f"{words} with {sleeves}" if sleeves else words


def _sleeves(description: str | None) -> str | None:
    found = [
        words
        for words, pattern in SLEEVES.items()
        if re.search(pattern, description or "", re.IGNORECASE)
    ]
    return found[0] if len(found) == 1 else None


def try_on_prompt(items: list[ClothingItem], pose: str = "photo") -> str:
    posed = POSES.get(pose)
    new_pose = f"New pose: {posed}. " if posed else ""
    # Without this, socks turned into shoes in four of ten new poses.
    wears_shoes = any(ITEM_ROLE.get(item.type) == "footwear" for item in items)
    feet = (
        ""
        if wears_shoes
        else "The feet stay as in the first picture, with the same socks or shoes. "
    )
    kept = "full body shape and size" if posed else "full body shape and size, pose"
    return (
        "Dress the person in the first picture in the clothes shown in the second picture: "
        f"{'; '.join(_described(item) for item in items)}. Match the exact colours, darkness, patterns, sleeve length and cut "
        "of these clothes in the second picture. Sleeves are not rolled up. "
        f"{feet}Do not add a belt or "
        "anything else that is not listed. No price tag, no label, no hanger. "
        f"{new_pose}Keep the face, hair, skin, {kept} and background exactly as they are, and whatever "
        "the person wears that the listed clothes do not replace. Realistic photo."
    )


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
        paths = [path for path in [*photos, *pictures] if path]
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

    async def picture(self, outfit_id: UUID) -> TryOnPicture | None:
        return await self.db.scalar(
            select(TryOnPicture)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.user_id == self.user_id)
            .execution_options(populate_existing=True)
        )

    async def request(self, outfit_id: UUID, job_id: str) -> bool:
        """Mark the outfit's picture as being made. False when it already is."""
        values = {"job_id": job_id, "error_code": None, "requested_at": datetime.now(UTC)}
        started = await self.db.scalar(
            insert(TryOnPicture)
            .values(outfit_id=outfit_id, user_id=self.user_id, **values)
            .on_conflict_do_update(
                index_elements=["outfit_id"], set_=values, where=TryOnPicture.job_id.is_(None)
            )
            .returning(TryOnPicture.outfit_id)
        )
        await self.db.commit()
        return started is not None

    async def is_wanted(self, outfit_id: UUID, job_id: str) -> bool:
        picture = await self.picture(outfit_id)
        return picture is not None and picture.job_id == job_id

    async def finish(self, outfit_id: UUID, job_id: str, image_path: str) -> str | None:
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
            .values(job_id=None, error_code=None, image_path=image_path)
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

    async def delete_picture(self, outfit_id: UUID) -> str | None:
        path = await self.db.scalar(
            delete(TryOnPicture)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.user_id == self.user_id)
            .returning(TryOnPicture.image_path)
        )
        await self.db.commit()
        return path
