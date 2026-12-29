import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from arq.connections import ArqRedis
from arq.jobs import Job, JobStatus
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.models.ironing import IronedPhoto
from app.models.preference import UserPreference
from app.models.try_on import NewLook, ShopTryOn, TryOnPhoto, TryOnPicture
from app.models.user import User
from app.services.ai_service import AIDisabledError
from app.services.color_match import match_color
from app.services.comfyui import (
    ComfyUIError,
    PictureServer,
    in_detail,
    is_there,
    make_picture,
    picture_session,
)
from app.services.image_service import ORIGINAL, ImageService
from app.services.improve import owned_ids
from app.services.ironing_service import (
    VERSIONS,
    Fix,
    IroningService,
    cut_out_prompt,
    delete_old_versions,
    ironing_prompts,
    photo_to_iron,
)
from app.services.morning_outfits import MorningOutfits, delete_old_outfits
from app.services.new_look_service import NewLookService, delete_old_looks
from app.services.new_looks import new_look_prompt
from app.services.recommendation_service import (
    AIRecommendationError,
    InsufficientWardrobeError,
)
from app.services.shop_try_on_service import (
    ShopTryOnService,
    delete_old_shop_pictures,
    shop_item,
)
from app.services.try_on_service import (
    POSES,
    TryOnService,
    garment_board,
    in_sight,
    shop_prompt,
    try_on_prompt,
)
from app.utils.errors import CodedValueError
from app.utils.gpu_turn import GPUBusyError
from app.utils.redis_lock import get_redis
from app.utils.timezone import get_user_now, get_user_today
from app.workers.db import get_db_session
from app.workers.queues import TAGGING_QUEUE

logger = logging.getLogger(__name__)

# Room to load photos, free graphics memory and store the picture around the ComfyUI run itself.
JOB_MARGIN_SECONDS = 180
LOST_AFTER_SECONDS = 60
# Ironing waits for a computer that is asleep, off or away, and looks for it this often.
AWAY = "picture-server-away:"
AWAY_SECONDS = 300
WAIT_FOR_COMPUTER = timedelta(days=2)
DAILY_LOOKS_FROM_HOUR = 7
# Until then, looks of the morning are tried again when the computer was asleep.
DAILY_LOOKS_UNTIL_HOUR = 12
PLANNED_PICTURE_HOURS = (8, 12, 16, 20)


def try_on_job_timeout() -> int:
    settings = get_settings()
    # Any user's own server may have to wait for one answer of an AI model on the same card.
    return settings.comfyui_timeout + settings.ai_timeout + JOB_MARGIN_SECONDS


def shop_job_timeout() -> int:
    """Two pictures: the piece alone, then the user in it."""
    return try_on_job_timeout() + get_settings().comfyui_timeout


def ironing_job_timeout() -> int:
    return try_on_job_timeout() + (VERSIONS - 1) * get_settings().comfyui_timeout


async def make_try_on_picture(
    ctx: dict, user_id: str, outfit_id: str, pose: str = "photo", changes: dict | None = None
) -> dict:
    """Make one try-on picture, of the outfit as it is or with `changes` (see services/improve.py).

    It runs on the tagging queue on purpose: with one job at a time there, tagging and pictures
    wait in line instead of for each other's turn on a shared graphics card (see gpu_turn).
    """
    job_id = ctx["job_id"]
    outfit = UUID(outfit_id)
    images = ImageService()
    async with get_db_session(ctx) as db:
        service = TryOnService(db, UUID(user_id))
        if not await service.is_wanted(outfit, job_id):
            return {"status": "cancelled"}
        server = await service.server()
        photo = await service.photo_path()
        items = await service.outfit_items(outfit)
        if changes:
            items += await service.own_items(owned_ids(changes))
        items = in_sight(items, changes)
        prompt = try_on_prompt(items, pose, changes)
        paths = [images.get_image_path(item.image_path) for item in items]
        # Making the picture takes minutes, and the connection should not be held that long.
        await db.commit()
        try:
            if not paths:
                raise _NoPictureError("IMAGE_FILE_MISSING")
            path = await _stored_picture(server, user_id, outfit_id, photo, paths, prompt)
        except _NoPictureError as e:
            await service.fail(outfit, job_id, e.code)
            return {"status": "error"}
        unused = await service.finish(outfit, job_id, path, changes)
        images.delete_images({"image_path": unused})
        return {"status": "success"}


