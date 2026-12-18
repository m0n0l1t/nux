import logging

from aiogram import Bot, Router
from aiogram.types import CallbackQuery, Message

router = Router()
logger = logging.getLogger(__name__)

@router.callback_query(lambda c: c.data == "balance_bot")
async def show_balance_bot(callback: CallbackQuery, bot: Bot):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    # Получаем баланс Stars
    star_amount = await bot.get_my_star_balance()

    # Отправляем ответ пользователю
    await callback.message.answer(f"Текущий баланс бота: {star_amount.amount} ⭐️")