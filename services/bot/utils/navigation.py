"""Навигация бота: одно сообщение-экран и пагинация списков.

Все меню редактируют сообщение, из которого пришёл callback, вместо отправки
нового — пользователь «ходит по кругу» в одном сообщении. Списки делятся на
страницы кнопками «‹ / ›», а сценарии с вводом текста запоминают сообщение-экран
и после ввода возвращают его к меню (`remember_screen` / `show_saved_screen`).
"""

import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

logger = logging.getLogger(__name__)

# Сколько элементов списка показывать на одной странице
PAGE_SIZE = 5

NOT_MODIFIED = "message is not modified"

# Ключи FSM-данных с сообщением-экраном текущего сценария
SCREEN_CHAT_ID_KEY = "screen_chat_id"
SCREEN_MESSAGE_ID_KEY = "screen_message_id"


def paginate(items: list, page: int, per_page: int = PAGE_SIZE) -> tuple[list, int, int]:
    """Делит список на страницы.

    Возвращает `(элементы страницы, номер страницы, всего страниц)`. Номер
    страницы нормализуется, чтобы устаревшая кнопка не привела к пустому экрану.
    """
    total_pages = max(1, -(-len(items) // per_page))
    page = max(0, min(page, total_pages - 1))
    start = page * per_page
    return items[start:start + per_page], page, total_pages


def page_from_callback(data: str) -> int:
    """Достаёт номер страницы из `callback_data` вида `prefix_2`."""
    try:
        return int(data.rsplit("_", 1)[-1])
    except (AttributeError, IndexError, ValueError):
        return 0


def pagination_row(prefix: str, page: int, total_pages: int) -> list[InlineKeyboardButton]:
    """Ряд кнопок переключения страниц. Пустой список, если страница одна."""
    if total_pages <= 1:
        return []
    row = []
    if page > 0:
        row.append(
            InlineKeyboardButton(text="‹ Назад", callback_data=f"{prefix}_{page - 1}")
        )
    row.append(
        InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop")
    )
    if page < total_pages - 1:
        row.append(
            InlineKeyboardButton(text="Вперёд ›", callback_data=f"{prefix}_{page + 1}")
        )
    return row


async def show_screen(
    callback: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> bool:
    """Показывает экран, редактируя сообщение с нажатой кнопкой.

    Возвращает `True`, если сообщение отредактировано. Если отредактировать
    нельзя (старое сообщение, медиа и т.п.) — отправляет новое, чтобы
    пользователь не остался без меню.
    """
    message = callback.message
    if not isinstance(message, Message):
        await callback.answer()
        return False

    try:
        await message.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)
    except TelegramBadRequest as e:
        if NOT_MODIFIED in str(e):
            return True
        logger.warning(f"Не удалось отредактировать меню, отправляю новое: {e}")
        await message.answer(text, parse_mode="HTML", reply_markup=reply_markup)
        return False
    return True


async def remember_screen(state: FSMContext, message: Message) -> None:
    """Запоминает сообщение-меню, чтобы вернуть его к экрану после ввода текста."""
    await state.update_data(
        {
            SCREEN_CHAT_ID_KEY: message.chat.id,
            SCREEN_MESSAGE_ID_KEY: message.message_id,
        }
    )


async def show_saved_screen(
    state: FSMContext,
    bot,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    fallback: Message | None = None,
) -> bool:
    """Перерисовывает ранее запомненное сообщение-экран.

    Используется в сценариях с вводом текста, где сообщение с меню было
    отредактировано под подсказку. Если запомненного сообщения нет или
    отредактировать его не удалось — пишет в `fallback` (сообщение пользователя).
    """
    data = await state.get_data()
    chat_id = data.get(SCREEN_CHAT_ID_KEY)
    message_id = data.get(SCREEN_MESSAGE_ID_KEY)

    if bot is not None and chat_id and message_id:
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup,
            )
            return True
        except TelegramBadRequest as e:
            if NOT_MODIFIED in str(e):
                return True
            logger.warning(f"Не удалось вернуть меню после ввода: {e}")

    if fallback is not None:
        await fallback.answer(text, parse_mode="HTML", reply_markup=reply_markup)
    return False