async def make_new_look_picture(ctx: dict, user_id: str, look_id: str) -> dict:
    """Make the picture of one new look (see services/new_looks.py), in the same queue."""
    job_id = ctx["job_id"]
    async with get_db_session(ctx) as db:
        service = NewLookService(db, UUID(user_id))
        look = await service.look(UUID(look_id))
        if look is None or look.job_id != job_id:
            return {"status": "cancelled"}
        try_on = TryOnService(db, UUID(user_id))
        server = await try_on.server()
        photo = await try_on.photo_path()
        prompt = new_look_prompt(look.pieces, POSES[look.pose])
        await db.commit()
        try:
            path = await _stored_picture(server, user_id, look_id, photo, None, prompt)
        except _NoPictureError as e:
            await service.fail(UUID(look_id), job_id, e.code)
            return {"status": "error"}
        morning = look.morning
        unused = await service.finish(UUID(look_id), job_id, path)
        ImageService().delete_images({"image_path": unused})
        if morning and unused is None:
            await service.put_on_board(UUID(look_id))
        return {"status": "success"}


async def make_shop_picture(ctx: dict, user_id: str, picture_id: str) -> dict:
    """Show the user in a piece from a shop, in the same queue.

    A garment is cut out of the shop's photo first, because the clothes of a model came along.
    """
    job_id = ctx["job_id"]
    images = ImageService()
    async with get_db_session(ctx) as db:
        service = ShopTryOnService(db, UUID(user_id))
        wanted = await service.get(UUID(picture_id))
        if wanted is None or wanted.job_id != job_id:
            return {"status": "cancelled"}
        try_on = TryOnService(db, UUID(user_id))
        server = await try_on.server()
        person = await try_on.photo_path()
        piece = shop_item(wanted.piece)
        shop_path = wanted.shop_path
        own = await try_on.own_items([UUID(item_id) for item_id in wanted.item_ids])
        own = [item for item in in_sight([piece, *own]) if item is not piece]
        prompt = shop_prompt(piece, own)
        cut_out = cut_out_prompt(piece)
        own_paths = [item.image_path for item in own]
        await db.commit()

        def read(path: str) -> bytes:
            return images.get_image_path(path).read_bytes()

        try:
            with _picture_errors():
                if server is None:
                    raise _NoPictureError("TRY_ON_DISABLED")
                if person is None:
                    raise _NoPictureError("IMAGE_FILE_MISSING")
                photo, shop, *others = await asyncio.gather(
                    *(asyncio.to_thread(read, path) for path in (person, shop_path, *own_paths))
                )
                async with picture_session(server, 2) as make:
                    if cut_out:
                        shop = await make(f"{picture_id}-piece", shop, None, cut_out)
                    board = await asyncio.to_thread(garment_board, [shop, *others])
                    picture = await make(picture_id, photo, board, prompt)
                path = await asyncio.to_thread(
                    images.store_owner_only, UUID(user_id), picture, "image/png"
                )
        except _NoPictureError as e:
            await service.fail(UUID(picture_id), job_id, e.code)
            return {"status": "error"}
        unused = await service.finish(UUID(picture_id), job_id, path)
        images.delete_images({"image_path": unused})
        return {"status": "success"}


