from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from db.repositories import UserRepository
from services.bot.handlers.start import cmd_start
from services.bot.keyboards import get_main_menu_kb
from services.bot.utils.db_helpers import get_db_session

router = Router()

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
        await message.answer(
            f"👋 <b>Главное меню</b>\nПользователь: {user.username}",
            parse_mode="HTML",
            reply_markup=get_main_menu_kb(from_user.id)
        )
    await state.clear()

@router.callback_query(lambda c: c.data == "back_to_menu")
async def back_to_menu(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    from_user = callback.message.from_user
    if from_user is None:
        await callback.answer()
        return
    await callback.message.edit_text(
        "📱 <b>Главное меню</b>",
        parse_mode="HTML",
        reply_markup=get_main_menu_kb(from_user.id)
    )
    await callback.answer()