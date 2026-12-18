"""Репозиторий прокси: удаление чистит и Telemt, и запись в БД."""

from unittest.mock import AsyncMock, MagicMock

from db.repositories import ProxyRepository

TELEMT_URL = "http://telemt:9091"


def _service(**kwargs) -> MagicMock:
    service = MagicMock()
    service.id = 3
    service.user_id = 7
    service.service_type = "proxy"
    service.name = "owner_proxy"
    service.is_active = True
    service.external_id = None
    for key, value in kwargs.items():
        setattr(service, key, value)
    return service


def _user(username: str | None) -> MagicMock:
    user = MagicMock()
    user.id = 7
    user.username = username
    return user


async def test_delete_proxy_removes_telemt_user(mocker, mock_external_clients):
    mocker.patch("db.repositories.proxy.TELEMT_API_URL", TELEMT_URL)
    mocker.patch(
        "db.repositories.proxy.ServiceRepository.get_by_user",
        AsyncMock(return_value=[_service()]),
    )
    delete_row = mocker.patch(
        "db.repositories.proxy.ServiceRepository.delete", AsyncMock()
    )
    mocker.patch(
        "db.repositories.proxy.UserRepository.get_by_id",
        AsyncMock(return_value=_user("owner")),
    )

    await ProxyRepository.delete(AsyncMock(), _service())

    mock_external_clients["telemt"].delete_user.assert_awaited_once_with("owner")
    delete_row.assert_awaited_once()


async def test_delete_proxy_keeps_telemt_user_while_other_proxies_exist(
    mocker, mock_external_clients
):
    """Учётка Telemt одна на аккаунт — её нельзя сносить, пока есть другие прокси."""
    mocker.patch("db.repositories.proxy.TELEMT_API_URL", TELEMT_URL)
    service = _service()
    mocker.patch(
        "db.repositories.proxy.ServiceRepository.get_by_user",
        AsyncMock(return_value=[service, _service(id=4)]),
    )
    delete_row = mocker.patch(
        "db.repositories.proxy.ServiceRepository.delete", AsyncMock()
    )
    get_user = mocker.patch(
        "db.repositories.proxy.UserRepository.get_by_id",
        AsyncMock(return_value=_user("owner")),
    )

    await ProxyRepository.delete(AsyncMock(), service)

    mock_external_clients["telemt"].delete_user.assert_not_awaited()
    get_user.assert_not_awaited()
    delete_row.assert_awaited_once()


async def test_delete_proxy_uses_fallback_username_without_user(
    mocker, mock_external_clients
):
    mocker.patch("db.repositories.proxy.TELEMT_API_URL", TELEMT_URL)
    mocker.patch(
        "db.repositories.proxy.ServiceRepository.get_by_user",
        AsyncMock(return_value=[_service()]),
    )
    mocker.patch("db.repositories.proxy.ServiceRepository.delete", AsyncMock())
    mocker.patch(
        "db.repositories.proxy.UserRepository.get_by_id",
        AsyncMock(return_value=None),
    )

    await ProxyRepository.delete(AsyncMock(), _service())

    mock_external_clients["telemt"].delete_user.assert_awaited_once_with("user_7")


async def test_delete_proxy_prefers_external_id_over_username(
    mocker, mock_external_clients
):
    """Привязанный прокси может жить под «чужим» именем Telemt."""
    mocker.patch("db.repositories.proxy.TELEMT_API_URL", TELEMT_URL)
    mocker.patch(
        "db.repositories.proxy.ServiceRepository.get_by_user",
        AsyncMock(return_value=[_service(external_id="legacy_user")]),
    )
    mocker.patch("db.repositories.proxy.ServiceRepository.delete", AsyncMock())
    mocker.patch(
        "db.repositories.proxy.UserRepository.get_by_id",
        AsyncMock(return_value=_user("owner")),
    )

    await ProxyRepository.delete(AsyncMock(), _service(external_id="legacy_user"))

    mock_external_clients["telemt"].delete_user.assert_awaited_once_with("legacy_user")


async def test_delete_proxy_without_telemt_url_removes_only_db_row(
    mocker, mock_external_clients
):
    mocker.patch("db.repositories.proxy.TELEMT_API_URL", None)
    mocker.patch(
        "db.repositories.proxy.ServiceRepository.get_by_user",
        AsyncMock(return_value=[_service()]),
    )
    delete_row = mocker.patch(
        "db.repositories.proxy.ServiceRepository.delete", AsyncMock()
    )
    mocker.patch(
        "db.repositories.proxy.UserRepository.get_by_id",
        AsyncMock(return_value=_user(None)),
    )

    await ProxyRepository.delete(AsyncMock(), _service())

    mock_external_clients["telemt"].delete_user.assert_not_awaited()
    delete_row.assert_awaited_once()
