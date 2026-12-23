from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from db.repositories import UserRepository
from services.bot.handlers.start import cmd_start
from services.bot.keyboards import get_main_menu_kb
from services.bot.utils.db_helpers import get_db_session
from services.bot.utils.navigation import show_screen
from services.bot.utils.summary import services_summary

router = Router()


def main_menu_text(user, summary: str = "") -> str:
    """Текст главного меню. Используется и при возврате из любого раздела.

    `summary` — необязательная строка-сводка по услугам (см. `services_summary`),
    которую показываем в шапке меню.
    """
    text = (
        f"📱 <b>Главное меню</b>\n"
        f"👤 Пользователь: <b>{user.username}</b>"
    )
    if summary:
        text = f"{text}\n{summary}"
    return text


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext):
    from_user = message.from_user
    if from_user is None:
        return
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, from_user.id)
        if not user:
            await cmd_start(message, state)
            return
        summary = await services_summary(db, user)
        await message.answer(
            main_menu_text(user, summary),
            parse_mode="HTML",
            reply_markup=get_main_menu_kb(from_user.id),
        )
    await state.clear()


@router.callback_query(lambda c: c.data == "back_to_menu")
async def back_to_menu(callback: CallbackQuery, state: FSMContext):
    """Возврат в главное меню — редактирует текущее сообщение."""
    await state.clear()
    from_user = callback.from_user
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return
        summary = await services_summary(db, user)
    await show_screen(
        callback,
        main_menu_text(user, summary),
        get_main_menu_kb(from_user.id),
    )
    await callback.answer()


@router.callback_query(lambda c: c.data == "noop")
async def noop(callback: CallbackQuery):
    """Служебная кнопка-заглушка (например, счётчик страниц)."""
    await callback.answer()
