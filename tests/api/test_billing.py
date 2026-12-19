"""Тесты биллинга. Репозитории замоканы."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import PaymentRepository, UserRepository


async def test_get_balance(client, mocker):
    mocker.patch.object(UserRepository, "get_balance", AsyncMock(return_value=42.5))

    response = await client.get("/billing/balance")

    assert response.status_code == 200
    assert response.json() == {"balance_stars": 42.5, "username": "tester"}


async def test_get_payments(client, mocker):
    payment = SimpleNamespace(
        id=7,
        user_id=1,
        telegram_payment_id=None,
        amount_stars=5.0,
        status="success",
        description="test topup",
        created_at=datetime.now(),
        completed_at=None,
    )
    mocker.patch.object(PaymentRepository, "get_by_user", AsyncMock(return_value=[payment]))

    response = await client.get("/billing/payments")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == 7
    assert data[0]["amount_stars"] == 5.0


async def test_get_tariffs(client):
    response = await client.get("/billing/tariffs")

    assert response.status_code == 200
    data = response.json()
    assert "wireguard" in data
    assert "remnawave" in data
    assert "price_stars" in data["wireguard"]
