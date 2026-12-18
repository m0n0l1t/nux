"""Тесты прокси-сервиса. Репозитории замоканы."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import ServiceRepository


async def test_get_proxy_not_found(client, mocker):
    mocker.patch.object(
        ServiceRepository,
        "get_by_user_name_type",
        AsyncMock(return_value=None),
    )

    response = await client.get("/proxy")

    assert response.status_code == 404
    assert response.json()["detail"] == "Proxy service not found"


async def test_get_proxy_success(client, mocker):
    expiration = datetime.now() + timedelta(days=20, hours=12)
    proxy = SimpleNamespace(
        id=5,
        name="tester_proxy",
        expiration_date=expiration,
        link="https://proxy.example.com/tester",
    )
    mocker.patch.object(
        ServiceRepository,
        "get_by_user_name_type",
        AsyncMock(return_value=proxy),
    )

    response = await client.get("/proxy")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 5
    assert data["name"] == "tester_proxy"
    assert data["proxy_link"] == "https://proxy.example.com/tester"
    assert data["days_left"] == 20
