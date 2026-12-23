"""Тесты оплаты через DonationAlerts. Внешний API и репозитории замоканы."""

import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from db.models import DonationPayment, Service
from db.repositories import (
    DonationRepository,
    DonationTokenRepository,
    ServiceRepository,
)
from db.repositories import donation as donation_repo_module
from routers import donations as donations_module
from services.donation_alerts import client as donation_client_module


def _payment(**kwargs) -> DonationPayment:
    values = {
        "id": 5,
        "user_id": 1,
        "service_id": 3,
        "code": "NUX-1A2B3C4D",
        "amount": 100.0,
        "currency": "RUB",
        "days": 30,
        "status": "pending",
        "external_id": None,
        "message": None,
        "created_at": datetime(2026, 1, 1),
        "completed_at": None,
    }
    values.update(kwargs)
    return DonationPayment(**values)


def _service(**kwargs) -> Service:
    values = {
        "id": 3,
        "user_id": 1,
        "service_type": "wireguard",
        "name": "Услуга",
        "expiration_date": datetime(2026, 1, 1),
        "is_active": True,
        "expiry_notified_at": None,
        "updated_at": None,
    }
    values.update(kwargs)
    return Service(**values)


def _donation(**kwargs) -> SimpleNamespace:
    base = {
        "id": 77,
        "message": "оплата NUX-1A2B3C4D",
        "amount": 100.0,
        "currency": "RUB",
        "created_at": None,
        "username": "donator",
        "name": "Донат",
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


@pytest.fixture(autouse=True)
def _reset_check_cooldown():
    """Пауза между проверками живёт в памяти модуля — сбрасываем между тестами."""
    donations_module._last_check.clear()
    yield
    donations_module._last_check.clear()


# ---- Тарифы ----

async def test_plans_returns_configured_tariffs(client, mocker):
    mocker.patch.object(
        ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(), _service(id=4)]),
    )

    response = await client.get("/donations/plans")

    assert response.status_code == 200
    data = response.json()
    assert isinstance(data["enabled"], bool)
    assert data["currency"]
    assert data["services_count"] == 2
    plan = data["plans"][0]
    assert {"id", "days", "amount", "currency"} <= plan.keys()
    assert plan["days"] > 0
    # Сумма считается по числу услуг: цена за услугу × 2
    assert plan["amount"] == data["price_per_service"] * 2


async def test_plans_without_services_has_no_plan(client, mocker):
    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[])
    )

    response = await client.get("/donations/plans")

    assert response.status_code == 200
    data = response.json()
    assert data["services_count"] == 0
    assert data["plans"] == []


# ---- Создание платежа ----

async def test_intent_returns_code_and_link(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        donations_module,
        "DONATION_ALERTS_DONATION_URL",
        "https://www.donation.alerts/nux",
    )
    mocker.patch.object(
        ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(id=3)]),
    )
    create = mocker.patch.object(
        DonationRepository, "create_intent", AsyncMock(return_value=_payment())
    )

    response = await client.post("/donations/intent", json={})

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 5
    assert data["code"] == "NUX-1A2B3C4D"
    assert data["message"] == "Оплата Nux NUX-1A2B3C4D"
    assert data["donation_url"] == "https://www.donation.alerts/nux"
    assert data["amount"] == 100.0
    assert data["days"] == 30
    create.assert_awaited_once()
    # user_id берётся из текущего пользователя, а число услуг — из его услуг
    assert create.await_args.args[1] == 1
    assert create.await_args.args[2] == 1


async def test_intent_requires_existing_service(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[])
    )
    create = mocker.patch.object(DonationRepository, "create_intent", AsyncMock())

    response = await client.post("/donations/intent", json={})

    assert response.status_code == 400
    assert response.json()["detail"] == "Сначала создайте услугу"
    create.assert_not_awaited()


async def test_intent_rejects_create_error(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service()]),
    )
    mocker.patch.object(
        DonationRepository,
        "create_intent",
        AsyncMock(side_effect=ValueError("Неизвестный тариф")),
    )

    response = await client.post("/donations/intent", json={})

    assert response.status_code == 400
    assert response.json()["detail"] == "Неизвестный тариф"


