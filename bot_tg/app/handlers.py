import asyncio
import logging
from uuid import uuid4

from aiogram import F, Router, types
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import FSInputFile

import config
from app import meetings, requests as rq
from app.bot_instance import bot
from app.keyboards import button, home_kb, markup, menu_kb, reports_kb, upload_kb
from app.progress import StatusMessage, bar, processing_text, upload_text

logger = logging.getLogger(__name__)
router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")
TELEGRAM_LIMIT = 20_000_000
card_photos = {}


class userReg(StatesGroup):
    password = State()
    sending_file = State()


async def show_card(message, image, text, keyboard):
    path = config.BOT_DIR / "assets" / image
    if path.is_file():
        try:
            photo = card_photos.get(image) or FSInputFile(path)
            sent = await message.answer_photo(photo, caption=text, reply_markup=keyboard)
            card_photos[image] = sent.photo[-1].file_id
            return
        except TelegramAPIError as error:
            card_photos.pop(image, None)
            logger.debug("Could not send card photo (%s)", type(error).__name__)
    await message.answer(text, reply_markup=keyboard)


async def show_menu(message):
    await show_card(message, "welcome.png",
                    "ELIZAR\n\nПришлите запись встречи. Я подготовлю расшифровку и протокол.",
                    menu_kb())


async def show_help(message):
    await show_card(
        message, "guide.png",
        "Как получить протокол\n\n"
        "1. Пришлите аудио или видео. Длинную запись можно загрузить через расширение ELIZAR.\n"
        "2. Следите за обработкой в чате.\n"
        "3. Откройте протокол или расшифровку в разделе «Мои встречи». "
        "Документы откроются с паролем, который вы задали при регистрации.",
        home_kb(),
    )


@router.message(CommandStart())
async def start(message: types.Message, state: FSMContext):
    await state.clear()
    if await rq.get_user(message.from_user.id):
        await show_menu(message)
    else:
        await state.set_state(userReg.password)
        await message.answer("Придумайте пароль, с которым будете открывать документы. Можно использовать латинские буквы и цифры.")


@router.message(Command("id"))
async def show_id(message: types.Message):
    await message.answer(f"Ваш Telegram ID: {message.from_user.id}")


@router.message(Command("help"))
async def help_command(message: types.Message):
    await show_help(message)


@router.callback_query(F.data == "help")
async def help_callback(call: types.CallbackQuery):
    await call.answer()
    await show_help(call.message)


@router.message(userReg.password, F.text)
async def fio_setting(message: types.Message, state: FSMContext):
    password = message.text
    if not (1 <= len(password) <= 32 and password.isascii() and password.isalnum()):
        await message.answer("Подойдёт пароль от 1 до 32 символов из латинских букв и цифр.")
        return
    if not await rq.get_user(message.from_user.id):
        await rq.init_user(message.from_user.id, message.from_user.username, password, 0, 0)
    await message.delete()
    await state.clear()
    await show_menu(message)


@router.callback_query(F.data.startswith("profile"))
async def profile_callback(call: types.CallbackQuery, state: FSMContext):
    user = await rq.get_user(call.from_user.id)
    await call.answer()
    if user:
        await state.clear()
        await show_menu(call.message)


