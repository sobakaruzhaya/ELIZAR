from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

PAGE_SIZE = 8


def button(text, action):
    return InlineKeyboardButton(text=text, callback_data=action)


def markup(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(row) for row in rows])


def menu_kb():
    return markup((button("Отправить запись", "download"), button("Мои встречи", "otchets")),
                  (button("Расшифровать без протокола", "download_local"),),
                  (button("Последняя встреча", "latest"), button("Как это работает", "help")))


def home_kb():
    return markup((button("В меню", "profile"),))


def upload_kb(local_only):
    other_mode = (button("Составить протокол", "download") if local_only
                  else button("Только расшифровка", "download_local"))
    return markup((other_mode,), (button("В меню", "profile"),))


def reports_kb(reports, page):
    last_page = max(0, (len(reports) - 1) // PAGE_SIZE)
    page = min(max(page, 0), last_page)
    start = page * PAGE_SIZE
    rows = [(button(f"Встреча №{report['id']}", f"idotchet_{report['id']}"),)
            for report in reports[start:start + PAGE_SIZE]]
    pages = []
    if page:
        pages.append(button("‹ Назад", f"otchets:{page - 1}"))
    if page < last_page:
        pages.append(button("Дальше ›", f"otchets:{page + 1}"))
    if pages:
        rows.append(tuple(pages))
    rows.append((button("В меню", "profile"),))
    return markup(*rows)
