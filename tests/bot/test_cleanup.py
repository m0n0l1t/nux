"""Тесты удаления просроченных услуг. Сеть и БД не используются."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError

from services.bot import cleanup


def _async_ctx(value):
    """Мок async-контекстного менеджера (для AsyncSessionLocal)."""
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=value)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


def _service(
    telegram_id: int | None = 42,
    name: str = "Хитрый Барсук",
    service_id: int = 1,
    service_type: str = "wireguard",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=service_id,
        name=name,
        service_type=service_type,
        # Срок уже истёк — услуга подлежит удалению
        expiration_date=datetime.now() - timedelta(days=1),
        user=SimpleNamespace(telegram_id=telegram_id),
    )


def _bot() -> MagicMock:
    bot = MagicMock()
    bot.send_message = AsyncMock()
    return bot


def _patch_db(mocker, services: list[SimpleNamespace]) -> MagicMock:
    mocker.patch.object(
        cleanup, "AsyncSessionLocal", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        cleanup.ServiceRepository,
        "get_expired",
        AsyncMock(return_value=services),
    )
    return mocker.patch.object(
        cleanup.ServiceManager, "delete_service", AsyncMock()
    )


# ---- Текст и клавиатура уведомления ----

def test_deletion_text_mentions_removal_and_name():
    text = cleanup.expired_deletion_text("Хитрый Барсук")

    assert "Услуга удалена" in text
    assert "Хитрый Барсук" in text
    assert "истёк" in text


def test_deletion_text_escapes_service_name():
    text = cleanup.expired_deletion_text("<b>взлом")

    assert "&lt;b&gt;взлом" in text


def test_deletion_keyboard_returns_to_menu():
    markup = cleanup.expired_deletion_kb()

    callbacks = {
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
    }
    assert callbacks == {"back_to_menu"}


# ---- Удаление и уведомления ----

async def test_cleanup_deletes_service_and_notifies(mocker):
    delete = _patch_db(mocker, [_service()])
    bot = _bot()

    deleted = await cleanup.delete_expired_services(bot)

    assert deleted == 1
    delete.assert_awaited_once()
    assert bot.send_message.await_args.args[0] == 42
    assert "Услуга удалена" in bot.send_message.await_args.args[1]


async def test_cleanup_works_without_bot(mocker):
    delete = _patch_db(mocker, [_service()])

    deleted = await cleanup.delete_expired_services(None)

    assert deleted == 1
    delete.assert_awaited_once()


async def test_cleanup_deletes_without_notifying_when_no_telegram(mocker):
    _patch_db(mocker, [_service(telegram_id=None)])
    bot = _bot()

    deleted = await cleanup.delete_expired_services(bot)

    assert deleted == 1
    bot.send_message.assert_not_awaited()


async def test_cleanup_continues_after_delete_error(mocker):
    """Одна упавшая услуга не должна останавливать удаление остальных."""
    first = _service(service_id=1)
    second = _service(service_id=2)
    mocker.patch.object(
        cleanup, "AsyncSessionLocal", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        cleanup.ServiceRepository, "get_expired", AsyncMock(return_value=[first, second])
    )
    delete = mocker.patch.object(
        cleanup.ServiceManager,
        "delete_service",
        AsyncMock(side_effect=[RuntimeError("amnesia down"), None]),
    )
    bot = _bot()

    deleted = await cleanup.delete_expired_services(bot)

    assert deleted == 1
    assert delete.await_count == 2
    # Уведомление уходит только по удалённой (второй) услуге
    bot.send_message.assert_awaited_once()


async def test_cleanup_survives_blocked_bot(mocker):
    """Заблокировавший бота пользователь не должен ломать цикл удаления."""
    _patch_db(mocker, [_service()])
    bot = _bot()
    bot.send_message = AsyncMock(
        side_effect=TelegramForbiddenError(MagicMock(), "bot was blocked by the user")
    )

    deleted = await cleanup.delete_expired_services(bot)

    assert deleted == 1


async def test_cleanup_survives_telegram_error(mocker):
    """Временная ошибка Telegram: услуга удалена, цикл продолжается."""
    _patch_db(mocker, [_service()])
    bot = _bot()
    bot.send_message = AsyncMock(
        side_effect=TelegramAPIError(MagicMock(), "Too Many Requests")
    )

    deleted = await cleanup.delete_expired_services(bot)

    assert deleted == 1


# ---- Фоновый цикл ----

async def test_cleanup_loop_propagates_cancel(mocker):
    run = mocker.patch.object(
        cleanup,
        "delete_expired_services",
        AsyncMock(side_effect=asyncio.CancelledError),
    )

    with pytest.raises(asyncio.CancelledError):
        await cleanup.run_expired_cleanup(_bot())

    run.assert_awaited_once()


async def test_cleanup_loop_survives_database_error(mocker):
    """Упавшая проверка не должна убивать фоновую задачу."""
    run = mocker.patch.object(
        cleanup,
        "delete_expired_services",
        AsyncMock(side_effect=[RuntimeError("db down"), asyncio.CancelledError]),
    )
    sleep = mocker.patch("asyncio.sleep", AsyncMock())

    with pytest.raises(asyncio.CancelledError):
        await cleanup.run_expired_cleanup(_bot())

    assert run.await_count == 2
    sleep.assert_awaited_once()
