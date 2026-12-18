"""Тесты WireGuard. Внешний API (Amnesia) и репозитории замоканы."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from db.repositories import ServiceRepository, WireGuardRepository
from services.amnezia.wireguard_models import WireGuardConfig, client_config_text

PRIVATE_KEY = "A" * 43 + "="
PUBLIC_KEY = "B" * 43 + "="
PRESHARED_KEY = "C" * 43 + "="


AWG3_CONFIG = (
    "[Interface]\n"
    "Address = 10.8.1.7/32\n"
    "DNS = 1.1.1.1, 1.0.0.1\n"
    f"PrivateKey = {PRIVATE_KEY}\n"
    "Jc = 5\n"
    "Jmin = 10\n"
    "Jmax = 50\n"
    "S1 = 18\n"
    "S2 = 23\n"
    "S3 = 7\n"
    "S4 = 12\n"
    "H1 = 1342440977-1775568289\n"
    "H2 = 2022084162-2058827114\n"
    "H3 = 2094817967-2141918983\n"
    "H4 = 2143319106-2146354771\n"
    "I1 = <r 2><b 0x858000010001000000000669636c6f756403636f6d0000010001c00c000100010000105a00044d583737>\n"
    "\n"
    "[Peer]\n"
    f"PublicKey = {PUBLIC_KEY}\n"
    f"PresharedKey = {PRESHARED_KEY}\n"
    "AllowedIPs = 0.0.0.0/0, ::/0\n"
    "Endpoint = 91.212.150.69:37108\n"
    "PersistentKeepalive = 25\n"
)

I1_VALUE = (
    "<r 2><b 0x858000010001000000000669636c6f756403636f6d0000010001c00c000100010000105a00044d583737>"
)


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
        "server_ip": None,
        "config_data": None,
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


async def test_create_wireguard_service_without_name(client, mocker):
    """Без имени репозиторий генерирует забавное название."""
    create_mock = mocker.patch.object(
        WireGuardRepository,
        "create",
        AsyncMock(return_value=_service(name="Хитрый Барсук")),
    )

    response = await client.post("/wireguard", json={})

    assert response.status_code == 200
    assert response.json()["name"] == "Хитрый Барсук"
    assert create_mock.await_args.args[2] is None


async def test_create_wireguard_service_without_body(client, mocker):
    """Тело запроса необязательно — конфиг можно создать одним POST."""
    mocker.patch.object(
        WireGuardRepository,
        "create",
        AsyncMock(return_value=_service(name="Сонный Енот")),
    )

    response = await client.post("/wireguard")

    assert response.status_code == 200
    assert response.json()["name"] == "Сонный Енот"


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


def test_awg3_ranges_and_i1_survive_roundtrip():
    """H1..H4 — диапазоны, I1 — спецификация пакета: терять их нельзя."""
    text = WireGuardConfig.from_str(AWG3_CONFIG).to_config_str()

    assert "Jc = 5" in text
    assert "H1 = 1342440977-1775568289" in text
    assert "H2 = 2022084162-2058827114" in text
    assert "H3 = 2094817967-2141918983" in text
    assert "H4 = 2143319106-2146354771" in text
    assert f"I1 = {I1_VALUE}" in text
    # Amnezia-клиент ожидает все пять строк I1..I5
    for index in range(1, 6):
        assert f"I{index} = " in text


def test_h_fields_accept_integers_too():
    """Старые awg-конфиги хранят H1..H4 числами — их тоже отдаём как есть."""
    config = WireGuardConfig.from_str(
        "[Interface]\n"
        "Address = 10.0.0.2/32\n"
        f"PrivateKey = {PRIVATE_KEY}\n"
        "H1 = 123456\n"
        "\n"
        "[Peer]\n"
        f"PublicKey = {PUBLIC_KEY}\n"
        "AllowedIPs = 0.0.0.0/0\n"
        "Endpoint = vpn.example.com:51820\n"
    )

    assert "H1 = 123456" in config.to_config_str()


def test_client_config_text_applies_server_endpoint():
    text = client_config_text(
        AWG3_CONFIG,
        server={"endpoint_host": "1.2.3.4", "endpoint_port": 443},
    )

    assert "Endpoint = 1.2.3.4:443" in text


def test_client_config_text_applies_server_obfuscation():
    server_key = "D" * 43 + "="
    text = client_config_text(
        AWG3_CONFIG,
        server={
            "config_data": {
                "public_key": server_key,
                "interface": {"jc": 7, "h1": "1-2", "i1": "<b 0x01>"},
            }
        },
    )

    assert "Jc = 7" in text
    assert "H1 = 1-2" in text
    assert "I1 = <b 0x01>" in text
    assert f"PublicKey = {server_key}" in text


def test_client_config_text_prefers_db_config_data():
    config_data = WireGuardConfig.from_str(AWG3_CONFIG).model_dump(mode="json")
    config_data["interface"]["address"] = "10.8.1.99/32"

    text = client_config_text(None, config_data=config_data)

    assert "Address = 10.8.1.99/32" in text


def test_client_config_text_without_sources_raises():
    try:
        client_config_text(None)
    except ValueError as error:
        assert "конфиг" in str(error)
    else:
        raise AssertionError("ожидался ValueError")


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
