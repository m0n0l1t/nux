"""Тесты админских эндпоинтов. Репозитории и БД замоканы."""

import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import (
    AdminStatsRepository,
    InviteRepository,
    ServerRepository,
    ServiceManager,
    ServiceRepository,
    UserRepository,
)

INVITE_BODY = {"expires_at": None, "x_admin_uuid": "test-admin-uuid"}


def _invite_dict() -> dict[str, object]:
    return {
        "id": 1,
        "code": "admin-invite",
        "creator_user_id": 1,
        "used_by_user_id": None,
        "created_at": datetime.now(),
        "used_at": None,
        "expires_at": None,
    }


async def test_admin_invite_requires_valid_uuid(client):
    response = await client.post(
        "/admin/invites",
        json=INVITE_BODY,
        headers={"X-Admin-UUID": "wrong"},
    )

    assert response.status_code == 403


async def test_admin_create_invite(client, mocker):
    mocker.patch.object(InviteRepository, "create", AsyncMock(return_value=_invite_dict()))

    response = await client.post(
        "/admin/invites",
        json=INVITE_BODY,
        headers={"X-Admin-UUID": "test-admin-uuid"},
    )

    assert response.status_code == 200
    assert response.json()["code"] == "admin-invite"


async def test_admin_topup_balance(client, mocker):
    mocker.patch.object(
        UserRepository,
        "get_by_username",
        AsyncMock(return_value=SimpleNamespace(id=2, username="topup_user")),
    )
    mocker.patch.object(UserRepository, "update_balance", AsyncMock(return_value=50.0))

    response = await client.post(
        "/admin/topup",
        json={"username": "topup_user", "amount_stars": 50},
        headers={"X-Admin-UUID": "test-admin-uuid"},
    )

    assert response.status_code == 200
    assert response.json() == {"balance_stars": 50.0, "username": "topup_user"}


async def test_admin_topup_unknown_user(client, mocker):
    mocker.patch.object(UserRepository, "get_by_username", AsyncMock(return_value=None))

    response = await client.post(
        "/admin/topup",
        json={"username": "ghost", "amount_stars": 10},
        headers={"X-Admin-UUID": "test-admin-uuid"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


async def test_create_first_user_when_users_exist(client, db_session, mocker):
    db_session.execute.return_value.scalars.return_value.all.return_value = [
        SimpleNamespace(id=1)
    ]

    response = await client.post(
        "/admin/create-first-user",
        json={"username": "root", "password": "strongpass"},
        headers={"X-Admin-UUID": "test-admin-uuid"},
    )

    assert response.status_code == 400


async def test_create_first_user_success(client, db_session, mocker):
    db_session.execute.return_value.scalars.return_value.all.return_value = []
    mocker.patch.object(
        UserRepository,
        "create",
        AsyncMock(return_value=SimpleNamespace(id=1, username="root")),
    )
    mocker.patch.object(UserRepository, "update_balance", AsyncMock(return_value=100.0))

    response = await client.post(
        "/admin/create-first-user",
        json={"username": "root", "password": "strongpass"},
        headers={"X-Admin-UUID": "test-admin-uuid"},
    )

    assert response.status_code == 200
    assert response.json() == {"message": "First user created", "user_id": 1}


async def test_admin_servers_requires_valid_uuid(client):
    response = await client.get("/admin/servers", headers={"X-Admin-UUID": "wrong"})

    assert response.status_code == 403


async def test_admin_list_servers(client, mocker):
    mocker.patch.object(
        ServerRepository,
        "get_all_with_load",
        AsyncMock(
            return_value=[
                (
                    SimpleNamespace(
                        id=1,
                        ip="10.0.0.1",
                        max_services=100,
                        is_active=True,
                        api_url=None,
                        endpoint_host=None,
                        endpoint_port=None,
                    ),
                    3,
                ),
                (
                    SimpleNamespace(
                        id=2,
                        ip="10.0.0.2",
                        max_services=100,
                        is_active=False,
                        api_url="https://amnesia-2.test/",
                        endpoint_host="vpn.example.com",
                        endpoint_port=443,
                    ),
                    0,
                ),
            ]
        ),
    )

    response = await client.get(
        "/admin/servers", headers={"X-Admin-UUID": "test-admin-uuid"}
    )

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": 1,
            "ip": "10.0.0.1",
            "max_services": 100,
            "is_active": True,
            "active_services": 3,
            "api_url": None,
            "endpoint_host": None,
            "endpoint_port": None,
        },
        {
            "id": 2,
            "ip": "10.0.0.2",
            "max_services": 100,
            "is_active": False,
            "active_services": 0,
            "api_url": "https://amnesia-2.test/",
            "endpoint_host": "vpn.example.com",
            "endpoint_port": 443,
        },
    ]


