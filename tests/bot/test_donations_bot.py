"""Тесты раздела оплаты через DonationAlerts в боте."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import InlineKeyboardMarkup, Message

from core import config as config_module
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


def _plan(days: int = 30, amount: float = 100.0) -> dict:
    return {"id": f"{days}d", "days": days, "amount": amount, "currency": "RUB"}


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
        "service_id": 7,
        "code": "NUX-1A2B3C4D",
        "amount": 100.0,
        "currency": "RUB",
        "days": 30,
        "credited_days": None,
        "status": "pending",
        "external_id": None,
        "message": None,
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


async def test_donate_screen_lists_plans(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(donate_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        donate_module,
        "DONATION_ALERTS_PLANS",
        [_plan(30, 100.0), _plan(90, 250.0)],
    )
    callback = _callback("donate")

    await donate_module.show_donation_plans(callback)

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert {"donate_plan_30d", "donate_plan_90d", "back_to_menu"} <= callbacks
    callback.answer.assert_awaited_once()


async def test_donate_disabled_alerts(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(donate_module, "DONATION_ALERTS_ENABLED", False)
    callback = _callback("donate")

    await donate_module.show_donation_plans(callback)

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_choose_plan_without_services_alerts(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(config_module, "DONATION_ALERTS_PLANS", [_plan()])
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        donate_module.ServiceRepository, "get_by_user", AsyncMock(return_value=[])
    )
    create = mocker.patch.object(
        donate_module.DonationRepository, "create_intent", AsyncMock()
    )
    callback = _callback("donate_plan_30d")

    await donate_module.choose_plan(callback)

    edit.assert_not_awaited()
    create.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_choose_plan_single_service_shows_code(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(config_module, "DONATION_ALERTS_PLANS", [_plan()])
    mocker.patch.object(
        donate_module, "DONATION_ALERTS_DONATION_URL", "https://www.donation.alerts/nux"
    )
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        donate_module.ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(7)]),
    )
    create = mocker.patch.object(
        donate_module.DonationRepository,
        "create_intent",
        AsyncMock(return_value=_payment()),
    )
    callback = _callback("donate_plan_30d")

    await donate_module.choose_plan(callback)

    create.assert_awaited_once()
    assert create.await_args.args[1] == 1
    assert create.await_args.args[2] == 7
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


async def test_choose_plan_multiple_services_asks_target(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(config_module, "DONATION_ALERTS_PLANS", [_plan()])
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        donate_module.ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(1), _service(2)]),
    )
    create = mocker.patch.object(
        donate_module.DonationRepository, "create_intent", AsyncMock()
    )
    callback = _callback("donate_plan_30d")

    await donate_module.choose_plan(callback)

    create.assert_not_awaited()
    assert "К какой услуге" in edit.await_args.args[0]
    assert {"donate_svc_30d_1", "donate_svc_30d_2"} <= _callbacks(
        edit.await_args.kwargs["reply_markup"]
    )


async def test_choose_service_creates_intent(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(config_module, "DONATION_ALERTS_PLANS", [_plan()])
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    get_service = mocker.patch.object(
        donate_module.ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(7)),
    )
    create = mocker.patch.object(
        donate_module.DonationRepository,
        "create_intent",
        AsyncMock(return_value=_payment()),
    )
    callback = _callback("donate_svc_30d_7")

    await donate_module.choose_service(callback)

    get_service.assert_awaited_once()
    assert get_service.await_args.args[1] == 7
    create.assert_awaited_once()
    assert "NUX-1A2B3C4D" in edit.await_args.args[0]


async def test_choose_service_reports_missing_service(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(config_module, "DONATION_ALERTS_PLANS", [_plan()])
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        donate_module.ServiceRepository, "get_by_id", AsyncMock(return_value=None)
    )
    create = mocker.patch.object(
        donate_module.DonationRepository, "create_intent", AsyncMock()
    )
    callback = _callback("donate_svc_30d_7")

    await donate_module.choose_service(callback)

    edit.assert_not_awaited()
    create.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_check_payment_success_shows_expiration(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        donate_module.DonationRepository, "get_by_id", AsyncMock(return_value=_payment())
    )
    verify = mocker.patch.object(
        donate_module.DonationRepository,
        "verify",
        AsyncMock(return_value=_payment(status="success")),
    )
    mocker.patch.object(
        donate_module.ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(7, expiration_date=datetime(2026, 5, 1))),
    )
    callback = _callback("donate_check_5")

    await donate_module.check_payment(callback)

    verify.assert_awaited_once()
    text = edit.await_args.args[0]
    assert "Оплата получена" in text
    assert "01.05.2026" in text
    assert callback.answer.await_args.args[0] == "✅ Оплата зачислена"


async def test_check_payment_not_found_alerts(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        donate_module.DonationRepository, "get_by_id", AsyncMock(return_value=_payment())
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
    mocker.patch.object(
        donate_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        donate_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        donate_module.DonationRepository, "get_by_id", AsyncMock(return_value=_payment())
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