async def iron_item_photo(
    ctx: dict,
    user_id: str,
    item_id: str,
    corrections: str | None = None,
    color: str | None = None,
    fixes: list[Fix] | None = None,
) -> dict:
    """Make the smooth versions of one item's photo, one after another, in the same queue.

    Each is stored as soon as it is done, so the user can take the first without waiting for the
    rest. A job that starts again goes on with the ones that are missing. When the computer does not
    answer, the job is put off instead of failing, and so are the ones behind it.
    """
    job_id = ctx["job_id"]
    images = ImageService()
    async with get_db_session(ctx) as db:
        service = IroningService(db, UUID(user_id))
        wanted = await service.waiting(job_id)
        items = await TryOnService(db, UUID(user_id)).own_items([UUID(item_id)])
        if not wanted or not items:
            return {"status": "cancelled"}
        prompts = ironing_prompts(items[0], corrections, color, fixes or [])
        versions = [(version.id, prompts[version.position]) for version in wanted]
        # Only while the item still shows the photo the versions were asked for.
        source = wanted[0].source_path
        if source == items[0].image_path:
            taken = photo_to_iron(items[0])
            source = taken if images.get_image_path(taken).exists() else source
        asked = wanted[0].requested_at
        server = await TryOnService(db, UUID(user_id)).server()
        await db.commit()
        try:
            with _picture_errors():
                if server is None:
                    raise _NoPictureError("TRY_ON_DISABLED")
                photo = await asyncio.to_thread(images.get_image_path(source).read_bytes)
                if not await _computer_is_there(server):
                    raise _NoPictureError("COMFYUI_UNREACHABLE")
                await service.resume(job_id)
                async with picture_session(in_detail(server), len(versions)) as make:
                    for version_id, prompt in versions:
                        if not await service.is_waiting(version_id, job_id):
                            return {"status": "cancelled"}
                        picture = await make(str(version_id), photo, None, prompt)
                        if color:
                            picture = await asyncio.to_thread(match_color, picture, color)
                        path = await asyncio.to_thread(
                            images.store_owner_only, UUID(user_id), picture, "image/png", ORIGINAL
                        )
                        unused = await service.finish(version_id, job_id, path)
                        images.delete_images({"image_path": unused})
        except _NoPictureError as e:
            redis = ctx.get("redis")
            patient = datetime.now(UTC) - asked < WAIT_FOR_COMPUTER
            if e.code == "COMFYUI_UNREACHABLE" and redis is not None and patient:
                return await _iron_later(
                    redis, service, server, job_id, item_id, corrections, color, fixes
                )
            await service.fail(job_id, e.code)
            return {"status": "error"}
        return {"status": "success"}


def _away_note(server: PictureServer) -> str:
    # Without the name and password an address may hold.
    return AWAY + urlsplit(server.url).netloc.rpartition("@")[2]


async def _computer_is_there(server: PictureServer) -> bool:
    """Asks only once in a while, so that a long queue is not held up by every piece in it."""
    try:
        if await (await get_redis()).exists(_away_note(server)):
            return False
    except RedisError as e:
        logger.warning("Could not look up whether the picture server is away: %s", e)
    return await is_there(server)


async def _iron_later(
    redis: ArqRedis,
    service: IroningService,
    server: PictureServer,
    job_id: str,
    item_id: str,
    *wishes: str | list[Fix] | None,
) -> dict:
    # A new job, because one that is only started again counts as crashed after the second time.
    later = await service.put_off(job_id)
    if later is None:
        return {"status": "cancelled"}
    try:
        note = _away_note(server)
        await redis.set(note, "1", ex=AWAY_SECONDS, nx=True)
        # All of them come back when the note is gone, in the order they have now.
        wait = timedelta(milliseconds=max(await redis.pttl(note), 0), seconds=1)
        await redis.enqueue_job(
            "iron_item_photo",
            str(service.user_id),
            item_id,
            *wishes,
            _job_id=later,
            _queue_name=TAGGING_QUEUE,
            _defer_by=wait,
        )
    except Exception as e:
        logger.error("Could not put off the ironing of a photo: %s", e)
        await service.fail(later, "COMFYUI_UNREACHABLE")
        return {"status": "error"}
    return {"status": "waiting"}


