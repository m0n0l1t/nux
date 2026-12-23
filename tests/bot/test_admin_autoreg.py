"""Тесты авторегистрации администратора по Telegram ID из ADMIN_TG."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.config import is_admin_telegram_id
from services.bot.handlers import start as start_module
from services.bot.handlers.start import _auto_register_admin


def _async_ctx(value):
    """Мок async-контекстного менеджера (для get_db_session)."""
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=value)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


def _command(args: str | None = None) -> SimpleNamespace:
    """Мок CommandObject: обычный /start без аргументов."""
    return SimpleNamespace(args=args)


@pytest.mark.parametrize(
    "admin_tg, telegram_id, expected",
    [
        ("424242", 424242, True),
        ("424242", "424242", True),
        ("424242", 111, False),
        ("", 424242, False),
        (None, 424242, False),
        ("424242", None, False),
    ],
)
def test_is_admin_telegram_id(mocker, admin_tg, telegram_id, expected):
    mocker.patch("core.config.ADMIN_TG", admin_tg)

    assert is_admin_telegram_id(telegram_id) is expected


async def test_auto_register_admin_creates_user_without_invite(mocker):
    db = AsyncMock()
    message = MagicMock()
    message.from_user.id = 424242
    message.from_user.username = "root"

    mocker.patch(
        "services.bot.handlers.start.UserRepository.get_by_username",
        AsyncMock(return_value=None),
    )
    create = mocker.patch(
        "services.bot.handlers.start.UserRepository.create_from_telegram",
        AsyncMock(return_value=MagicMock()),
    )

    user = await _auto_register_admin(db, message)

    assert user is not None
    create.assert_awaited_once()
    kwargs = create.await_args.kwargs
    assert kwargs["telegram_id"] == 424242
    assert kwargs["username"] == "root"
    assert kwargs["invite_code"] is None


async def test_auto_register_admin_falls_back_to_default_username(mocker):
    db = AsyncMock()
    message = MagicMock()
    message.from_user.id = 424242
    message.from_user.username = None

    mocker.patch(
        "services.bot.handlers.start.UserRepository.get_by_username",
        AsyncMock(return_value=None),
    )
    create = mocker.patch(
        "services.bot.handlers.start.UserRepository.create_from_telegram",
        AsyncMock(return_value=MagicMock()),
    )

    await _auto_register_admin(db, message)

    assert create.await_args.kwargs["username"] == "admin_424242"


async def test_auto_register_admin_returns_none_on_error(mocker):
    db = AsyncMock()
    message = MagicMock()
    message.from_user.id = 424242
    message.from_user.username = "root"

    mocker.patch(
        "services.bot.handlers.start.UserRepository.get_by_username",
        AsyncMock(return_value=None),
    )
    mocker.patch(
        "services.bot.handlers.start.UserRepository.create_from_telegram",
        AsyncMock(side_effect=RuntimeError("db down")),
    )

    assert await _auto_register_admin(db, message) is None


async def test_cmd_start_auto_registers_admin(mocker):
    db = AsyncMock()
    message = MagicMock()
    message.from_user.id = 424242
    message.from_user.username = "root"
    message.answer = AsyncMock()
    state = AsyncMock()

    admin = MagicMock(balance_stars=0.0, username="root", created_at=datetime(2026, 1, 1))

    mocker.patch("core.config.ADMIN_TG", "424242")
    mocker.patch(
        "services.bot.handlers.start.get_db_session", return_value=_async_ctx(db)
    )
    mocker.patch(
        "services.bot.handlers.start.UserRepository.get_by_telegram_id",
        AsyncMock(return_value=None),
    )
    mocker.patch(
        "services.bot.handlers.start.UserRepository.get_by_username",
        AsyncMock(return_value=None),
    )
    create = mocker.patch(
        "services.bot.handlers.start.UserRepository.create_from_telegram",
        AsyncMock(return_value=admin),
    )
    # Сводка по услугам не в фокусе этого теста — отдаём пустую строку
    mocker.patch.object(start_module, "services_summary", AsyncMock(return_value=""))

    await start_module.cmd_start(message, state, _command())

    create.assert_awaited_once()
    message.answer.assert_awaited_once()
    text = message.answer.await_args.args[0]
    assert "автоматически" in text
    state.clear.assert_awaited_once()


async def test_cmd_start_shows_invite_prompt_for_regular_user(mocker):
    db = AsyncMock()
    message = MagicMock()
    message.from_user.id = 999
    message.from_user.username = "regular"
    message.answer = AsyncMock()
    state = AsyncMock()

    mocker.patch("core.config.ADMIN_TG", "424242")
    mocker.patch(
        "services.bot.handlers.start.get_db_session", return_value=_async_ctx(db)
    )
    mocker.patch(
        "services.bot.handlers.start.UserRepository.get_by_telegram_id",
        AsyncMock(return_value=None),
    )
    create = mocker.patch(
        "services.bot.handlers.start.UserRepository.create_from_telegram",
        AsyncMock(return_value=MagicMock()),
    )

    await start_module.cmd_start(message, state, _command())

    create.assert_not_awaited()
    message.answer.assert_awaited_once()
    assert "инвайт" in message.answer.await_args.args[0].lower()
