"""Shared task runner for browser imports and Telegram uploads."""

import asyncio
import logging
from pathlib import Path

import config
import ml
from app import requests as db
from app.processing import write_protocol, write_transcript
from app.progress import stages

logger = logging.getLogger(__name__)
worker = asyncio.Lock()
running = set()


def enqueue(task_id, owner, local_only):
    stages[task_id] = 0
    task = asyncio.create_task(process(task_id, owner, local_only))
    running.add(task)

    def finished(done):
        running.discard(done)
        stages.pop(task_id, None)

    task.add_done_callback(finished)
    return task


async def process(task_id, owner, local_only):
    async with worker:
        row = await db.get_otchet_from_id(task_id, owner)
        if row is None:
            return db.FAILED
        has_transcript = bool(row[4] and row[7])
        status = db.FAILED
        try:
            user = await db.get_user(owner)
            password = user["password"]
            output = config.DATA_DIR / "outputs" / str(task_id)
            output.mkdir(parents=True, exist_ok=True)
            if not has_transcript:
                stages[task_id] = 1
                csv_path = output / "transcription.csv"
                transcript = output / "decryption.docx"
                audio = await asyncio.to_thread(ml.normalize_audio, db.stored_path(row[3]), output)
                try:
                    stages[task_id] = 2
                    segments = None if local_only else await ml.groq_transcription(audio)
                    if segments is None:
                        segments = await asyncio.to_thread(ml.local_transcription, audio)
                    stages[task_id] = 3
                    segments = await asyncio.to_thread(ml.add_speakers, audio, segments)
                finally:
                    audio.unlink(missing_ok=True)
                    audio.with_suffix(".flac").unlink(missing_ok=True)
                if local_only or not segments:
                    stages[task_id] = 5
                await asyncio.to_thread(ml.save_transcript, segments, csv_path)
                lines = ml.transcript_lines(csv_path) if segments else ("Речь не распознана.",)
                await asyncio.to_thread(write_transcript, lines, transcript, password)
                await db.save_transcript(task_id, csv_path, transcript)
                has_transcript = True
            else:
                csv_path = db.stored_path(row[4])

            text = "\n".join(ml.transcript_lines(csv_path))
            if local_only or not text:
                status = db.LOCAL_READY
            else:
                stages[task_id] = 4
                protocol = await ml.generate_protocol(text)
                stages[task_id] = 5
                docx_path, pdf_path = output / "docx.docx", output / "pdf.pdf"
                await asyncio.to_thread(write_protocol, protocol, docx_path, pdf_path, password)
                await db.save_protocol(task_id, protocol.preview(), docx_path, pdf_path)
                return db.READY
        except Exception as error:
            logger.warning("Task %s failed during processing (%s)", task_id, type(error).__name__)
            status = db.TRANSCRIPT_READY if has_transcript and not local_only else db.FAILED
        await db.set_status(task_id, status)
        return status


def remember_mode(source: Path, local_only: bool):
    if local_only:
        source.with_suffix(".local").touch()


async def retry(task_id, owner):
    row = await db.get_otchet_from_id(task_id, owner)
    if row is None or not await db.claim_retry(task_id, owner):
        return None
    return enqueue(task_id, owner, db.stored_path(row[3]).with_suffix(".local").is_file())