async def prepare_mornings(ctx: dict) -> None:
    """Outfits of their own clothes for everyone who wants them, once their day has begun.

    Runs again until noon for whatever failed, mostly because the computer was asleep.
    """
    redis = ctx["redis"]
    async with get_db_session(ctx) as db:
        ImageService().delete_images(dict(enumerate(await delete_old_outfits(db))))
        for user_id in await _users_with_preferences(db):
            try:
                user = await _with_preferences(db, user_id)
                mornings = MorningOutfits(db, user)
                await mornings.expire()
                hour = get_user_now(user).hour
                if not DAILY_LOOKS_FROM_HOUR <= hour < DAILY_LOOKS_UNTIL_HOUR:
                    continue
                made = await mornings.made()
                for occasion in user.preferences.morning_outfits:
                    if occasion not in made:
                        await redis.enqueue_job(
                            "make_morning_outfits",
                            str(user.id),
                            occasion,
                            # Not twice while it waits or runs.
                            _job_id=f"morning-outfits-{user.id}-{mornings.today}-{occasion}",
                            _queue_name=TAGGING_QUEUE,
                        )
                await TryOnService(db, user.id).queue_missing(redis, await mornings.waiting())
            except Exception:
                logger.exception("Morning outfits failed for one user")
                await db.rollback()


async def make_morning_outfits(ctx: dict, user_id: str, occasion: str) -> dict:
    async with get_db_session(ctx) as db:
        user = await _with_preferences(db, UUID(user_id))
        if user is None or occasion not in user.preferences.morning_outfits:
            return {"status": "cancelled"}
        mornings = MorningOutfits(db, user)
        if occasion in await mornings.made():
            return {"status": "cancelled"}
        try:
            outfits = await mornings.make(occasion)
        except (
            AIDisabledError,
            AIRecommendationError,
            GPUBusyError,
            InsufficientWardrobeError,
            CodedValueError,
        ) as e:
            logger.warning("No morning outfits for %s: %s", occasion, e)
            return {"status": "error"}
        await TryOnService(db, user.id).queue_missing(ctx["redis"], outfits)
        return {"status": "success"}


async def picture_planned_outfits(ctx: dict) -> None:
    """Pictures of the user in what they planned, four times a day by their own clock."""
    async with get_db_session(ctx) as db:
        for user_id in await _users_with_preferences(db):
            try:
                user = await _with_preferences(db, user_id)
                if get_user_now(user).hour not in PLANNED_PICTURE_HOURS:
                    continue
                planned = await MorningOutfits(db, user).planned()
                await TryOnService(db, user.id).queue_missing(ctx["redis"], planned)
            except Exception:
                logger.exception("Pictures of planned outfits failed for one user")
                await db.rollback()


async def _users_with_preferences(db: AsyncSession) -> list[UUID]:
    return list(
        await db.scalars(
            select(User.id)
            .join(UserPreference, UserPreference.user_id == User.id)
            .where(User.is_active)
        )
    )


async def _with_preferences(db: AsyncSession, user_id: UUID) -> User | None:
    """Read anew for each user, since a failure with one of them expires all that were loaded."""
    return await db.scalar(
        select(User)
        .join(UserPreference, UserPreference.user_id == User.id)
        .where(User.id == user_id, User.is_active)
        .options(selectinload(User.preferences))
    )


async def make_daily_looks(ctx: dict) -> None:
    """Three new looks for everyone who wants them every morning, once their day has begun.

    Old ones go first, for users who no longer ask for new ones too.
    """
    async with get_db_session(ctx) as db:
        unused = [
            *await delete_old_looks(db),
            *await delete_old_versions(db),
            *await delete_old_shop_pictures(db),
        ]
        ImageService().delete_images(dict(enumerate(unused)))
        users = await db.scalars(
            select(User)
            .join(UserPreference, UserPreference.user_id == User.id)
            .join(TryOnPhoto, TryOnPhoto.user_id == User.id)
            .where(UserPreference.daily_looks, User.is_active)
        )
        waiting = [user for user in users if get_user_now(user).hour >= DAILY_LOOKS_FROM_HOUR]
        for user in waiting:
            # One user's trouble must not cost the others their looks.
            try:
                await _make_looks_of_today(ctx, db, user)
            except Exception:
                logger.exception("Daily looks failed for one user")
                await db.rollback()


async def _make_looks_of_today(ctx: dict, db: AsyncSession, user: User) -> None:
    service = NewLookService(db, user.id)
    today = get_user_today(user)
    if await TryOnService(db, user.id).server() is None:
        return
    if await service.looks(today):
        if get_user_now(user).hour < DAILY_LOOKS_UNTIL_HOUR:
            again = [await service.retry(look_id) for look_id in await service.not_reached(today)]
            await service.queue(ctx["redis"], [look for look in again if look])
        return
    looks = await service.design(user, today, morning=True)
    await service.queue(ctx["redis"], looks)


