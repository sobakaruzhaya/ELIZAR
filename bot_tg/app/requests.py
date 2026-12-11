"""Queries shared by the Telegram bot and local import API."""

from asyncio import to_thread
from pathlib import Path

import psycopg2

import config

PROCESSING = 1
READY = 2
TRANSCRIPT_READY = 3
FAILED = 4
LOCAL_READY = 5


def _query(sql, params=(), fetch=None):
    if not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL is required")
    connection = psycopg2.connect(config.DATABASE_URL, connect_timeout=5)
    try:
        with connection, connection.cursor() as cursor:
            cursor.execute(sql, params)
            if fetch == "one":
                return cursor.fetchone()
            if fetch == "all":
                return cursor.fetchall()
    finally:
        connection.close()


async def init_user(tg_id, username, password, status, tasks):
    await to_thread(
        _query,
        """INSERT INTO users (tg_id, username, password, status, tasks)
           VALUES (%s, %s, %s, %s, %s)""",
        (tg_id, username, password, status, tasks),
    )


async def get_user(tg_id):
    row = await to_thread(
        _query,
        "SELECT username, password FROM users WHERE tg_id=%s ORDER BY id LIMIT 1",
        (tg_id,), "one",
    )
    return {"username": row[0], "password": row[1]} if row else {}


async def add_task(tg_id, audio_path):
    row = await to_thread(
        _query,
        "INSERT INTO tasks (tg_id, audio_path, status) VALUES (%s, %s, %s) RETURNING id",
        (tg_id, str(audio_path), PROCESSING), "one",
    )
    return row[0]


async def find_import(tg_id, audio_path):
    row = await to_thread(
        _query, "SELECT id FROM tasks WHERE tg_id=%s AND audio_path=%s ORDER BY id LIMIT 1",
        (tg_id, str(audio_path)), "one",
    )
    return row[0] if row else None


async def get_otchets(tg_id):
    rows = await to_thread(
        _query, "SELECT id, audio_path FROM tasks WHERE tg_id=%s ORDER BY id DESC",
        (tg_id,), "all",
    )
    return [{"id": row[0], "audio_path": row[1]} for row in rows]


async def get_otchet_from_id(task_id, tg_id):
    return await to_thread(
        _query, "SELECT * FROM tasks WHERE id=%s AND tg_id=%s", (task_id, tg_id), "one",
    )


async def claim_retry(task_id, tg_id):
    row = await to_thread(
        _query, "UPDATE tasks SET status=%s WHERE id=%s AND tg_id=%s AND status IN (%s, %s) RETURNING id",
        (PROCESSING, task_id, tg_id, TRANSCRIPT_READY, FAILED), "one",
    )
    return row is not None


async def recover_interrupted():
    await to_thread(
        _query,
        """UPDATE tasks SET status=CASE WHEN output_csv_path IS NULL THEN %s ELSE %s END
           WHERE status=%s""",
        (FAILED, TRANSCRIPT_READY, PROCESSING),
    )


async def save_transcript(task_id, csv_path, docx_path):
    await to_thread(
        _query, "UPDATE tasks SET output_csv_path=%s, transcript_docx_path=%s WHERE id=%s",
        (str(csv_path), str(docx_path), task_id),
    )


async def save_protocol(task_id, text, docx_path, pdf_path):
    await to_thread(
        _query,
        """UPDATE tasks SET yandexgpt_text=%s, otchet_docx_path=%s, otchet_pdf_path=%s,
           status=%s WHERE id=%s""",
        (text, str(docx_path), str(pdf_path), READY, task_id),
    )


async def set_status(task_id, status):
    await to_thread(_query, "UPDATE tasks SET status=%s WHERE id=%s", (status, task_id))


def stored_path(value):
    path = Path(value)
    return path if path.is_absolute() else config.BOT_DIR / path
