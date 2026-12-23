import asyncio
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from arq.jobs import Job, JobStatus
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.preference import UserPreference
from app.models.try_on import NewLook, TryOnPhoto, TryOnPicture
from app.models.user import User
from app.services.comfyui import ComfyUIError, PictureServer, make_picture
from app.services.image_service import ImageService
from app.services.improve import owned_ids
from app.services.new_look_service import NewLookService, delete_old_looks
from app.services.new_looks import new_look_prompt
from app.services.try_on_service import POSES, TryOnService, garment_board, try_on_prompt
from app.utils.errors import CodedValueError
from app.utils.timezone import get_user_now, get_user_today
from app.workers.db import get_db_session
from app.workers.queues import TAGGING_QUEUE

logger = logging.getLogger(__name__)

# Room to load photos, free graphics memory and store the picture around the ComfyUI run itself.
JOB_MARGIN_SECONDS = 180
LOST_AFTER_SECONDS = 60
DAILY_LOOKS_FROM_HOUR = 7


def try_on_job_timeout() -> int:
    settings = get_settings()
    # Any user's own server may have to wait for one answer of an AI model on the same card.
    return settings.comfyui_timeout + settings.ai_timeout + JOB_MARGIN_SECONDS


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
        unused = await service.finish(UUID(look_id), job_id, path)
        ImageService().delete_images({"image_path": unused})
        return {"status": "success"}


async def make_daily_looks(ctx: dict) -> None:
    """Three new looks for everyone who wants them every morning, once their day has begun.

    Old ones go first, for users who no longer ask for new ones too.
    """
    async with get_db_session(ctx) as db:
        ImageService().delete_images(dict(enumerate(await delete_old_looks(db))))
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
    if await service.looks(today) or await TryOnService(db, user.id).server() is None:
        return
    looks, unused = await service.design(user, today, replace=False)
    ImageService().delete_images(dict(enumerate(unused)))
    await service.queue(ctx["redis"], looks)


class _NoPictureError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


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
    try:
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
    except _NoPictureError:
        raise
    except FileNotFoundError as e:
        raise _NoPictureError("IMAGE_FILE_MISSING") from e
    except (ComfyUIError, CodedValueError) as e:
        logger.error("Try-on picture failed: %s", e)
        code = e.code if isinstance(e, ComfyUIError) else ComfyUIError.code
        raise _NoPictureError(code) from e
    except Exception as e:
        logger.exception("Try-on picture failed")
        raise _NoPictureError(ComfyUIError.code) from e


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
