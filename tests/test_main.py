"""Базовые эндпоинты приложения (внешние сервисы замоканы в conftest)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from httpx import AsyncClient

import main


async def test_health_check(client: AsyncClient):
    response = await client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "message" in data


async def test_root_endpoint_returns_index(client: AsyncClient):
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")


async def test_docs_available(client: AsyncClient):
    response = await client.get("/docs")

    assert response.status_code == 200
    assert "swagger" in response.text.lower()


async def test_bot_config(client: AsyncClient):
    response = await client.get("/config/bot")

    assert response.status_code == 200
    data = response.json()
    assert "bot_username" in data
    assert isinstance(data["bot_username"], str)


def _fake_bot(username: str, bot_id: int = 1) -> SimpleNamespace:
    """Бот с замоканным getMe."""
    return SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(id=bot_id, username=username))
    )


async def test_bot_identity_logs_real_username(mocker):
    logger = mocker.patch("main.logger")
    mocker.patch("main.BOT_USERNAME", "nuxclub_bot")

    await main._log_bot_identity(_fake_bot("nuxclub_bot", 8782554394))

    assert "nuxclub_bot" in str(logger.info.call_args_list)
    logger.warning.assert_not_called()


async def test_bot_identity_warns_on_username_mismatch(mocker):
    """Токен тестового бота на сервере — именно так ломалась привязка."""
    logger = mocker.patch("main.logger")
    mocker.patch("main.BOT_USERNAME", "nuxclub_bot")

    await main._log_bot_identity(_fake_bot("nux_test_bot", 8688912923))

    warnings = str(logger.warning.call_args_list)
    assert "nux_test_bot" in warnings
    assert "nuxclub_bot" in warnings


async def test_bot_identity_survives_get_me_failure(mocker):
    """Недоступный Telegram не должен ронять старт приложения."""
    logger = mocker.patch("main.logger")
    bot = SimpleNamespace(get_me=AsyncMock(side_effect=RuntimeError("telegram down")))

    await main._log_bot_identity(bot)

    logger.warning.assert_called_once()
    logger.info.assert_called_once()