@router.callback_query(F.data.in_({"download", "download_local"}))
async def download_callback(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    if not await rq.get_user(call.from_user.id):
        await call.message.answer("Отправьте /start и задайте пароль для документов.")
        return
    local_only = call.data == "download_local"
    await state.set_state(userReg.sending_file)
    await state.update_data(local_only=local_only)
    prompt = "Пришлите запись. Подготовлю только расшифровку." if local_only else "Пришлите аудио или видео встречи."
    await call.message.answer(prompt, reply_markup=upload_kb(local_only))


@router.callback_query(F.data.regexp(r"^otchets(?::\d+)?$"))
async def otchets_callback(call: types.CallbackQuery):
    await call.answer()
    reports = await rq.get_otchets(call.from_user.id)
    _, _, page = call.data.partition(":")
    if reports:
        keyboard = reports_kb(reports, int(page or 0))
        if page:
            await call.message.edit_reply_markup(reply_markup=keyboard)
        else:
            await call.message.answer("Мои встречи", reply_markup=keyboard)
    else:
        await call.message.answer("Здесь появятся ваши встречи.", reply_markup=markup(
            (button("Отправить запись", "download"),), (button("В меню", "profile"),),
        ))


@router.callback_query(F.data == "latest")
async def latest_callback(call: types.CallbackQuery):
    reports = await rq.get_otchets(call.from_user.id)
    if not reports:
        await call.answer("Здесь появятся ваши встречи.", show_alert=True)
        return
    await call.answer()
    row = await rq.get_otchet_from_id(reports[0]["id"], call.from_user.id)
    await show_report(call.message, row)


DOWNLOADS = {
    "protocol_download_pdf_": 6,
    "protocol_download_": 5,
    "transcript_download_": 7,
}


def report_markup(row):
    task_id = row[0]
    rows = []
    formats = tuple(button(label, f"{name}{task_id}") for name, label in
                    (("protocol_download_", "Протокол DOCX"), ("protocol_download_pdf_", "Протокол PDF"))
                    if row[DOWNLOADS[name]])
    if formats:
        rows.append(formats)
    if row[5] and row[8] == rq.READY:
        folder = rq.stored_path(row[5]).parent
        if (folder / "brief.docx").is_file() and (folder / "brief.pdf").is_file():
            rows[-1] = (button("Полный DOCX", f"protocol_download_{task_id}"),
                        button("Полный PDF", f"protocol_download_pdf_{task_id}"))
            rows.append((button("Краткий DOCX", f"brief_docx_{task_id}"),
                         button("Краткий PDF", f"brief_pdf_{task_id}")))
    if row[7]:
        rows.append((button("Расшифровка", f"transcript_download_{task_id}"),))
    if row[8] in {rq.TRANSCRIPT_READY, rq.FAILED}:
        label = "Составить протокол" if row[8] == rq.TRANSCRIPT_READY else "Попробовать ещё раз"
        rows.append((button(label, f"retry_{task_id}"),))
    if row[8] == rq.PROCESSING:
        rows.append((button("Обновить статус", f"refresh_{task_id}"),))
    rows.append((button("Мои встречи", "otchets"), button("В меню", "profile")))
    return markup(*rows)


@router.callback_query(F.data.regexp(r"^(?:protocol_download_pdf_|protocol_download_|transcript_download_)\d+$"))
async def send_document(call: types.CallbackQuery):
    prefix = next(name for name in DOWNLOADS if call.data.startswith(name))
    row = await rq.get_otchet_from_id(int(call.data.removeprefix(prefix)), call.from_user.id)
    value = row[DOWNLOADS[prefix]] if row else None
    if not value or not rq.stored_path(value).is_file():
        await call.answer("Не получилось открыть файл.", show_alert=True)
        return
    await call.answer()
    await bot.send_document(call.from_user.id, FSInputFile(rq.stored_path(value)))


@router.callback_query(F.data.regexp(r"^brief_(?:docx|pdf)_\d+$"))
async def send_brief(call: types.CallbackQuery):
    _, extension, task_id = call.data.split("_")
    row = await rq.get_otchet_from_id(int(task_id), call.from_user.id)
    path = rq.stored_path(row[5]).with_name(f"brief.{extension}") if row and row[5] else None
    if not path or not path.is_file():
        await call.answer("Не получилось открыть файл.", show_alert=True)
        return
    await call.answer()
    await bot.send_document(call.from_user.id, FSInputFile(path, filename=f"Краткий протокол №{task_id}.{extension}"))


@router.callback_query(F.data.regexp(r"^(?:idotchet|refresh)_\d+$"))
async def idotchet_callback(call: types.CallbackQuery):
    action, _, task_id = call.data.partition("_")
    row = await rq.get_otchet_from_id(int(task_id), call.from_user.id)
    if row is None:
        await call.answer("Не получилось открыть встречу.", show_alert=True)
        return
    await call.answer()
    if action == "refresh":
        await StatusMessage(call.message).update(report_text(row), report_markup(row))
    else:
        await show_report(call.message, row)


def report_text(row):
    if row[8] == rq.PROCESSING:
        return processing_text(row[0])
    status = {
        rq.READY: "Протокол готов.",
        rq.TRANSCRIPT_READY: "Расшифровка готова. С протоколом пока не получилось. Можете попробовать ещё раз.",
        rq.LOCAL_READY: "Расшифровка готова.",
        rq.FAILED: "Не получилось обработать запись. Попробуйте ещё раз.",
    }.get(row[8], "Документы пока не готовы.")
    if row[8] == rq.READY and row[2]:
        preview = row[2][:3500]
        status += "\n\n" + preview + ("…" if len(row[2]) > len(preview) else "")
    return f"Встреча №{row[0]}\n{status}"


async def show_report(message, row):
    await message.answer(report_text(row), reply_markup=report_markup(row))


async def follow_meeting(status, task, task_id, owner):
    await status.watch(task, lambda: processing_text(task_id))
    row = await rq.get_otchet_from_id(task_id, owner)
    text = report_text(row)
    if row[8] in {rq.READY, rq.LOCAL_READY}:
        text = f"{bar(1)}\n\n{text}"
    await status.update(text, report_markup(row))
    return row


@router.callback_query(F.data.regexp(r"^retry_\d+$"))
async def retry_callback(call: types.CallbackQuery):
    task_id = int(call.data.removeprefix("retry_"))
    task = await meetings.retry(task_id, call.from_user.id)
    await call.answer("Пробую ещё раз." if task else "Сейчас повторить не получится.")
    if task:
        status = StatusMessage(await call.message.answer(processing_text(task_id)))
        await follow_meeting(status, task, task_id, call.from_user.id)


@router.message(userReg.sending_file)
async def handle_audio(message: types.Message, state: FSMContext):
    media = message.audio or message.video or message.voice or message.document
    if media is None:
        await message.answer("Пришлите запись встречи аудио- или видеофайлом.")
        return
    if media.file_size and media.file_size > TELEGRAM_LIMIT:
        await message.answer("Этот файл слишком большой для чата. Загрузите его через расширение ELIZAR.",
                             reply_markup=home_kb())
        return
    status = StatusMessage(await message.answer(upload_text(0, media.file_size)))
    destination = config.DATA_DIR / "uploads" / f"{uuid4()}.media"
    destination.parent.mkdir(parents=True, exist_ok=True)

    def downloaded():
        return destination.stat().st_size if destination.exists() else 0

    try:
        transfer = asyncio.create_task(bot.download(media, destination=destination, timeout=180))
        await status.watch(transfer, lambda: upload_text(downloaded(), media.file_size), interval=1.5)
        await status.update(f"Запись получена\n{bar(1)}  100 %")
        local_only = (await state.get_data()).get("local_only", False)
        meetings.remember_mode(destination, local_only)
        task_id = await rq.add_task(message.from_user.id, destination)
    except Exception as error:
        logger.warning("Telegram upload failed (%s)", type(error).__name__)
        destination.unlink(missing_ok=True)
        destination.with_suffix(".local").unlink(missing_ok=True)
        await status.update("Не получилось принять файл. Пришлите его ещё раз.", home_kb())
        return
    task = meetings.enqueue(task_id, message.from_user.id, local_only)
    await state.clear()
    await follow_meeting(status, task, task_id, message.from_user.id)
