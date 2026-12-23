import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from arq.jobs import Job, JobStatus
from sqlalchemy import select

from app.config import get_settings
from app.models.try_on import TryOnPicture
from app.services.comfyui import ComfyUIError, make_picture
from app.services.image_service import ImageService
from app.services.improve import owned_ids
from app.services.try_on_service import TryOnService, garment_board, try_on_prompt
from app.utils.errors import CodedValueError
from app.workers.db import get_db_session
from app.workers.queues import TAGGING_QUEUE

logger = logging.getLogger(__name__)

# Room to load photos, free graphics memory and store the picture around the ComfyUI run itself.
JOB_MARGIN_SECONDS = 180
LOST_AFTER_SECONDS = 60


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
            if server is None:
                raise ComfyUIError("Pictures are not set up", code="TRY_ON_DISABLED")
            if photo is None or not paths:
                raise ComfyUIError("Nothing to make a picture of", code="IMAGE_FILE_MISSING")
            person = await asyncio.to_thread(images.get_image_path(photo).read_bytes)
            board = await asyncio.to_thread(
                lambda: garment_board([path.read_bytes() for path in paths])
            )
            picture = await make_picture(server, outfit_id, person, board, prompt)
            path = await asyncio.to_thread(
                images.store_owner_only, UUID(user_id), picture, "image/png"
            )
        except FileNotFoundError:
            await service.fail(outfit, job_id, "IMAGE_FILE_MISSING")
            return {"status": "error"}
        except (ComfyUIError, CodedValueError) as e:
            code = e.code if isinstance(e, ComfyUIError) else ComfyUIError.code
            logger.error("Try-on picture failed: %s", e)
            await service.fail(outfit, job_id, code)
            return {"status": "error"}
        except Exception:
            logger.exception("Try-on picture failed")
            await service.fail(outfit, job_id, ComfyUIError.code)
            return {"status": "error"}
        unused = await service.finish(outfit, job_id, path, changes)
        images.delete_images({"image_path": unused})
        return {"status": "success"}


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
