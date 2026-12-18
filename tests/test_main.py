"""Базовые эндпоинты приложения (внешние сервисы замоканы в conftest)."""

from httpx import AsyncClient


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
