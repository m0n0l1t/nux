"""Тесты синхронизации таблицы `servers` со списком SERVERS_IP_LIST."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from db import init_servers as init_servers_module
from db.init_servers import init_servers, parse_servers_ip_list


def _session_with_existing(ips: list[str]) -> AsyncMock:
    """Мок сессии, у которой в таблице servers уже есть перечисленные IP."""
    session = AsyncMock()
    session.add = MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = [
        SimpleNamespace(ip=ip) for ip in ips
    ]
    session.execute.return_value = result
    return session


def test_parse_servers_ip_list_strips_spaces():
    assert parse_servers_ip_list("1.2.3.4, 5.6.7.8 ,,") == ["1.2.3.4", "5.6.7.8"]


def test_parse_servers_ip_list_empty():
    assert parse_servers_ip_list("") == []
    assert parse_servers_ip_list(None) == []


async def test_init_servers_adds_missing(monkeypatch):
    monkeypatch.setattr(init_servers_module, "SERVERS_IP_LIST", "1.1.1.1, 2.2.2.2")
    session = _session_with_existing(["1.1.1.1"])

    added = await init_servers(session)

    assert added == ["2.2.2.2"]
    session.add.assert_called_once()
    server = session.add.call_args.args[0]
    assert server.ip == "2.2.2.2"
    assert server.max_services == 100
    assert server.is_active is True
    session.commit.assert_awaited_once()


async def test_init_servers_does_not_touch_existing(monkeypatch):
    monkeypatch.setattr(init_servers_module, "SERVERS_IP_LIST", "1.1.1.1")
    session = _session_with_existing(["1.1.1.1"])

    added = await init_servers(session)

    assert added == []
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


async def test_init_servers_without_env(monkeypatch):
    monkeypatch.setattr(init_servers_module, "SERVERS_IP_LIST", None)
    session = AsyncMock()
    session.add = MagicMock()

    added = await init_servers(session)

    assert added == []
    session.execute.assert_not_awaited()
    session.commit.assert_not_awaited()
