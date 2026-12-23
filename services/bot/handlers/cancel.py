from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from db.repositories import UserRepository
from services.bot.handlers.menu import main_menu_text
from services.bot.keyboards import get_main_menu_kb
from services.bot.utils.db_helpers import get_db_session
from services.bot.utils.navigation import show_saved_screen
from services.bot.utils.summary import services_summary

router = Router()


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    """Отмена сценария с возвратом в главное меню в том же сообщении."""
    from_user = message.from_user
    if from_user is None:
        await state.clear()
        return
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, from_user.id)
        summary = await services_summary(db, user) if user else ""

    if user:
        await show_saved_screen(
            state,
            message.bot,
            main_menu_text(user, summary),
            get_main_menu_kb(from_user.id),
            fallback=message,
        )
    else:
        await message.answer("✅ Операция отменена. Используйте /menu")
    await state.clear()
