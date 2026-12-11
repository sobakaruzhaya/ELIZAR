"""Small Telegram status cards for downloads and meeting stages."""

import asyncio
import logging

from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger(__name__)

STAGES = (
    "Запись в очереди",
    "Готовлю звук",
    "Расшифровываю речь",
    "Разделяю реплики участников",
    "Составляю протокол",
    "Готовлю документы",
)
stages = {}


def bar(fraction):
    filled = min(12, max(0, int(fraction * 12)))
    return "■" * filled + "□" * (12 - filled)


def upload_text(received, size):
    if not size:
        return f"Получаю файл…\n{received / 1048576:.1f} МБ"
    ratio = min(received / size, 1)
    return f"Получаю файл\n{bar(ratio)}  {int(ratio * 100)} %"


def processing_text(task_id):
    step = stages.get(task_id, 0)
    line = f"{bar((step - 1) / (len(STAGES) - 1))}  Этап {step} из {len(STAGES) - 1}" if step else ""
    return "\n".join(filter(None, (f"Встреча №{task_id}", STAGES[step], line)))


class StatusMessage:
    def __init__(self, message):
        self.message = message
        self.last_text = message.text

    async def update(self, text, reply_markup=None):
        if text == self.last_text and reply_markup is None:
            return
        try:
            await self.message.edit_text(text, reply_markup=reply_markup)
            self.last_text = text
        except TelegramAPIError as error:
            logger.debug("Could not edit status (%s)", type(error).__name__)

    async def watch(self, task, render, interval=2.5):
        while not task.done():
            await self.update(render())
            await asyncio.wait((task,), timeout=interval)
        return task.result()
