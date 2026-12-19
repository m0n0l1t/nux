"""Поиск, привязка и удаление бесхозных конфигов Amnesia."""

from datetime import UTC, datetime
from typing import Literal
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from db.repositories import (
    ServerRepository,
    ServiceRepository,
    WireGuardRepository,
)
from services.amnezia.models_amnesia import (
    Client,
    ClientsResponse,
    Peer,
    Traffic,
)

AMNESIA_URL = "https://amnesia.test/"


def _peer(
    peer_id: str,
    protocol: Literal["amneziawg", "amneziawg3", "xray"] = "amneziawg3",
) -> Peer:
    return Peer(
        id=peer_id,
        name=None,
        status="active",
        allowedIps=["10.8.1.7/32"],
        lastHandshake=0,
        traffic=Traffic(received=0, sent=0),
        endpoint=None,
        online=False,
        expiresAt=None,
        protocol=protocol,
    )


def _clients_page(clients: list[Client]) -> ClientsResponse:
    return ClientsResponse(total=len(clients), items=clients)


def _amnesia_client(get_clients=None, delete_client=None) -> MagicMock:
    client = MagicMock()
    if get_clients is not None:
        client.get_clients = get_clients
    if delete_client is not None:
        client.delete_client = delete_client
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


def _db_with_known(external_ids: list[str]) -> AsyncMock:
    db = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = external_ids
    db.execute.return_value = result
    return db


def _patch_amnesia_settings(mocker) -> None:
    mocker.patch("db.repositories.wg.AMNESIA_URL", AMNESIA_URL)
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", "test-key")


# ---- Amnesia: поиск ----

async def test_list_external_clients_skips_known_and_xray(mocker):
    _patch_amnesia_settings(mocker)
    mocker.patch.object(
        ServerRepository,
        "get_active_servers",
        AsyncMock(return_value=[MagicMock(ip="1.1.1.1")]),
    )
    page = _clients_page(
        [
            Client(
                username="Хитрый Барсук",
                peers=[_peer("known-id"), _peer("orphan-id")],
            ),
            Client(username="xray", peers=[_peer("xray-id", protocol="xray")]),
        ]
    )
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient",
        return_value=_amnesia_client(get_clients=AsyncMock(return_value=page)),
    )

    orphans, unreachable = await WireGuardRepository.list_external_clients(
        _db_with_known(["known-id"])
    )

    assert unreachable == []
    assert len(orphans) == 1
    orphan = orphans[0]
    assert orphan["kind"] == "wireguard"
    assert orphan["client_id"] == "orphan-id"
    assert orphan["server_ip"] == "1.1.1.1"
    assert orphan["name"] == "Хитрый Барсук"
    assert orphan["allowed_ips"] == "10.8.1.7/32"


async def test_list_external_clients_reports_unreachable_server(mocker):
    _patch_amnesia_settings(mocker)
    mocker.patch.object(
        ServerRepository,
        "get_active_servers",
        AsyncMock(return_value=[MagicMock(ip="2.2.2.2")]),
    )
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient",
        return_value=_amnesia_client(
            get_clients=AsyncMock(side_effect=httpx.ConnectError("boom"))
        ),
    )

    orphans, unreachable = await WireGuardRepository.list_external_clients(
        _db_with_known([])
    )

    assert orphans == []
    assert unreachable == ["2.2.2.2"]


# ---- Amnesia: привязка и удаление ----

async def test_attach_external_client_creates_service_without_config(mocker):
    create = mocker.patch.object(ServiceRepository, "create", AsyncMock())
    expires_at = 1790000000

    await WireGuardRepository.attach_external_client(
        AsyncMock(),
        user_id=5,
        name="Хитрый Барсук",
        client_id="peer-1",
        server_ip="1.1.1.1",
        expires_at=expires_at,
        is_active=True,
    )

    kwargs = create.await_args.kwargs
    assert kwargs["user_id"] == 5
    assert kwargs["service_type"] == "wireguard"
    assert kwargs["external_id"] == "peer-1"
    assert kwargs["server_ip"] == "1.1.1.1"
    assert kwargs["link"] is None
    assert kwargs["expiration_date"].tzinfo is None
    assert kwargs["expiration_date"] == datetime.fromtimestamp(
        expires_at, UTC
    ).replace(tzinfo=None)


