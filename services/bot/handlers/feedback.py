"""Предложения по улучшению сервиса («💡 Предложить идею»).

Пользователь пишет идею текстом: она сохраняется в `feedbacks` и сразу
уходит администратору в Telegram. Раздел «💡 Идеи» админки бота показывает
накопленные предложения, чтобы мгновенное сообщение не потерялось среди
прочих, и позволяет отметить идею обработанной.

Меню зациклено: подсказка ввода редактирует текущее сообщение
(`remember_screen`), а после отправки в то же сообщение возвращается главное
меню (`show_saved_screen`).
"""

import logging
from html import escape

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import ADMIN_TG
from db.repositories import FeedbackRepository, UserRepository
from services.bot.keyboards import get_main_menu_kb
from services.bot.states import FeedbackState
from services.bot.utils.db_helpers import get_db_session
from services.bot.utils.navigation import (
    remember_screen,
    show_saved_screen,
    show_screen,
)

router = Router()
logger = logging.getLogger(__name__)

# Ограничения на текст предложения
MIN_TEXT_LENGTH = 5
MAX_TEXT_LENGTH = 2000

PROMPT_TEXT = (
    "💡 <b>Предложить идею</b>\n\n"
    "Напишите, что можно улучшить в Nux: неудобство, нехватка функции, ошибка. "
    "Одно сообщение — одно предложение.\n\n"
    "Отмена — /cancel"
)

TOO_SHORT_TEXT = (
    f"Слишком коротко — опишите идею хотя бы в {MIN_TEXT_LENGTH} символов."
)

TOO_LONG_TEXT = (
    f"Слишком длинно: максимум {MAX_TEXT_LENGTH} символов. "
    "Сократите и пришлите ещё раз."
)

SUCCESS_TEXT = (
    "✅ <b>Спасибо!</b>\n\n"
    "Предложение передано команде Nux — мы читаем все идеи.\n\n"
    "Шлите ещё, если появится что дополнить 👇"
)


def _cancel_kb():
    """Кнопка выхода из сценария ввода — в каждом меню есть «Назад»."""
    kb = InlineKeyboardBuilder()
    kb.button(text="🔙 Отмена", callback_data="back_to_menu")
    return kb.as_markup()


def _user_label(from_user) -> str:
    """Подпись автора для сообщения администратору."""
    if from_user.username:
        return f"@{escape(from_user.username)} (tg {from_user.id})"
    return f"{escape(from_user.full_name)} (tg {from_user.id})"


async def _notify_admin(message: Message, feedback) -> None:
    """Пересылает предложение администратору в Telegram.

    Идея уже сохранена в БД, поэтому ошибка отправки не должна ломать сценарий:
    предложение не дойдёт админу мгновенно, но останется в разделе «💡 Идеи».
    """
    from_user = message.from_user
    if not ADMIN_TG or from_user is None:
        return
    # Себе админ ничего не пересылает: идея уже видна в админском разделе.
    if str(from_user.id).strip() == str(ADMIN_TG).strip():
        return

    bot = message.bot
    if bot is None:
        return

    chat_id: int | str = str(ADMIN_TG).strip()
    if chat_id.lstrip("-").isdigit():
        chat_id = int(chat_id)

    text = (
        f"💡 <b>Новое предложение #{feedback.id}</b>\n\n"
        f"👤 {_user_label(from_user)}\n\n"
        f"{escape(feedback.message)}"
    )
    try:
        await bot.send_message(chat_id, text, parse_mode="HTML")
    except TelegramAPIError as exc:
        logger.warning(f"Не удалось переслать предложение администратору: {exc}")


async def _ask_feedback(callback: CallbackQuery, state: FSMContext) -> bool:
    """Показывает подсказку ввода в текущем сообщении-меню.

    Возвращает False, если пользователь не авторизован (ответ уже отправлен).
    """
    if not isinstance(callback.message, Message):
        await callback.answer()
        return False

    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
    if not user:
        await callback.answer("Авторизуйтесь через /start", show_alert=True)
        return False

    await remember_screen(state, callback.message)
    await show_screen(callback, PROMPT_TEXT, _cancel_kb())
    await state.set_state(FeedbackState.waiting_text)
    return True


@router.callback_query(lambda c: c.data == "feedback")
async def start_feedback(callback: CallbackQuery, state: FSMContext):
    if await _ask_feedback(callback, state):
        await callback.answer()


@router.message(Command("feedback"))
async def cmd_feedback(message: Message, state: FSMContext):
    """То же самое командой: подсказку отправляем новым сообщением."""
    from_user = message.from_user
    if from_user is None:
        return

    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, from_user.id)
    if not user:
        await message.answer("Авторизуйтесь через /start")
        return

    prompt = await message.answer(
        PROMPT_TEXT, parse_mode="HTML", reply_markup=_cancel_kb()
    )
    await remember_screen(state, prompt)
    await state.set_state(FeedbackState.waiting_text)


@router.message(FeedbackState.waiting_text)
async def save_feedback(message: Message, state: FSMContext):
    """Принимает текст идеи: сохраняет и пересылает администратору."""
    from_user = message.from_user
    text = (message.text or "").strip()
    if from_user is None:
        await state.clear()
        return

    if not text:
        await message.answer("Пришлите предложение текстом.")
        return
    if len(text) < MIN_TEXT_LENGTH:
        await message.answer(TOO_SHORT_TEXT)
        return
    if len(text) > MAX_TEXT_LENGTH:
        await message.answer(TOO_LONG_TEXT)
        return

    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, from_user.id)
        if not user:
            await message.answer("Авторизуйтесь через /start")
            await state.clear()
            return
        feedback = await FeedbackRepository.create(db, user.id, text)

    await _notify_admin(message, feedback)
    await show_saved_screen(
        state,
        message.bot,
        SUCCESS_TEXT,
        get_main_menu_kb(from_user.id),
        fallback=message,
    )
    await state.clear()
