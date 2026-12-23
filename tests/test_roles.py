"""Роль «бессрочный»: сроки услуг и переходы между ролями.

Бессрочность живёт в `services.expiration_date` далёкой датой (см.
`core/roles.py`), поэтому проверяем три вещи: распознавание такой даты,
что обычное продление её не ломает, и что смена роли переставляет сроки
всех услуг пользователя.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from core.config import SUBSCRIPTION_PERIOD_DAYS
from core.roles import (
    LIFETIME_EXPIRATION,
    ROLE_LIFETIME,
    ROLE_USER,
    is_lifetime_expiration,
    is_lifetime_role,
    lifetime_expiration,
)
from db.repositories import (
    RemnawaveRepository,
    ServiceRepository,
    UserRepository,
)


def _service(**kwargs) -> SimpleNamespace:
    """Услуга с полями, которые трогает смена роли."""
    defaults = {
        "id": 1,
        "name": "конфиг",
        "service_type": "wireguard",
        "external_id": "client-1",
        "expiration_date": datetime(2026, 1, 1),
        "is_active": False,
        "expiry_notified_at": datetime(2025, 12, 1),
        "updated_at": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _naive_utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# ---- Распознавание бессрочности ----


def test_lifetime_date_is_recognised():
    assert is_lifetime_expiration(LIFETIME_EXPIRATION) is True
    assert is_lifetime_expiration(lifetime_expiration()) is True
    assert is_lifetime_expiration(datetime(2030, 1, 1)) is False
    assert is_lifetime_expiration(None) is False


def test_lifetime_role_from_user_object():
    assert is_lifetime_role(SimpleNamespace(role=ROLE_LIFETIME)) is True
    assert is_lifetime_role(SimpleNamespace(role=ROLE_USER)) is False
    # Тестовые заглушки без поля роли считаются обычными
    assert is_lifetime_role(SimpleNamespace(id=1)) is False
    assert is_lifetime_role(None) is False


# ---- Срок новой услуги ----


async def test_expiration_for_lifetime_user_is_far_future():
    db = AsyncMock()
    db.get = AsyncMock(return_value=SimpleNamespace(role=ROLE_LIFETIME))

    expiration = await ServiceRepository.expiration_for_user(db, 1, 30)

    assert expiration == LIFETIME_EXPIRATION


async def test_expiration_for_regular_user_counts_days():
    db = AsyncMock()
    db.get = AsyncMock(return_value=SimpleNamespace(role=ROLE_USER))

    before = _naive_utc_now()
    expiration = await ServiceRepository.expiration_for_user(db, 1, 30)

    assert before + timedelta(days=30) <= expiration <= _naive_utc_now() + timedelta(days=30)


# ---- Продление бессрочной услуги ----


def test_extend_expiration_keeps_lifetime_service():
    """Донат не должен переполнить дату бессрочной услуги."""
    service = _service(expiration_date=LIFETIME_EXPIRATION)

    result = ServiceRepository.extend_expiration(service, 30)

    assert result == LIFETIME_EXPIRATION
    assert service.is_active is True
    assert service.expiry_notified_at is None


# ---- Смена роли ----


async def test_set_role_lifetime_makes_services_lifetime(mocker):
    user = SimpleNamespace(id=7, role=ROLE_USER)
    service = _service(expiration_date=datetime(2026, 1, 1), is_active=False)
    db = AsyncMock()

    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[service])
    )

    user, updated, warnings = await UserRepository.set_role(db, user, ROLE_LIFETIME)

    assert user.role == ROLE_LIFETIME
    assert updated == 1
    assert warnings == []
    assert service.expiration_date == LIFETIME_EXPIRATION
    assert service.is_active is True
    assert service.expiry_notified_at is None
    db.commit.assert_awaited_once()


async def test_set_role_back_to_user_grants_standard_period(mocker):
    user = SimpleNamespace(id=7, role=ROLE_LIFETIME)
    service = _service(expiration_date=LIFETIME_EXPIRATION)
    db = AsyncMock()

    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[service])
    )

    before = _naive_utc_now()
    user, updated, warnings = await UserRepository.set_role(db, user, ROLE_USER)

    assert user.role == ROLE_USER
    assert updated == 1
    assert warnings == []
    expected = before + timedelta(days=SUBSCRIPTION_PERIOD_DAYS)
    assert expected <= service.expiration_date <= _naive_utc_now() + timedelta(
        days=SUBSCRIPTION_PERIOD_DAYS
    )


async def test_set_role_syncs_remnawave_panel(mocker):
    user = SimpleNamespace(id=7, role=ROLE_USER)
    service = _service(service_type="remnawave", external_id="42")
    db = AsyncMock()

    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[service])
    )
    panel = mocker.patch.object(
        RemnawaveRepository, "update_panel_expiration", AsyncMock(return_value=None)
    )

    await UserRepository.set_role(db, user, ROLE_LIFETIME)

    panel.assert_awaited_once_with("42", LIFETIME_EXPIRATION)


async def test_set_role_survives_panel_error(mocker):
    """Ошибка панели не отменяет роль, но попадает в предупреждения."""
    user = SimpleNamespace(id=7, role=ROLE_USER)
    service = _service(service_type="remnawave", external_id="42", name="моб")
    db = AsyncMock()

    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[service])
    )
    mocker.patch.object(
        RemnawaveRepository,
        "update_panel_expiration",
        AsyncMock(side_effect=RuntimeError("панель недоступна")),
    )

    user, updated, warnings = await UserRepository.set_role(db, user, ROLE_LIFETIME)

    assert user.role == ROLE_LIFETIME
    assert updated == 1
    assert len(warnings) == 1
    assert "моб" in warnings[0]
    db.commit.assert_awaited_once()


async def test_set_role_rejects_unknown_role():
    db = AsyncMock()
    user = SimpleNamespace(id=7, role=ROLE_USER)

    try:
        await UserRepository.set_role(db, user, "superuser")
    except ValueError as exc:
        assert "superuser" in str(exc)
    else:  # pragma: no cover — тест должен упасть, если роль приняли
        raise AssertionError("Неизвестная роль не должна приниматься")