async def test_delete_external_client_tolerates_missing_peer(mocker):
    _patch_amnesia_settings(mocker)
    mocker.patch.object(
        ServerRepository, "get_by_ip", AsyncMock(return_value=MagicMock(ip="1.1.1.1"))
    )
    request = httpx.Request("DELETE", f"{AMNESIA_URL}clients")
    response = httpx.Response(404, request=request)
    delete_client = AsyncMock(
        side_effect=httpx.HTTPStatusError(
            "404", request=request, response=response
        )
    )
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient",
        return_value=_amnesia_client(delete_client=delete_client),
    )

    await WireGuardRepository.delete_external_client(
        AsyncMock(), "1.1.1.1", "peer-1", "amneziawg"
    )

    assert delete_client.await_args is not None
    sent = delete_client.await_args.args[0]
    assert sent.clientId == "peer-1"
    assert sent.protocol == "amneziawg"


async def test_delete_attached_client_uses_actual_protocol(mocker):
    """Привязанный конфиг мог иметь другой протокол — DELETE идёт с реальным."""
    _patch_amnesia_settings(mocker)
    mocker.patch.object(
        ServerRepository, "get_by_ip", AsyncMock(return_value=MagicMock(ip="1.1.1.1"))
    )
    page = _clients_page(
        [
            Client(
                username="Хитрый Барсук",
                peers=[_peer("peer-1", protocol="amneziawg")],
            )
        ]
    )
    delete_client = AsyncMock()
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient",
        return_value=_amnesia_client(
            get_clients=AsyncMock(return_value=page), delete_client=delete_client
        ),
    )
    delete_row = mocker.patch(
        "db.repositories.wg.ServiceRepository.delete", AsyncMock()
    )
    service = MagicMock(
        link=None,
        config_data=None,
        server_ip="1.1.1.1",
        external_id="peer-1",
    )

    await WireGuardRepository.delete(AsyncMock(), service)

    assert delete_client.await_args is not None
    assert delete_client.await_args.args[0].protocol == "amneziawg"
    delete_row.assert_awaited_once()


async def test_delete_regular_client_keeps_default_protocol(mocker):
    """Обычный конфиг из БД удаляется без лишнего запроса списка клиентов."""
    _patch_amnesia_settings(mocker)
    mocker.patch.object(
        ServerRepository, "get_by_ip", AsyncMock(return_value=MagicMock(ip="1.1.1.1"))
    )
    get_clients = AsyncMock()
    delete_client = AsyncMock()
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient",
        return_value=_amnesia_client(
            get_clients=get_clients, delete_client=delete_client
        ),
    )
    mocker.patch("db.repositories.wg.ServiceRepository.delete", AsyncMock())
    service = MagicMock(
        link="vpn://config",
        config_data={"interface": {"address": "10.8.1.7/32"}},
        server_ip="1.1.1.1",
        external_id="peer-1",
    )

    await WireGuardRepository.delete(AsyncMock(), service)

    get_clients.assert_not_awaited()
    assert delete_client.await_args is not None
    assert delete_client.await_args.args[0].protocol == "amneziawg3"


async def test_delete_external_client_propagates_real_errors(mocker):
    """Ошибки Amnesia при удалении не глотаем."""
    _patch_amnesia_settings(mocker)
    mocker.patch.object(
        ServerRepository, "get_by_ip", AsyncMock(return_value=MagicMock(ip="1.1.1.1"))
    )
    request = httpx.Request("DELETE", f"{AMNESIA_URL}clients")
    response = httpx.Response(500, request=request)
    delete_client = AsyncMock(
        side_effect=httpx.HTTPStatusError(
            "500", request=request, response=response
        )
    )
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient",
        return_value=_amnesia_client(delete_client=delete_client),
    )

    with pytest.raises(httpx.HTTPStatusError):
        await WireGuardRepository.delete_external_client(
            AsyncMock(), "1.1.1.1", "peer-1"
        )


