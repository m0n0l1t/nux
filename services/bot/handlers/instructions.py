from aiogram import Router
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.bot.keyboards import get_back_kb
from services.bot.utils.navigation import show_screen

router = Router()


@router.callback_query(lambda c: c.data == "instructions")
async def show_instructions(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="🌐 NuxVLESS", callback_data="help_vless")
    kb.button(text="🔐 NuxGuard", callback_data="help_guard")
    kb.button(text="⭐️ Оплата", callback_data="help_payment")
    kb.button(text="🔙 Назад", callback_data="back_to_menu")
    kb.adjust(2)
    await show_screen(
        callback,
        "📖 <b>Инструкции</b>\n\nВыберите тему:",
        kb.as_markup(),
    )
    await callback.answer()


@router.callback_query(lambda c: c.data == "help_vless")
async def help_vless(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    text = (
        "🌐 <b>NuxVLESS (Remnawave)</b>\n\n"
        "<b>Как получить подписку:</b>\n"
        "1️⃣ /menu → '🌐 NuxVLESS'\n"
        "2️⃣ Нажмите '➕ Создать подписку'\n"
        "3️⃣ Откройте ссылку на подписку — она готова к импорту\n\n"
        "<b>Как подключиться:</b>\n"
        "• Android/iOS: v2rayTun, Hiddify, Streisand\n"
        "• Windows/macOS/Linux: v2rayN, Hiddify, Nekoray\n"
        "• Добавьте ссылку как подписку и обновите конфиги\n\n"
        "<b>Важно:</b>\n"
        "✅ Одна подписка на все устройства\n"
        "✅ Список и удаление — в разделе NuxVLESS"
    )
    await show_screen(callback, text, get_back_kb("instructions"))
    await callback.answer()


@router.callback_query(lambda c: c.data == "help_guard")
async def help_guard(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    text = (
        "🔐 <b>NuxGuard (WireGuard)</b>\n\n"
        "<b>Как создать:</b>\n"
        "1️⃣ Войдите в личный кабинет или бота\n"
        "2️⃣ Нажмите '➕ Создать'\n"
        "3️⃣ Скачайте конфиг — название придумаем сами\n\n"
        "<b>Как подключить:</b>\n"
        "• Windows/macOS/Linux: WireGuard клиент\n"
        "• Android/iOS: AmneziaWG или WireGuard приложение\n"
        "• Импортируйте .conf файл и подключитесь\n\n"
        "<b>Стоимость:</b>\n"
        "💰 3 ⭐️/мес за услугу\n"
        "✅ Безлимитный трафик\n"
        "✅ Автопродление при наличии баланса"
    )
    await show_screen(callback, text, get_back_kb("instructions"))
    await callback.answer()


@router.callback_query(lambda c: c.data == "help_payment")
async def help_payment(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    text = (
        "⭐️ <b>Оплата и баланс</b>\n\n"
        "<b>Как пополнить:</b>\n"
        "1️⃣ /menu → '⭐️ Пополнить'\n"
        "2️⃣ Выберите пакет звёзд\n"
        "3️⃣ Оплатите через Telegram\n\n"
        "<b>Автопродление:</b>\n"
        "• Проверка каждые 6 часов\n"
        "• Баланс ≥ 3 ⭐️ — услуга продлевается\n"
        "• Баланс = 0 ⭐️ — услуга деактивируется\n\n"
        "<b>Тарифы:</b>\n"
        "🔐 NuxGuard: 3 ⭐️/мес\n"
        "🌐 NuxVLESS: по запросу у администратора"
    )
    await show_screen(callback, text, get_back_kb("instructions"))
    await callback.answer()