async def test_intent_unavailable_when_not_configured(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", False)
    get_services = mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock()
    )

    response = await client.post("/donations/intent", json={})

    assert response.status_code == 503
    get_services.assert_not_awaited()


# ---- Проверка платежа ----

async def test_check_success_returns_days_and_expiration(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        DonationRepository, "get_by_id", AsyncMock(return_value=_payment())
    )
    mocker.patch.object(
        DonationRepository,
        "verify",
        AsyncMock(return_value=_payment(status="success")),
    )
    expires = datetime(2026, 3, 1, 12, 0)
    mocker.patch.object(
        ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(expiration_date=expires)),
    )

    response = await client.post("/donations/intent/5/check")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 5
    assert data["status"] == "success"
    assert data["days"] == 30
    assert data["expiration_date"].startswith("2026-03-01")


async def test_check_pending_returns_zero_days(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        DonationRepository, "get_by_id", AsyncMock(return_value=_payment())
    )
    mocker.patch.object(
        DonationRepository, "verify", AsyncMock(return_value=_payment())
    )
    mocker.patch.object(
        ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(expiration_date=None)),
    )

    response = await client.post("/donations/intent/5/check")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "pending"
    assert data["days"] == 0


async def test_check_unknown_payment(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(DonationRepository, "get_by_id", AsyncMock(return_value=None))

    response = await client.post("/donations/intent/404/check")

    assert response.status_code == 404
    assert response.json()["detail"] == "Платёж не найден"


async def test_check_reports_api_failure(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        DonationRepository, "get_by_id", AsyncMock(return_value=_payment())
    )
    mocker.patch.object(
        DonationRepository,
        "verify",
        AsyncMock(side_effect=httpx.ConnectError("down")),
    )

    response = await client.post("/donations/intent/5/check")

    assert response.status_code == 502


# ---- История ----

async def test_history_lists_payments(client, mocker):
    mocker.patch.object(
        DonationRepository, "list_by_user", AsyncMock(return_value=[_payment()])
    )

    response = await client.get("/donations/payments")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["amount"] == 100.0
    assert data[0]["status"] == "pending"
    # Кабинет показывает фактически начисленные дни, а не только дни тарифа
    assert data[0]["credited_days"] is None


# ---- Страница оплаты ----


async def test_pay_page_returns_html(client, mocker):
    mocker.patch.object(
        DonationRepository, "get_by_code", AsyncMock(return_value=_payment())
    )

    response = await client.get("/donations/pay/NUX-1A2B3C4D")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "donations/pay" in response.text


async def test_pay_page_unknown_code_returns_404(client, mocker):
    """Страница оплаты не должна открываться по любому адресу."""
    mocker.patch.object(DonationRepository, "get_by_code", AsyncMock(return_value=None))

    response = await client.get("/donations/pay/NUX-00000000")

    assert response.status_code == 404


async def test_pay_status_shows_payment(client, mocker):
    mocker.patch.object(
        DonationRepository, "get_by_code", AsyncMock(return_value=_payment())
    )
    mocker.patch.object(
        ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(name="Моя услуга")),
    )

    response = await client.get("/donations/pay/nux-1a2b3c4d/status")

    assert response.status_code == 200
    data = response.json()
    assert data["code"] == "NUX-1A2B3C4D"
    assert data["status"] == "pending"
    assert data["amount"] == 100.0
    assert data["message"] == "Оплата Nux NUX-1A2B3C4D"
    assert data["service_name"] == "Моя услуга"
    # Вид услуги нужен странице оплаты: рядом с названием пишем Guard или VLESS
    assert data["service_type"] == "wireguard"


async def test_pay_status_unknown_code(client, mocker):
    mocker.patch.object(DonationRepository, "get_by_code", AsyncMock(return_value=None))

    response = await client.get("/donations/pay/NUX-00000000/status")

    assert response.status_code == 404