async def test_admin_upsert_server(client, mocker):
    upsert = AsyncMock(
        return_value=SimpleNamespace(
            id=7,
            ip="9.9.9.9",
            max_services=50,
            is_active=True,
            api_url="https://amnesia.test/",
            endpoint_host="vpn.example.com",
            endpoint_port=443,
        )
    )
    mocker.patch.object(ServerRepository, "upsert", upsert)

    response = await client.post(
        "/admin/servers",
        json={
            "ip": " 9.9.9.9 ",
            "max_services": 50,
            "api_url": "https://amnesia.test/",
            "endpoint_host": "vpn.example.com",
            "endpoint_port": 443,
        },
        headers={"X-Admin-UUID": "test-admin-uuid"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": 7,
        "ip": "9.9.9.9",
        "max_services": 50,
        "is_active": True,
        "active_services": 0,
        "api_url": "https://amnesia.test/",
        "endpoint_host": "vpn.example.com",
        "endpoint_port": 443,
    }
    # IP проверили на пробелы перед записью в БД
    assert upsert.await_args is not None
    assert upsert.await_args.args[1] == "9.9.9.9"
    assert upsert.await_args.kwargs["endpoint_host"] == "vpn.example.com"


async def test_admin_upsert_server_rejects_blank_ip(client):
    response = await client.post(
        "/admin/servers",
        json={"ip": "   "},
        headers={"X-Admin-UUID": "test-admin-uuid"},
    )

    assert response.status_code == 400


async def test_admin_page_serves_html(client):
    """Страница админки открывается только по админскому ключу."""
    response = await client.get("/admin?key=test-admin-uuid")

    assert response.status_code == 200
    assert "Админка" in response.text
    # Стили и скрипт вшиты в страницу — отдельных публичных файлов нет
    assert "__ADMIN_CSS__" not in response.text
    assert "admin-container" in response.text
    assert "nuxAdminKey" in response.text
    # CSS должен оказаться внутри тега стилей: вне его он вываливается
    # на страницу текстом (так ломался кабинет с тегом стилей во фрагменте)
    assert "<style></style>" not in response.text
    inside_style = response.text.partition("</style>")[0]
    assert ".admin-container" in inside_style
    # Раздел объявлений: форма отправки есть на странице
    assert "noticeText" in response.text
    # Переключатель темы: скрипт общий, кнопка на странице
    assert "data-theme-toggle" in response.text
    assert "/static/theme.js" in response.text


async def test_admin_page_hidden_without_key(client):
    response = await client.get("/admin")

    assert response.status_code == 404


async def test_admin_key_for_telegram_admin(client, telegram_admin):
    """Админ сайта получает ключ админки без ручного ввода."""
    response = await client.get("/admin/key")

    assert response.status_code == 200
    assert response.json()["key"] == os.environ["ADMIN_UUID"]


async def test_admin_key_for_db_admin(client, fake_user):
    """Явный флаг users.is_admin даёт ключ без привязки Telegram."""
    fake_user.is_admin = True

    response = await client.get("/admin/key")

    assert response.status_code == 200
    assert response.json()["key"] == os.environ["ADMIN_UUID"]


async def test_admin_key_denied_for_regular_user(client):
    """Авторизованному не-админу ключ не отдаётся."""
    response = await client.get("/admin/key")

    assert response.status_code == 403


async def test_admin_key_hidden_from_guest(guest_client):
    """Для гостя эндпоинт маскируется под несуществующий."""
    response = await guest_client.get("/admin/key")

    assert response.status_code == 404


async def test_admin_stats_requires_valid_uuid(client):
    response = await client.get("/admin/stats", headers={"X-Admin-UUID": "wrong"})

    assert response.status_code == 403


async def test_admin_stats_overview(client, mocker, admin_headers):
    mocker.patch.object(
        AdminStatsRepository,
        "get_overview",
        AsyncMock(
            return_value={
                "users_total": 10,
                "users_active": 8,
                "users_with_telegram": 6,
                "users_new_week": 3,
                "balance_total": 42.5,
                "services_total": 20,
                "services_active": 15,
                "services_expired": 4,
                "services_expiring_soon": 2,
                "services_wireguard": 9,
                "services_remnawave": 6,
                "stars_total": 100.0,
                "stars_payments": 5,
                "donations": [
                    {"currency": "RUB", "amount": 450.0, "count": 3}
                ],
            }
        ),
    )
    mocker.patch.object(
        ServerRepository,
        "get_all_with_load",
        AsyncMock(
            return_value=[
                (
                    SimpleNamespace(
                        id=1,
                        ip="10.0.0.1",
                        max_services=100,
                        is_active=True,
                        api_url=None,
                        endpoint_host=None,
                        endpoint_port=None,
                    ),
                    7,
                )
            ]
        ),
    )

    response = await client.get("/admin/stats", headers=admin_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["users_total"] == 10
    assert body["services_active"] == 15
    assert body["services_expiring_soon"] == 2
    assert body["stars_total"] == 100.0
    assert body["donations"] == [{"currency": "RUB", "amount": 450.0, "count": 3}]
    assert body["servers"] == [
        {
            "id": 1,
            "ip": "10.0.0.1",
            "max_services": 100,
            "is_active": True,
            "active_services": 7,
            "api_url": None,
            "endpoint_host": None,
            "endpoint_port": None,
        }
    ]


async def test_admin_users_requires_valid_uuid(client):
    response = await client.get("/admin/users", headers={"X-Admin-UUID": "wrong"})

    assert response.status_code == 403


async def test_admin_users_with_service_counts(client, mocker, admin_headers):
    user = SimpleNamespace(
        id=5,
        username="pistachio",
        telegram_id=123456,
        is_active=True,
        balance_stars=12.0,
        invite_code_used="invite-1",
        created_at=datetime(2025, 1, 2, 3, 4, 5),
    )
    list_users = AsyncMock(return_value=(1, [(user, 3, 2)]))
    mocker.patch.object(AdminStatsRepository, "list_users", list_users)

    response = await client.get(
        "/admin/users?search=pist&limit=10&offset=0", headers=admin_headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["limit"] == 10
    assert body["offset"] == 0
    assert body["users"] == [
        {
            "id": 5,
            "username": "pistachio",
            "telegram_id": 123456,
            "is_active": True,
            "is_admin": False,
            "balance_stars": 12.0,
            "invite_code_used": "invite-1",
            "created_at": "2025-01-02T03:04:05",
            "services_total": 3,
            "services_active": 2,
        }
    ]
    # Поиск и пагинация дошли до репозитория
    assert list_users.await_args is not None
    assert list_users.await_args.kwargs == {"search": "pist", "limit": 10, "offset": 0}


async def test_admin_users_rejects_bad_limit(client, admin_headers):
    response = await client.get("/admin/users?limit=0", headers=admin_headers)

    assert response.status_code == 422


async def test_admin_services_requires_valid_uuid(client):
    response = await client.get("/admin/services", headers={"X-Admin-UUID": "wrong"})

    assert response.status_code == 403


async def test_admin_list_services(client, mocker, admin_headers):
    service = SimpleNamespace(
        id=11,
        user_id=5,
        user=SimpleNamespace(username="pistachio", telegram_id=123456),
        service_type="wireguard",
        name="Хитрый Барсук",
        expiration_date=datetime.now() + timedelta(days=10),
        is_active=True,
        server_ip="10.0.0.1",
    )
    list_for_admin = AsyncMock(return_value=(1, [service]))
    mocker.patch.object(ServiceRepository, "list_for_admin", list_for_admin)

    response = await client.get(
        "/admin/services?service_type=wireguard&limit=10", headers=admin_headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    item = body["services"][0]
    assert item["id"] == 11
    assert item["username"] == "pistachio"
    assert item["telegram_id"] == 123456
    assert item["name"] == "Хитрый Барсук"
    assert item["days_left"] >= 9
    # Фильтр по типу дошёл до репозитория
    assert list_for_admin.await_args is not None
    assert list_for_admin.await_args.kwargs["service_type"] == "wireguard"


async def test_admin_delete_service(client, mocker, admin_headers):
    service = SimpleNamespace(id=11, service_type="wireguard", name="Хитрый Барсук")
    mocker.patch.object(
        ServiceRepository, "get_by_id_with_user", AsyncMock(return_value=service)
    )
    delete = AsyncMock()
    mocker.patch.object(ServiceManager, "delete_service", delete)

    response = await client.delete("/admin/services/11", headers=admin_headers)

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert delete.await_args is not None
    assert delete.await_args.args[1] is service


async def test_admin_delete_service_not_found(client, mocker, admin_headers):
    mocker.patch.object(
        ServiceRepository, "get_by_id_with_user", AsyncMock(return_value=None)
    )

    response = await client.delete("/admin/services/999", headers=admin_headers)

    assert response.status_code == 404
    assert response.json()["detail"] == "Услуга не найдена"


async def test_admin_delete_service_external_error(client, mocker, admin_headers):
    mocker.patch.object(
        ServiceRepository,
        "get_by_id_with_user",
        AsyncMock(return_value=SimpleNamespace(id=11, service_type="wireguard")),
    )
    mocker.patch.object(
        ServiceManager,
        "delete_service",
        AsyncMock(side_effect=RuntimeError("Amnesia недоступна")),
    )

    response = await client.delete("/admin/services/11", headers=admin_headers)

    assert response.status_code == 502
    assert "внешнего сервиса" in response.json()["detail"]
