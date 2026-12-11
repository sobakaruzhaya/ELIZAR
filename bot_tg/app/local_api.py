"""Loopback API for a single operator and their browser extension."""

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from aiogram.exceptions import TelegramAPIError
from aiogram.types import FSInputFile
from starlette.middleware.trustedhost import TrustedHostMiddleware

import config
from app import meetings, requests as db
from app.bot_instance import bot
from app.handlers import follow_meeting, report_markup
from app.progress import StatusMessage, processing_text

MAX_UPLOAD_BYTES = 512 * 1024 * 1024
import_lock = asyncio.Lock()
logger = logging.getLogger(__name__)
deliveries = set()


def deliver_when_ready(task, task_id, owner):
    async def deliver():
        try:
            try:
                notice = await bot.send_message(owner, processing_text(task_id))
            except TelegramAPIError:
                notice = None
            if notice:
                row = await follow_meeting(StatusMessage(notice), task, task_id, owner)
            else:
                await task
                row = await db.get_otchet_from_id(task_id, owner)
            if not row or row[8] != db.READY:
                return
            await bot.send_document(
                owner, FSInputFile(db.stored_path(row[6]), filename=f"ELIZAR-{task_id}.pdf"),
                caption=f"Готов протокол встречи №{task_id}.",
                reply_markup=report_markup(row),
            )
            logger.info("Telegram accepted protocol for meeting %s", task_id)
        except Exception as error:
            logger.warning("Telegram delivery for meeting %s failed (%s)", task_id, type(error).__name__)

    delivery = asyncio.create_task(deliver())
    deliveries.add(delivery)
    delivery.add_done_callback(deliveries.discard)


@asynccontextmanager
async def lifespan(app):
    await db.recover_interrupted()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])


async def require_operator(request: Request):
    if not config.IMPORT_TOKEN or len(config.IMPORT_TOKEN) < 32 or not config.IMPORT_OWNER:
        raise HTTPException(503, "Browser import is not configured")
    expected = f"Bearer {config.IMPORT_TOKEN}".encode()
    supplied = request.headers.get("Authorization", "").encode()
    if not secrets.compare_digest(expected, supplied):
        raise HTTPException(401, "Invalid import token")
    if not await db.get_user(config.IMPORT_OWNER):
        raise HTTPException(409, "Register the configured owner in Telegram first")
    return config.IMPORT_OWNER


def task_status(row):
    return {"id": row[0], "status": {
        db.PROCESSING: "processing", db.READY: "ready", db.LOCAL_READY: "local_ready",
        db.TRANSCRIPT_READY: "transcript_ready", db.FAILED: "failed",
    }.get(row[8], "pending")}


@app.post("/imports", status_code=202)
async def upload(request: Request, recording_id: UUID, local_only: bool = False,
                 owner: int = Depends(require_operator)):
    directory = config.DATA_DIR / "imports"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{recording_id}.media"
    existing = await db.find_import(owner, destination)
    if existing is not None:
        return task_status(await db.get_otchet_from_id(existing, owner))
    provisional = directory / f"{uuid4()}.part"
    try:
        size = 0
        with provisional.open("xb") as target:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Recording exceeds 512 MiB")
                target.write(chunk)
        if not size:
            raise HTTPException(400, "Recording is empty")
        async with import_lock:
            existing = await db.find_import(owner, destination)
            if existing is not None:
                return task_status(await db.get_otchet_from_id(existing, owner))
            provisional.replace(destination)
            destination.with_suffix(".local").unlink(missing_ok=True)
            meetings.remember_mode(destination, local_only)
            task_id = await db.add_task(owner, destination)
            task = meetings.enqueue(task_id, owner, local_only)
            deliver_when_ready(task, task_id, owner)
    finally:
        provisional.unlink(missing_ok=True)
    return {"id": task_id, "status": "processing"}


@app.get("/imports/{task_id}")
async def status(task_id: int, owner: int = Depends(require_operator)):
    row = await db.get_otchet_from_id(task_id, owner)
    if row is None:
        raise HTTPException(404, "Task not found")
    return task_status(row)


@app.post("/imports/{task_id}/retry", status_code=202)
async def retry(task_id: int, owner: int = Depends(require_operator)):
    task = await meetings.retry(task_id, owner)
    if not task:
        raise HTTPException(409, "Task cannot be retried")
    deliver_when_ready(task, task_id, owner)
    return {"id": task_id, "status": "processing"}