class _NoPictureError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@contextmanager
def _picture_errors() -> Iterator[None]:
    """Whatever goes wrong while a picture is made, as a code the user can be shown."""
    try:
        yield
    except _NoPictureError:
        raise
    except FileNotFoundError as e:
        raise _NoPictureError("IMAGE_FILE_MISSING") from e
    except (ComfyUIError, CodedValueError) as e:
        logger.error("Picture failed: %s", e)
        code = e.code if isinstance(e, ComfyUIError) else ComfyUIError.code
        raise _NoPictureError(code) from e
    except Exception as e:
        logger.exception("Picture failed")
        raise _NoPictureError(ComfyUIError.code) from e


async def _stored_picture(
    server: PictureServer | None,
    user_id: str,
    name: str,
    photo: str | None,
    garments: list[Path] | None,
    prompt: str,
) -> str:
    """Make a picture and store it; returns its path. Without garments, the prompt names them."""
    images = ImageService()
    with _picture_errors():
        if server is None:
            raise _NoPictureError("TRY_ON_DISABLED")
        if photo is None:
            raise _NoPictureError("IMAGE_FILE_MISSING")
        person = await asyncio.to_thread(images.get_image_path(photo).read_bytes)
        board = None
        if garments is not None:
            board = await asyncio.to_thread(
                lambda: garment_board([path.read_bytes() for path in garments])
            )
        picture = await make_picture(server, name, person, board, prompt)
        return await asyncio.to_thread(images.store_owner_only, UUID(user_id), picture, "image/png")


async def recover_lost_try_ons(ctx: dict) -> None:
    """Release pictures whose job is gone, for example after Redis was emptied."""
    redis = ctx.get("redis")
    if redis is None:
        return
    async with get_db_session(ctx) as db:
        cutoff = datetime.now(UTC) - timedelta(seconds=LOST_AFTER_SECONDS)
        waiting = await db.scalars(
            select(TryOnPicture).where(
                TryOnPicture.job_id.is_not(None), TryOnPicture.requested_at < cutoff
            )
        )
        for user_id, outfit_id, job_id in [(p.user_id, p.outfit_id, p.job_id) for p in waiting]:
            status = await Job(job_id, redis, _queue_name=TAGGING_QUEUE).status()
            if status in (JobStatus.not_found, JobStatus.complete):
                await TryOnService(db, user_id).fail(outfit_id, job_id, ComfyUIError.code)
        looks = await db.scalars(
            select(NewLook).where(NewLook.job_id.is_not(None), NewLook.requested_at < cutoff)
        )
        for user_id, look_id, job_id in [(k.user_id, k.id, k.job_id) for k in looks]:
            status = await Job(job_id, redis, _queue_name=TAGGING_QUEUE).status()
            if status in (JobStatus.not_found, JobStatus.complete):
                await NewLookService(db, user_id).fail(look_id, job_id, ComfyUIError.code)
        pieces = await db.scalars(
            select(ShopTryOn).where(ShopTryOn.job_id.is_not(None), ShopTryOn.requested_at < cutoff)
        )
        for user_id, picture_id, job_id in [(p.user_id, p.id, p.job_id) for p in pieces]:
            status = await Job(job_id, redis, _queue_name=TAGGING_QUEUE).status()
            if status in (JobStatus.not_found, JobStatus.complete):
                await ShopTryOnService(db, user_id).fail(picture_id, job_id, ComfyUIError.code)
        jobs = await db.execute(
            select(IronedPhoto.user_id, IronedPhoto.job_id)
            .where(IronedPhoto.job_id.is_not(None), IronedPhoto.requested_at < cutoff)
            .distinct()
        )
        for user_id, job_id in jobs.all():
            status = await Job(job_id, redis, _queue_name=TAGGING_QUEUE).status()
            if status in (JobStatus.not_found, JobStatus.complete):
                await IroningService(db, user_id).fail(job_id, ComfyUIError.code)
