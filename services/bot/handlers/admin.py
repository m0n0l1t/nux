import logging

from aiogram import Bot, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.bot.utils.navigation import show_screen

router = Router()
logger = logging.getLogger(__name__)


@router.callback_query(lambda c: c.data == "balance_bot")
async def show_balance_bot(callback: CallbackQuery, bot: Bot):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    try:
        star_amount = await bot.get_my_star_balance()
        text = f"⭐️ <b>Баланс бота</b>\n\nТекущий баланс: <b>{star_amount.amount}</b> ⭐️"
    except Exception as e:  # noqa: BLE001 - ошибка Telegram API не должна ломать меню
        logger.error(f"Не удалось получить баланс бота: {e}")
        await callback.answer("❌ Не удалось получить баланс бота", show_alert=True)
        return

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    await show_screen(callback, text, kb.as_markup())
    await callback.answer()
