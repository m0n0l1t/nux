"""Тесты раздела оплаты через DonationAlerts в боте.

Оплата считается по числу услуг: один донат покрывает все услуги сразу.
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import InlineKeyboardMarkup, Message

from services.bot.handlers import donations as donate_module


def _callbacks(markup: InlineKeyboardMarkup) -> set[str]:
    return {
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    }


def _async_ctx(value):
    """Мок async-контекстного менеджера (для get_db_session)."""
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=value)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


def _callback(data: str, tg_id: int = 42) -> MagicMock:
    callback = MagicMock()
    callback.message = Message.model_construct(message_id=10)
    callback.from_user = MagicMock(id=tg_id)
    callback.answer = AsyncMock()
    callback.data = data
    return callback


def _service(service_id: int, **kwargs) -> SimpleNamespace:
    base = {
        "id": service_id,
        "user_id": 1,
        "name": f"Услуга {service_id}",
        "service_type": "wireguard",
        "is_active": True,
        "expiration_date": datetime(2026, 1, 1),
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


def _payment(**kwargs) -> SimpleNamespace:
    base = {
        "id": 5,
        "user_id": 1,
        "service_id": None,
        "all_services": True,
        "code": "NUX-1A2B3C4D",
        "amount": 250.0,
        "currency": "RUB",
        "days": 30,
        "credited_days": None,
        "status": "pending",
        "external_id": None,
        "message": None,
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


def _mock_user(mocker, user=None):
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    return mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=user if user is not None else MagicMock(id=1)),
    )


async def test_donate_screen_shows_summary(mocker):
    """Сводка: сумма считается по числу услуг, а не по фиксированному тарифу."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(donate_module, "DONATION_ALERTS_ENABLED", True)
    _mock_user(mocker)
    mocker.patch.object(
        donate_module.ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(1), _service(2), _service(3)]),
    )
    callback = _callback("donate")

    await donate_module.show_donation_summary(callback)

    text = edit.await_args.args[0]
    assert "Услуг: <b>3</b>" in text
    assert "К оплате" in text
    # 250 ₽ за услугу × 3 услуги
    assert "750" in text
    assert {"donate_pay", "back_to_menu"} <= _callbacks(
        edit.await_args.kwargs["reply_markup"]
    )
    callback.answer.assert_awaited_once()


async def test_donate_disabled_alerts(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(donate_module, "DONATION_ALERTS_ENABLED", False)
    callback = _callback("donate")

    await donate_module.show_donation_summary(callback)

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_donate_without_services_alerts(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(donate_module, "DONATION_ALERTS_ENABLED", True)
    _mock_user(mocker)
    mocker.patch.object(
        donate_module.ServiceRepository, "get_by_user", AsyncMock(return_value=[])
    )
    callback = _callback("donate")

    await donate_module.show_donation_summary(callback)

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_create_donation_covers_all_services(mocker):
    """Платёж создаётся на все услуги: в интент уходит их число."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        donate_module, "DONATION_ALERTS_DONATION_URL", "https://www.donation.alerts/nux"
    )
    _mock_user(mocker)
    mocker.patch.object(
        donate_module.ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(1), _service(2)]),
    )
    create = mocker.patch.object(
        donate_module.DonationRepository,
        "create_intent",
        AsyncMock(return_value=_payment(amount=500.0)),
    )
    callback = _callback("donate_pay")

    await donate_module.create_donation(callback)

    create.assert_awaited_once()
    assert create.await_args.args[1] == 1
    assert create.await_args.args[2] == 2
    text = edit.await_args.args[0]
    assert "NUX-1A2B3C4D" in text
    assert "Проверить оплату" in text
    markup = edit.await_args.kwargs["reply_markup"]
    assert "donate_check_5" in _callbacks(markup)
    # Ссылка на донаты — URL-кнопкой
    urls = {b.url for row in markup.inline_keyboard for b in row if b.url}
    assert "https://www.donation.alerts/nux" in urls
    # И ссылка на страницу оплаты, где статус проверяется автоматически
    assert any(url.endswith("/donations/pay/NUX-1A2B3C4D") for url in urls)
    callback.answer.assert_awaited_once()


async def test_create_donation_without_services_alerts(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    _mock_user(mocker)
    mocker.patch.object(
        donate_module.ServiceRepository, "get_by_user", AsyncMock(return_value=[])
    )
    create = mocker.patch.object(
        donate_module.DonationRepository, "create_intent", AsyncMock()
    )
    callback = _callback("donate_pay")

    await donate_module.create_donation(callback)

    edit.assert_not_awaited()
    create.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_check_payment_success_updates_all_services(mocker):
    """Платёж за все услуги: показываем, скольким услугам добавили дни."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    _mock_user(mocker)
    mocker.patch.object(
        donate_module.DonationRepository,
        "get_by_id",
        AsyncMock(return_value=_payment()),
    )
    verify = mocker.patch.object(
        donate_module.DonationRepository,
        "verify",
        AsyncMock(return_value=_payment(status="success", credited_days=30)),
    )
    mocker.patch.object(
        donate_module.ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(1), _service(2)]),
    )
    callback = _callback("donate_check_5")

    await donate_module.check_payment(callback)

    verify.assert_awaited_once()
    text = edit.await_args.args[0]
    assert "Оплата получена" in text
    assert "каждой услуге" in text
    assert "Услуг обновлено: <b>2</b>" in text
    assert callback.answer.await_args.args[0] == "✅ Оплата зачислена"


async def test_check_payment_legacy_service_shows_expiration(mocker):
    """Старые платежи за одну услугу продолжают работать как раньше."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    _mock_user(mocker)
    legacy = _payment(all_services=False, service_id=7)
    mocker.patch.object(
        donate_module.DonationRepository, "get_by_id", AsyncMock(return_value=legacy)
    )
    mocker.patch.object(
        donate_module.DonationRepository,
        "verify",
        AsyncMock(return_value=_payment(all_services=False, service_id=7, status="success")),
    )
    mocker.patch.object(
        donate_module.ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(7, expiration_date=datetime(2026, 5, 1))),
    )
    callback = _callback("donate_check_5")

    await donate_module.check_payment(callback)

    text = edit.await_args.args[0]
    assert "Оплата получена" in text
    assert "01.05.2026" in text


async def test_check_payment_not_found_alerts(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    _mock_user(mocker)
    mocker.patch.object(
        donate_module.DonationRepository,
        "get_by_id",
        AsyncMock(return_value=_payment()),
    )
    mocker.patch.object(
        donate_module.DonationRepository, "verify", AsyncMock(return_value=_payment())
    )
    callback = _callback("donate_check_5")

    await donate_module.check_payment(callback)

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_check_payment_survives_api_failure(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    _mock_user(mocker)
    mocker.patch.object(
        donate_module.DonationRepository,
        "get_by_id",
        AsyncMock(return_value=_payment()),
    )
    mocker.patch.object(
        donate_module.DonationRepository,
        "verify",
        AsyncMock(side_effect=RuntimeError("api down")),
    )
    callback = _callback("donate_check_5")

    await donate_module.check_payment(callback)

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True
