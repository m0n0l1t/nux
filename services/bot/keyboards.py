from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import ADMIN_TG


def get_main_menu_kb(tid: int) -> InlineKeyboardMarkup:
    """Главное меню с эмодзи"""
    kb = InlineKeyboardBuilder()

    if str(tid) == ADMIN_TG:
        kb.button(text="🛠 Админка", callback_data="admin_panel")

    kb.button(text="🗂 Мои услуги", callback_data="my_services")
    kb.button(text="💳 Донат", callback_data="donate")
    kb.button(text="📱 Мобильный", callback_data="vless")
    kb.button(text="💻 Компьютер", callback_data="wg")
    kb.button(text="🎫 Инвайты", callback_data="invites")
    kb.button(text="💡 Предложить идею", callback_data="feedback")
    kb.adjust(2)
    return kb.as_markup()

def get_back_kb(callback_data: str = "back_to_menu") -> InlineKeyboardMarkup:
    """Кнопка Назад"""
    kb = InlineKeyboardBuilder()
    kb.button(text="🔙 Назад", callback_data=callback_data)
    return kb.as_markup()

def get_wg_options() -> InlineKeyboardMarkup:
    """Кнопки раздела «Компьютер» (конфиги AmneziaWG)."""
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Создать новый конфиг", callback_data="wg_create")
    kb.button(text="💻 Список существующих", callback_data="wg_list")
    kb.button(text="📖 Инструкция", callback_data="help_guard")
    kb.button(text="📋 Тарифы и цены", callback_data="tariffs")
    kb.button(text="🔙 Назад в меню", callback_data="back_to_menu")
    kb.adjust(1)
    return kb.as_markup()


def get_vless_options() -> InlineKeyboardMarkup:
    """Кнопки раздела «Мобильный» (подписки Remnawave)."""
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Создать подписку", callback_data="vless_create")
    kb.button(text="📋 Мои подписки", callback_data="vless_list")
    kb.button(text="📖 Инструкция", callback_data="help_vless")
    kb.button(text="📋 Тарифы и цены", callback_data="tariffs")
    kb.button(text="🔙 Назад в меню", callback_data="back_to_menu")
    kb.adjust(1)
    return kb.as_markup()