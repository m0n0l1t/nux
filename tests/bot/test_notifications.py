"""Тесты уведомлений о скором окончании подписки. Сеть и БД не используются."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError

from services.bot import notifications


def _async_ctx(value):
    """Мок async-контекстного менеджера (для AsyncSessionLocal)."""
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=value)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


def _service(
    days: int = 2,
    telegram_id: int | None = 42,
    name: str = "Хитрый Барсук",
    service_id: int = 1,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=service_id,
        name=name,
        # +1 час, чтобы `days_left` гарантированно вернул `days`
        expiration_date=datetime.now() + timedelta(days=days, hours=1),
        user=SimpleNamespace(telegram_id=telegram_id),
    )


def _bot() -> MagicMock:
    bot = MagicMock()
    bot.send_message = AsyncMock()
    return bot


def _patch_db(mocker, services: list[SimpleNamespace]) -> MagicMock:
    mocker.patch.object(
        notifications, "AsyncSessionLocal", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        notifications.ServiceRepository,
        "get_expiring",
        AsyncMock(return_value=services),
    )
    return mocker.patch.object(
        notifications.ServiceRepository, "mark_expiry_notified", AsyncMock()
    )


# ---- Текст уведомления ----

def test_notice_text_mentions_days_left():
    text = notifications.expiry_notice_text(_service(days=2))

    assert "Подписка заканчивается" in text
    assert "2</b> дня" in text


def test_notice_text_uses_correct_plural_forms():
    assert "1</b> день" in notifications.expiry_notice_text(_service(days=1))
    assert "5</b> дней" in notifications.expiry_notice_text(_service(days=5))
    assert "11</b> дней" in notifications.expiry_notice_text(_service(days=11))


def test_notice_text_for_last_day():
    """Меньше суток — дней уже 0, но подписка ещё жива."""
    text = notifications.expiry_notice_text(_service(days=0))

    assert "меньше суток" in text


def test_notice_text_escapes_service_name():
    text = notifications.expiry_notice_text(_service(name="<b>взлом"))

    assert "&lt;b&gt;взлом" in text


def test_notice_keyboard_has_renew_and_services():
    markup = notifications.expiry_notice_kb(7)

    callbacks = {
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
    }
    assert callbacks == {"renew_service_7", "my_services"}


# ---- Отправка уведомлений ----

async def test_notifier_sends_notice_and_marks_service(mocker):
    mark = _patch_db(mocker, [_service()])
    bot = _bot()

    sent = await notifications.notify_expiring_services(bot)

    assert sent == 1
    assert bot.send_message.await_args.args[0] == 42
    assert "Подписка заканчивается" in bot.send_message.await_args.args[1]
    mark.assert_awaited_once()


async def test_notifier_skips_service_without_telegram(mocker):
    mark = _patch_db(mocker, [_service(telegram_id=None)])
    bot = _bot()

    sent = await notifications.notify_expiring_services(bot)

    assert sent == 0
    bot.send_message.assert_not_awaited()
    mark.assert_not_awaited()


async def test_notifier_marks_service_when_user_blocked_bot(mocker):
    """Заблокировавший бота пользователь не должен ломать цикл уведомлений."""
    mark = _patch_db(mocker, [_service()])
    bot = _bot()
    bot.send_message = AsyncMock(
        side_effect=TelegramForbiddenError(MagicMock(), "bot was blocked by the user")
    )

    sent = await notifications.notify_expiring_services(bot)

    assert sent == 0
    mark.assert_awaited_once()


async def test_notifier_retries_after_telegram_error(mocker):
    """Временная ошибка Telegram — сервис не помечаем, повторим позже."""
    mark = _patch_db(mocker, [_service()])
    bot = _bot()
    bot.send_message = AsyncMock(
        side_effect=TelegramAPIError(MagicMock(), "Too Many Requests")
    )

    sent = await notifications.notify_expiring_services(bot)

    assert sent == 0
    mark.assert_not_awaited()


async def test_expiry_notifier_loop_propagates_cancel(mocker):
    notify = mocker.patch.object(
        notifications,
        "notify_expiring_services",
        AsyncMock(side_effect=asyncio.CancelledError),
    )

    with pytest.raises(asyncio.CancelledError):
        await notifications.run_expiry_notifier(_bot())

    notify.assert_awaited_once()


async def test_expiry_notifier_survives_database_error(mocker):
    """Упавшая проверка не должна убивать фоновую задачу."""
    notify = mocker.patch.object(
        notifications,
        "notify_expiring_services",
        AsyncMock(side_effect=[RuntimeError("db down"), asyncio.CancelledError]),
    )
    sleep = mocker.patch("asyncio.sleep", AsyncMock())

    with pytest.raises(asyncio.CancelledError):
        await notifications.run_expiry_notifier(_bot())

    assert notify.await_count == 2
    sleep.assert_awaited_once()