async def test_pay_check_credits_days(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        DonationRepository, "get_by_code", AsyncMock(return_value=_payment())
    )
    mocker.patch.object(
        DonationRepository,
        "verify",
        AsyncMock(return_value=_payment(status="success")),
    )
    mocker.patch.object(
        ServiceRepository,
        "get_by_id",
        AsyncMock(
            return_value=_service(
                name="Моя услуга", expiration_date=datetime(2026, 3, 1, 12, 0)
            )
        ),
    )

    response = await client.post("/donations/pay/NUX-1A2B3C4D/check")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["days"] == 30
    assert data["expiration_date"].startswith("2026-03-01")


async def test_pay_check_respects_cooldown(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        DonationRepository, "get_by_code", AsyncMock(return_value=_payment())
    )
    verify = mocker.patch.object(
        DonationRepository, "verify", AsyncMock(return_value=_payment())
    )
    mocker.patch.object(
        ServiceRepository, "get_by_id", AsyncMock(return_value=_service())
    )

    first = await client.post("/donations/pay/NUX-1A2B3C4D/check")
    second = await client.post("/donations/pay/NUX-1A2B3C4D/check")

    assert first.status_code == 200
    assert second.status_code == 200
    # Второй запрос в пределах паузы в API DonationAlerts не ходит
    verify.assert_awaited_once()


