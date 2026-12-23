"""Тесты HTTP-раздела «Мобильный» (Remnawave). Внешний API и БД замоканы."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import RemnawaveRepository, ServiceRepository


def _service(**overrides):
    data = {
        "id": 5,
        "name": "Хитрый Барсук",
        "service_type": "remnawave",
        "link": "https://sub.example.com/uuid-5",
        "external_id": "uuid-5",
        "server_ip": "https://panel.example.com",
        "is_active": True,
        # +12 часов, чтобы `days_left` округлился ровно в 30
        "expiration_date": datetime.now() + timedelta(days=30, hours=12),
    }
    data.update(overrides)
    return SimpleNamespace(**data)


async def test_create_subscription(client, mocker):
    create = mocker.patch.object(
        RemnawaveRepository,
        "create_for_user",
        AsyncMock(return_value=_service()),
    )

    response = await client.post("/remnawave", json={"name": "Моя подписка"})

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 5
    assert data["name"] == "Хитрый Барсук"
    assert data["link"] == "https://sub.example.com/uuid-5"
    assert data["days_left"] == 30
    assert data["is_active"] is True
    # db, user_id, display_name
    assert create.await_args.args[1] == 1
    assert create.await_args.args[2] == "Моя подписка"


async def test_create_subscription_without_name(client, mocker):
    create = mocker.patch.object(
        RemnawaveRepository,
        "create_for_user",
        AsyncMock(return_value=_service(name="Сонный Енот")),
    )

    response = await client.post("/remnawave", json={})

    assert response.status_code == 200
    assert response.json()["name"] == "Сонный Енот"
    assert create.await_args.args[2] is None


async def test_create_subscription_without_body(client, mocker):
    create = mocker.patch.object(
        RemnawaveRepository,
        "create_for_user",
        AsyncMock(return_value=_service(name="Сонный Енот")),
    )

    response = await client.post("/remnawave")

    assert response.status_code == 200
    assert create.await_args.args[2] is None


async def test_list_subscriptions_filters_other_types(client, mocker):
    mocker.patch.object(
        ServiceRepository,
        "get_by_user",
        AsyncMock(
            return_value=[
                _service(id=5),
                _service(id=6, name="WG", service_type="wireguard"),
            ]
        ),
    )

    response = await client.get("/remnawave")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == 5


async def test_list_subscriptions_empty(client, mocker):
    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[])
    )

    response = await client.get("/remnawave")

    assert response.status_code == 200
    assert response.json() == []


async def test_delete_subscription(client, mocker):
    mocker.patch.object(
        ServiceRepository, "get_by_id", AsyncMock(return_value=_service())
    )
    delete = mocker.patch.object(RemnawaveRepository, "delete", AsyncMock())

    response = await client.delete("/remnawave/5")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    delete.assert_awaited_once()


async def test_delete_subscription_not_found(client, mocker):
    mocker.patch.object(ServiceRepository, "get_by_id", AsyncMock(return_value=None))

    response = await client.delete("/remnawave/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Подписка не найдена"


async def test_delete_does_not_touch_other_service_types(client, mocker):
    mocker.patch.object(
        ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(service_type="wireguard")),
    )
    delete = mocker.patch.object(RemnawaveRepository, "delete", AsyncMock())

    response = await client.delete("/remnawave/5")

    assert response.status_code == 404
    delete.assert_not_awaited()
