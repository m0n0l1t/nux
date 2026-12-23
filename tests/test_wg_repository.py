"""Репозиторий «Компьютер»: дата окончания должна попадать в БД без таймзоны.

Колонка `services.expiration_date` — `TIMESTAMP WITHOUT TIME ZONE`, а asyncpg
не умеет писать туда aware datetime («can't subtract offset-naive and
offset-aware datetimes»), поэтому репозиторий обязан отдавать naive UTC.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

from db.models import Server, Service
from db.repositories import ServerRepository, ServiceRepository, WireGuardRepository
from services.amnezia.models_amnesia import CreateClientRequest

CLIENT_CONFIG = (
    "[Interface]\n"
    "Address = 10.8.1.7/32\n"
    "DNS = 1.1.1.1, 1.0.0.1\n"
    f"PrivateKey = {'A' * 43}=\n"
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
    "I1 = <r 2><b 0x8580>\n"
    "\n"
    "[Peer]\n"
    f"PublicKey = {'B' * 43}=\n"
    f"PresharedKey = {'C' * 43}=\n"
    "AllowedIPs = 0.0.0.0/0, ::/0\n"
    "Endpoint = 91.212.150.69:37108\n"
    "PersistentKeepalive = 25\n"
)

SERVER_WG_CONFIG = (
    "[Interface]\n"
    "Address = 10.8.1.1/24\n"
    "ListenPort = 37108\n"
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
    "I1 = <r 2><b 0x8580>\n"
)


def _amnesia_client(config: str = CLIENT_CONFIG) -> MagicMock:
    """Клиент Amnesia, пригодный для `async with` и возвращающий VPN-клиента."""
    response = SimpleNamespace(
        client=SimpleNamespace(id="client-1", config=config),
    )
    client = MagicMock()
    client.create_client = AsyncMock(return_value=response)
    client.get_backup = AsyncMock(return_value=None)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


def _mock_server_lookup(mocker, server=None):
    """Сервер по IP услуги; None означает «записи в БД нет»."""
    mocker.patch.object(
        ServerRepository, "get_by_ip", AsyncMock(return_value=server)
    )


async def test_create_stores_naive_expiration_date(mocker):
    mocker.patch("db.repositories.wg.AMNESIA_URL", "https://amnesia.test/")
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", "test-key")
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient", return_value=_amnesia_client()
    )
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="195.63.134.178")
    )
    _mock_server_lookup(mocker)
    create_mock = mocker.patch.object(ServiceRepository, "create", AsyncMock())

    await WireGuardRepository.create(
        AsyncMock(), user_id=1, name="Мой сервер", expiration_days=30
    )

    expiration = create_mock.await_args.kwargs["expiration_date"]
    assert expiration.tzinfo is None

    now = datetime.now(UTC).replace(tzinfo=None)
    assert timedelta(days=29, hours=23) < expiration - now < timedelta(days=30, hours=1)


async def test_create_generates_name_when_missing(mocker):
    """Имя можно не передавать — репозиторий подберёт забавное само."""
    amnesia = _amnesia_client()
    mocker.patch("db.repositories.wg.AMNESIA_URL", "https://amnesia.test/")
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", "test-key")
    mocker.patch("db.repositories.wg.AmnesiaAdminClient", return_value=amnesia)
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="195.63.134.178")
    )
    _mock_server_lookup(mocker)
    mocker.patch.object(
        ServiceRepository,
        "get_by_user",
        AsyncMock(
            return_value=[
                SimpleNamespace(name="Хитрый Барсук", service_type="wireguard"),
                SimpleNamespace(name="tester_proxy", service_type="remnawave"),
            ]
        ),
    )
    generate = mocker.patch(
        "db.repositories.wg.generate_unique_config_name",
        return_value="Уютный Лемур",
    )
    create_mock = mocker.patch.object(ServiceRepository, "create", AsyncMock())

    await WireGuardRepository.create(AsyncMock(), user_id=1)

    # В генератор попадают только имена существующих WG-конфигов
    generate.assert_called_once_with(["Хитрый Барсук"])
    request: CreateClientRequest = amnesia.create_client.await_args.args[0]
    assert request.clientName == "Уютный Лемур"
    assert create_mock.await_args.kwargs["name"] == "Уютный Лемур"


async def test_create_sends_amneziawg3_protocol(mocker):
    """Протокол фиксирован в одном месте — регрессия на случай смены значения."""
    amnesia = _amnesia_client()
    mocker.patch("db.repositories.wg.AMNESIA_URL", "https://amnesia.test/")
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", "test-key")
    mocker.patch("db.repositories.wg.AmnesiaAdminClient", return_value=amnesia)
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="195.63.134.178")
    )
    _mock_server_lookup(mocker)
    mocker.patch.object(ServiceRepository, "create", AsyncMock())

    await WireGuardRepository.create(AsyncMock(), user_id=1, name="Мой сервер")

    request: CreateClientRequest = amnesia.create_client.await_args.args[0]
    assert request.protocol == "amneziawg3"


async def test_create_stores_parsed_client_config(mocker):
    """Конфиг из Amnesia API сохраняется в БД для сборки .conf."""
    mocker.patch("db.repositories.wg.AMNESIA_URL", "https://amnesia.test/")
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", "test-key")
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient", return_value=_amnesia_client()
    )
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="195.63.134.178")
    )
    _mock_server_lookup(mocker)
    create_mock = mocker.patch.object(ServiceRepository, "create", AsyncMock())

    await WireGuardRepository.create(AsyncMock(), user_id=1, name="Мой сервер")

    config_data = create_mock.await_args.kwargs["config_data"]
    assert config_data["interface"]["address"] == "10.8.1.7/32"
    # Диапазоны H1..H4 и спецификация I1 не должны теряться
    assert config_data["interface"]["h1"] == "1342440977-1775568289"
    assert config_data["interface"]["i1"] == "<r 2><b 0x8580>"
    assert config_data["peer"]["endpoint"] == "91.212.150.69:37108"


async def test_create_uses_server_api_url_from_db(mocker):
    """У сервера из БД свой Amnesia API — общий AMNESIA_URL не используется."""
    amnesia_cls = mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient", return_value=_amnesia_client()
    )
    mocker.patch("db.repositories.wg.AMNESIA_URL", "https://shared.test/")
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", "test-key")
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="10.0.0.5")
    )
    _mock_server_lookup(
        mocker,
        SimpleNamespace(
            ip="10.0.0.5",
            api_url="https://amnesia-2.test/",
            endpoint_host=None,
            endpoint_port=None,
            config_data={"public_key": "D" * 43 + "="},
            updated_at=None,
        ),
    )
    mocker.patch.object(ServiceRepository, "create", AsyncMock())

    await WireGuardRepository.create(AsyncMock(), user_id=1, name="Мой сервер")

    assert amnesia_cls.call_args.kwargs["base_url"] == "https://amnesia-2.test/"


async def test_sync_server_config_stores_backup_data(mocker):
    """Параметры сервера берутся из бэкапа Amnesia и кэшируются в БД."""
    backup = SimpleNamespace(
        amneziaWg2=SimpleNamespace(
            wgConfig=SERVER_WG_CONFIG,
            serverPublicKey="E" * 43 + "=",
            presharedKey="F" * 43 + "=",
        ),
        amnezia=None,
    )
    client = MagicMock()
    client.get_backup = AsyncMock(return_value=backup)
    server = SimpleNamespace(
        ip="10.0.0.5", config_data=None, updated_at=None
    )
    db = AsyncMock()

    await WireGuardRepository.sync_server_config(db, cast(Server, server), client)

    assert server.config_data["public_key"] == "E" * 43 + "="
    assert server.config_data["listen_port"] == 37108
    assert server.config_data["interface"]["h4"] == "2143319106-2146354771"
    # Приватный ключ сервера в БД не переносим
    assert "private_key" not in server.config_data["interface"]
    db.commit.assert_awaited_once()


async def test_sync_server_config_survives_api_error(mocker):
    """Недоступный бэкап не должен ломать создание услуги."""
    client = MagicMock()
    client.get_backup = AsyncMock(side_effect=ValueError("boom"))
    server = SimpleNamespace(ip="10.0.0.5", config_data=None, updated_at=None)
    db = AsyncMock()

    await WireGuardRepository.sync_server_config(db, cast(Server, server), client)

    assert server.config_data is None
    db.commit.assert_not_awaited()


async def test_build_config_uses_service_server(mocker):
    """Endpoint подменяется на адрес того сервера, где выдан сервис."""
    service = SimpleNamespace(
        link=CLIENT_CONFIG, config_data=None, server_ip="10.0.0.5"
    )
    mocker.patch.object(
        ServerRepository,
        "get_by_ip",
        AsyncMock(
            return_value=SimpleNamespace(
                ip="10.0.0.5",
                endpoint_host="9.9.9.9",
                endpoint_port=4443,
                config_data=None,
            )
        ),
    )

    text = await WireGuardRepository.build_config(AsyncMock(), cast(Service, service))

    assert "Endpoint = 9.9.9.9:4443" in text
    assert "H1 = 1342440977-1775568289" in text


async def test_create_requires_amnesia_settings(mocker):
    """Без AMNESIA_URL/AMNESIA_API_KEY падаем с понятной ошибкой, а не 401."""
    mocker.patch("db.repositories.wg.AMNESIA_URL", None)
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", None)
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="195.63.134.178")
    )
    _mock_server_lookup(mocker)

    try:
        await WireGuardRepository.create(MagicMock(), user_id=1, name="Мой сервер")
    except RuntimeError as error:
        assert "AMNESIA_URL" in str(error)
    else:
        raise AssertionError("ожидался RuntimeError")