async def test_pay_check_reports_api_failure(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", True)
    mocker.patch.object(
        DonationRepository, "get_by_code", AsyncMock(return_value=_payment())
    )
    mocker.patch.object(
        DonationRepository,
        "verify",
        AsyncMock(side_effect=httpx.ConnectError("down")),
    )

    response = await client.post("/donations/pay/NUX-1A2B3C4D/check")

    assert response.status_code == 502


async def test_pay_check_unavailable_when_not_configured(client, mocker):
    mocker.patch.object(donations_module, "DONATION_ALERTS_ENABLED", False)
    mocker.patch.object(
        DonationRepository, "get_by_code", AsyncMock(return_value=_payment())
    )
    verify = mocker.patch.object(DonationRepository, "verify", AsyncMock())

    response = await client.post("/donations/pay/NUX-1A2B3C4D/check")

    assert response.status_code == 503
    verify.assert_not_awaited()


# ---- Клиент API ----


def test_client_uses_official_hosts():
    """Адреса API и OAuth — как в документации donationalerts.com."""
    assert donation_client_module.DEFAULT_API_URL == (
        "https://www.donationalerts.com/api/v1"
    )
    assert donation_client_module.DEFAULT_OAUTH_URL == (
        "https://www.donationalerts.com/oauth"
    )


def test_donation_parses_api_item_with_any_date_format():
    """Разбор доната из ответа API не зависит от формата `created_at`."""
    donation = donation_client_module.Donation.model_validate(
        {
            "id": 30530030,
            "name": "donation",
            "username": "Ivan",
            "message_type": "text",
            "message": "Hello!",
            "amount": 500,
            "currency": "RUB",
            "is_shown": 1,
            "created_at": "2019-09-29 09.00.00",
            "shown_at": None,
        }
    )

    assert donation.amount == 500
    assert donation.currency == "RUB"
    assert donation.message == "Hello!"


# ---- Сопоставление донатов с платежом ----


def test_normalize_code_uppercases_and_strips():
    assert donation_repo_module.normalize_code(" nux-1a2b3c4d ") == "NUX-1A2B3C4D"

@pytest.mark.parametrize(
    "donation_kwargs",
    [
        {"message": "ОПЛАТА nux-1a2b3c4d"},  # регистр не важен
        {"message": "спасибо! NUX-1A2B3C4D"},  # код внутри текста
        {"amount": 150.0},  # заплатили больше
    ],
)
def test_donation_matches_code_and_amount(donation_kwargs):
    assert DonationRepository._matches(_donation(**donation_kwargs), _payment())


@pytest.mark.parametrize(
    "donation_kwargs",
    [
        {"message": "без кода"},
        {"message": None},
        {"amount": 99.0},  # недоплата
        {"currency": "USD"},  # другая валюта
    ],
)
def test_donation_does_not_match(donation_kwargs):
    assert not DonationRepository._matches(_donation(**donation_kwargs), _payment())


# ---- Логи сверки платежа ----


def _mock_tokens(mocker) -> None:
    """Токены DonationAlerts лежат в БД: здесь считаем, что их ещё нет."""
    mocker.patch.object(
        DonationTokenRepository, "get", AsyncMock(return_value=None)
    )
    mocker.patch.object(
        DonationTokenRepository, "save_from_client", AsyncMock(return_value=False)
    )


def _mock_credits(mocker, credited: dict[str, int] | None = None) -> AsyncMock:
    """Зачёты донатов по платежам: по умолчанию ничего не зачтено.

    Возвращает мок `_credited` — в него же подкладываем «уже зачтённые» донаты.
    """
    return mocker.patch.object(
        DonationRepository, "_credited", AsyncMock(return_value=credited or {})
    )


def _mock_client(
    mocker, donations: list, credited: dict[str, int] | None = None
) -> MagicMock:
    """Клиент DonationAlerts, который отдаёт заданные донаты."""
    client = MagicMock()
    client.access_token = None
    client.refresh_token = None
    client.token_expires_at = None
    client.get_donations = AsyncMock(return_value=donations)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    mocker.patch.object(
        donation_repo_module, "DonationAlertsClient", return_value=client
    )
    _mock_tokens(mocker)
    _mock_credits(mocker, credited)
    return client


async def test_verify_logs_donation_with_code_but_low_amount(mocker, caplog):
    """Код нашёлся, но сумма меньше ожидаемой — в логе видна причина."""
    _mock_client(mocker, [_donation(amount=50.0)])
    caplog.set_level(logging.WARNING)

    result = await DonationRepository.verify(AsyncMock(), _payment())

    assert result.status == "pending"
    assert "NUX-1A2B3C4D" in caplog.text
    assert "сумма 50 меньше 100" in caplog.text


async def test_verify_logs_code_found_in_another_currency(mocker, caplog):
    """Код нашёлся, но донат в другой валюте — тоже видно в логе."""
    _mock_client(mocker, [_donation(currency="USD")])
    caplog.set_level(logging.WARNING)

    result = await DonationRepository.verify(AsyncMock(), _payment())

    assert result.status == "pending"
    assert "валюта USD вместо RUB" in caplog.text


async def test_verify_logs_recent_donations_without_code(mocker, caplog):
    """Кода нет ни в одном донате — в логе остаются свежие сообщения."""
    _mock_client(mocker, [_donation(message="опечатка NUX-1A2B3C4")])
    caplog.set_level(logging.WARNING)

    result = await DonationRepository.verify(AsyncMock(), _payment())

    assert result.status == "pending"
    assert "кода нет" in caplog.text
    assert "«опечатка NUX-1A2B3C4»" in caplog.text


async def test_verify_logs_empty_donation_list(mocker, caplog):
    """Пустой ответ API — отдельная запись в логе, а не тишина."""
    _mock_client(mocker, [])
    caplog.set_level(logging.WARNING)

    result = await DonationRepository.verify(AsyncMock(), _payment())

    assert result.status == "pending"
    assert "пустой список донатов" in caplog.text


async def test_verify_logs_confirmed_donation(mocker, caplog):
    """Успешное подтверждение тоже видно в логе: номер доната и сумма."""
    _mock_client(mocker, [_donation()])
    mocker.patch.object(
        DonationRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    mocker.patch.object(
        ServiceRepository, "get_by_id", AsyncMock(return_value=None)
    )
    caplog.set_level(logging.INFO)
    db = AsyncMock()
    db.add = MagicMock()

    result = await DonationRepository.verify(db, _payment())

    assert result.status == "success"
    assert "подтверждён донатом #77 100 RUB" in caplog.text


# ---- Начисление дней ----

async def test_verify_credits_days_and_is_idempotent(mocker):
    client = MagicMock()
    client.access_token = None
    client.get_donations = AsyncMock(return_value=[_donation()])
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    mocker.patch.object(
        donation_repo_module, "DonationAlertsClient", return_value=client
    )
    _mock_tokens(mocker)
    _mock_credits(mocker)
    mocker.patch.object(
        DonationRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    service = _service(
        expiration_date=now,
        is_active=False,
        expiry_notified_at=now,
        updated_at=now,
    )
    mocker.patch.object(
        ServiceRepository, "get_by_id", AsyncMock(return_value=service)
    )
    db = AsyncMock()
    db.add = MagicMock()
    payment = _payment()

    result = await DonationRepository.verify(db, payment)

    assert result.status == "success"
    assert result.external_id == "77"
    assert result.message == "оплата NUX-1A2B3C4D"
    assert result.credited_days == 30
    # 30 дней добавлены от текущего срока, услуга снова активна
    assert now + timedelta(days=30) <= service.expiration_date
    assert service.expiration_date < now + timedelta(days=30, seconds=5)
    assert service.is_active is True
    assert service.expiry_notified_at is None
    db.commit.assert_awaited_once()

    # Повторная проверка: донат уже зачтён — дни не добавляются второй раз
    credited_at = service.expiration_date
    _mock_credits(mocker, {"77": result.id})

    again = await DonationRepository.verify(db, result)

    assert again.status == "success"
    assert again.credited_days == 30
    assert service.expiration_date == credited_at
    assert db.commit.await_count == 1


# ---- Несколько донатов с одним кодом ----


@pytest.mark.parametrize(
    ("amount", "expected_days"),
    [
        (100.0, 30),  # ровно тариф
        (150.0, 45),  # в полтора раза больше
        (250.0, 75),  # тариф 90 дней — 675 дней не нужны: берём пропорцию
        (99.0, 30),  # недоплата не уводит в минус
    ],
)
def test_days_for_is_proportional(amount, expected_days):
    """Дни считаются пропорционально сумме тарифа."""
    assert DonationRepository._days_for(_payment(), _donation(amount=amount)) == (
        expected_days
    )


async def test_verify_credits_all_donations_with_same_code(mocker):
    """Три доната с одним кодом — зачитываются все, дни складываются."""
    _mock_client(
        mocker, [_donation(id=77), _donation(id=78), _donation(id=79)]
    )
    mocker.patch.object(
        DonationRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    service = _service(
        expiration_date=now,
        is_active=False,
        expiry_notified_at=now,
        updated_at=now,
    )
    mocker.patch.object(
        ServiceRepository, "get_by_id", AsyncMock(return_value=service)
    )
    db = AsyncMock()
    db.add = MagicMock()

    result = await DonationRepository.verify(db, _payment())

    assert result.status == "success"
    assert result.credited_days == 90
    assert result.external_id == "77"
    assert now + timedelta(days=90) <= service.expiration_date
    assert service.expiration_date < now + timedelta(days=90, seconds=5)
    # Каждый донат записан отдельной строкой зачёта
    assert [call.args[0].donation_id for call in db.add.call_args_list] == [
        "77",
        "78",
        "79",
    ]


async def test_verify_credits_bigger_donation_proportionally(mocker):
    """Донат больше тарифа: 250 при тарифе 100 за 30 дней — это 75 дней."""
    _mock_client(mocker, [_donation(amount=250.0)])
    mocker.patch.object(
        DonationRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    mocker.patch.object(
        ServiceRepository, "get_by_id", AsyncMock(return_value=None)
    )
    db = AsyncMock()
    db.add = MagicMock()

    result = await DonationRepository.verify(db, _payment())

    assert result.status == "success"
    assert result.credited_days == 75
    assert db.add.call_args.args[0].days == 75


async def test_verify_all_services_extends_every_service(mocker):
    """Платёж за все услуги добавляет дни каждой услуге пользователя."""
    _mock_client(mocker, [_donation(amount=250.0)])
    mocker.patch.object(
        DonationRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    first = _service(id=3, expiration_date=now, is_active=False)
    second = _service(id=4, expiration_date=now, is_active=False)
    get_services = mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[first, second])
    )
    db = AsyncMock()
    db.add = MagicMock()

    result = await DonationRepository.verify(
        db, _payment(amount=250.0, all_services=True)
    )

    assert result.status == "success"
    # 250 ₽ при цене 250 ₽ за 30 дней — ровно 30 дней
    assert result.credited_days == 30
    get_services.assert_awaited_once()
    assert first.expiration_date >= now + timedelta(days=30)
    assert second.expiration_date >= now + timedelta(days=30)
    assert first.is_active is True
    assert second.is_active is True


async def test_verify_credits_late_donation_for_paid_payment(mocker):
    """Донат, пришедший после подтверждения, тоже зачитывается."""
    _mock_client(
        mocker, [_donation(id=77), _donation(id=78)], credited={"77": 5}
    )
    mocker.patch.object(
        DonationRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    service = _service(expiration_date=now + timedelta(days=10))
    mocker.patch.object(
        ServiceRepository, "get_by_id", AsyncMock(return_value=service)
    )
    db = AsyncMock()
    db.add = MagicMock()
    payment = _payment(status="success", external_id="77", credited_days=30)

    result = await DonationRepository.verify(db, payment)

    assert result.status == "success"
    assert result.credited_days == 60
    # Зачли только новый донат, дни добавились к текущему сроку
    assert db.add.call_args.args[0].donation_id == "78"
    assert service.expiration_date == now + timedelta(days=40)


async def test_verify_does_not_credit_same_donation_twice(mocker):
    """Донат уже зачтён этому платежу — повторно не начисляем."""
    client = _mock_client(mocker, [_donation()], credited={"77": 5})
    db = AsyncMock()

    result = await DonationRepository.verify(db, _payment(id=5))

    assert result.status == "pending"
    assert result.credited_days is None
    client.get_donations.assert_awaited_once()
    db.commit.assert_not_awaited()


async def test_verify_skips_donation_credited_to_other_payment(mocker):
    """Донат уже зачтён другому платежу — второй раз не зачитываем."""
    _mock_client(mocker, [_donation()], credited={"77": 99})
    db = AsyncMock()

    result = await DonationRepository.verify(db, _payment())

    assert result.status == "pending"
    assert result.external_id is None
    db.commit.assert_not_awaited()


async def test_verify_skips_donation_used_by_another_payment(mocker):
    client = MagicMock()
    client.access_token = None
    client.get_donations = AsyncMock(return_value=[_donation()])
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    mocker.patch.object(
        donation_repo_module, "DonationAlertsClient", return_value=client
    )
    _mock_tokens(mocker)
    _mock_credits(mocker)
    mocker.patch.object(
        DonationRepository,
        "get_by_external_id",
        AsyncMock(return_value=_payment(id=99, status="success")),
    )
    db = AsyncMock()

    result = await DonationRepository.verify(db, _payment())

    assert result.status == "pending"
    assert result.external_id is None
    db.commit.assert_not_awaited()


async def test_extend_expiration_stacks_remaining_days():
    now = datetime(2026, 1, 1, 12, 0)
    service = _service(
        expiration_date=datetime(2026, 1, 11, 12, 0),  # ещё 10 дней
        is_active=False,
        expiry_notified_at=now,
    )

    expires = ServiceRepository.extend_expiration(service, 30, now=now)

    assert expires == datetime(2026, 2, 10, 12, 0)
    assert service.is_active is True
    assert service.expiry_notified_at is None


async def test_extend_expiration_restarts_from_now_if_expired():
    now = datetime(2026, 1, 1, 12, 0)
    service = _service(
        expiration_date=datetime(2025, 12, 1, 12, 0),  # уже истёк
        is_active=False,
        expiry_notified_at=now,
    )

    expires = ServiceRepository.extend_expiration(service, 30, now=now)

    assert expires == datetime(2026, 1, 31, 12, 0)
