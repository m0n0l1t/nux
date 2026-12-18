"""Тесты WireGuard. Внешний API (Amnesia) и репозитории замоканы."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from db.repositories import ServiceRepository, WireGuardRepository
from services.amnezia.wireguard_models import WireGuardConfig

PRIVATE_KEY = "A" * 43 + "="
PUBLIC_KEY = "B" * 43 + "="


def _config() -> str:
    """Конфиг в том виде, в котором он лежит в `Service.link`."""
    return (
        "[Interface]\n"
        "Address = 10.0.0.2/32\n"
        f"PrivateKey = {PRIVATE_KEY}\n"
        "\n"
        "[Peer]\n"
        f"PublicKey = {PUBLIC_KEY}\n"
        "AllowedIPs = 0.0.0.0/0\n"
        "Endpoint = vpn.example.com:51820\n"
    )


def _service(**overrides):
    data = {
        "id": 3,
        "name": "My WG Server",
        "expiration_date": datetime.now() + timedelta(days=30, hours=12),
        "link": _config(),
    }
    data.update(overrides)
    return SimpleNamespace(**data)


async def test_create_wireguard_service(client, mocker):
    mocker.patch.object(WireGuardRepository, "create", AsyncMock(return_value=_service()))

    response = await client.post("/wireguard", json={"name": "My WG Server"})

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 3
    assert data["name"] == "My WG Server"
    assert data["days_left"] == 30
    assert data["address"] == "10.0.0.2/32"
    assert data["public_key"] == PUBLIC_KEY


async def test_create_wireguard_service_without_link(client, mocker):
    mocker.patch.object(
        WireGuardRepository, "create", AsyncMock(return_value=_service(link=None))
    )

    response = await client.post("/wireguard", json={"name": "My WG Server"})

    assert response.status_code == 200
    assert response.json()["address"] is None
    assert response.json()["public_key"] is None


async def test_list_wireguard_services(client, mocker):
    mocker.patch.object(
        ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(), _service(id=4, name="Second")]),
    )

    response = await client.get("/wireguard")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[1]["name"] == "Second"


async def test_download_config(client, mocker):
    mocker.patch.object(ServiceRepository, "get_by_id", AsyncMock(return_value=_service()))

    config = MagicMock()
    config.to_config_str.return_value = "[Interface]\nAddress = 10.0.0.2/32\n"
    mocker.patch.object(WireGuardConfig, "from_link", return_value=config)

    response = await client.get("/wireguard/3/config")

    assert response.status_code == 200
    assert "[Interface]" in response.text
    assert "attachment" in response.headers["content-disposition"]


def test_with_endpoint_host_keeps_port():
    config = WireGuardConfig.from_str(_config())

    patched = config.with_endpoint_host("91.212.150.69")

    assert patched.peer.endpoint == "91.212.150.69:51820"
    # исходный конфиг не меняется
    assert config.peer.endpoint == "vpn.example.com:51820"


async def test_download_config_substitutes_endpoint(client, mocker):
    """При заданном WG_CONFIG_ENDPOINT_HOST клиент получает адрес входного сервера."""
    mocker.patch.object(ServiceRepository, "get_by_id", AsyncMock(return_value=_service()))
    mocker.patch(
        "services.amnezia.wireguard_models.WG_CONFIG_ENDPOINT_HOST",
        "91.212.150.69",
    )

    response = await client.get("/wireguard/3/config")

    assert response.status_code == 200
    assert "Endpoint = 91.212.150.69:51820" in response.text


async def test_download_config_without_substitution(client, mocker):
    """Без WG_CONFIG_ENDPOINT_HOST остаётся endpoint из конфига Amnesia."""
    mocker.patch.object(ServiceRepository, "get_by_id", AsyncMock(return_value=_service()))
    mocker.patch("services.amnezia.wireguard_models.WG_CONFIG_ENDPOINT_HOST", "")

    response = await client.get("/wireguard/3/config")

    assert response.status_code == 200
    assert "Endpoint = vpn.example.com:51820" in response.text


async def test_download_config_not_found(client, mocker):
    mocker.patch.object(ServiceRepository, "get_by_id", AsyncMock(return_value=None))

    response = await client.get("/wireguard/999/config")

    assert response.status_code == 404
    assert response.json()["detail"] == "Service not found"


async def test_delete_wireguard_service(client, mocker):
    mocker.patch.object(ServiceRepository, "get_by_id", AsyncMock(return_value=_service()))
    delete_mock = mocker.patch.object(WireGuardRepository, "delete", AsyncMock())

    response = await client.delete("/wireguard/3")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    delete_mock.assert_awaited_once()


async def test_delete_wireguard_not_found(client, mocker):
    mocker.patch.object(ServiceRepository, "get_by_id", AsyncMock(return_value=None))

    response = await client.delete("/wireguard/999")

    assert response.status_code == 404
