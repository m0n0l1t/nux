"""Тесты RemnawaveRepository: сборка имени подписки для аккаунта."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import RemnawaveRepository, ServiceRepository


def _service(service_id: int = 5, **overrides) -> SimpleNamespace:
    data = {
        "id": service_id,
        "name": "Хитрый Барсук",
        "service_type": "remnawave",
        "link": "https://sub.example.com/uuid-5",
        "external_id": "uuid-5",
        "is_active": True,
        "expiration_date": datetime.now() + timedelta(days=30),
    }
    data.update(overrides)
    return SimpleNamespace(**data)


async def test_create_for_user_builds_technical_username(mocker):
    db = AsyncMock()
    mocker.patch.object(
        ServiceRepository,
        "get_by_user",
        AsyncMock(
            return_value=[
                _service(id=1, name="Барсук", service_type="remnawave"),
                _service(id=2, name="Сонный Кит", service_type="wireguard"),
            ]
        ),
    )
    create = mocker.patch.object(
        RemnawaveRepository, "create", AsyncMock(return_value=_service())
    )

    await RemnawaveRepository.create_for_user(db, 7)

    username = create.await_args.args[2]
    assert username.startswith("nux-7-")
    assert create.await_args.args[1] == 7
    display_name = create.await_args.kwargs["display_name"]
    assert display_name
    assert display_name != "Барсук"


async def test_create_for_user_respects_explicit_name(mocker):
    db = AsyncMock()
    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[])
    )
    create = mocker.patch.object(
        RemnawaveRepository, "create", AsyncMock(return_value=_service())
    )

    await RemnawaveRepository.create_for_user(db, 7, display_name="Моя подписка")

    assert create.await_args.kwargs["display_name"] == "Моя подписка"
    assert create.await_args.args[2].startswith("nux-7-")
