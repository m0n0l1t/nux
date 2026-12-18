"""Тесты бота. Telegram и БД не используются — всё через моки."""

from unittest.mock import MagicMock

from aiogram.types import InlineKeyboardMarkup

from services.bot import handlers
from services.bot.handlers import register_all_handlers
from services.bot.keyboards import get_back_kb, get_main_menu_kb, get_wg_options

HANDLER_MODULES = [
    handlers.admin,
    handlers.balance,
    handlers.cancel,
    handlers.chat_member,
    handlers.instructions,
    handlers.invites,
    handlers.menu,
    handlers.services,
    handlers.start,
]


def _callbacks(markup: InlineKeyboardMarkup) -> set[str]:
    return {
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    }


def test_register_all_handlers_includes_every_router():
    dp = MagicMock(spec=["include_router"])

    register_all_handlers(dp)

    assert dp.include_router.call_count == len(HANDLER_MODULES)


def test_each_handler_module_exposes_router():
    for module in HANDLER_MODULES:
        assert hasattr(module, "router"), module.__name__


def test_main_menu_keyboard_callbacks():
    markup = get_main_menu_kb(tid=123456)

    assert isinstance(markup, InlineKeyboardMarkup)
    assert {"balance", "topup", "wg", "instructions", "invites", "create_invite", "tariffs"} <= _callbacks(markup)


def test_main_menu_has_no_admin_button_for_regular_user():
    markup = get_main_menu_kb(tid=123456)

    assert "balance_bot" not in _callbacks(markup)


def test_main_menu_adds_admin_button_for_admin(mocker):
    mocker.patch("services.bot.keyboards.ADMIN_TG", "424242")

    markup = get_main_menu_kb(tid=424242)

    assert "balance_bot" in _callbacks(markup)


def test_back_keyboard_default_callback():
    markup = get_back_kb()

    assert _callbacks(markup) == {"back_to_menu"}


def test_back_keyboard_custom_callback():
    markup = get_back_kb("custom_back")

    assert _callbacks(markup) == {"custom_back"}


def test_wg_options_keyboard():
    markup = get_wg_options()

    assert {"wg_create", "wg_list", "back_to_menu"} == _callbacks(markup)
