"""Тесты админских эндпоинтов. Репозитории и БД замоканы."""

import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import (
    AdminStatsRepository,
    InviteRepository,
    RemnawaveRepository,
    ServerRepository,
    ServiceManager,
    ServiceRepository,
    UserRepository,
    WireGuardRepository,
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
    # Раздел внешних подписок: фильтр и кнопка загрузки, скрипт ходит на /admin/external
    assert "externalType" in response.text
    assert "/admin/external/link" in response.text
    # Переключатель темы: скрипт общий, кнопка на странице
    assert "data-theme-toggle" in response.text
    assert "/static/theme.js" in response.text
    # Скрытие столбцов таблиц: контейнеры меню в разметке, настройки — в sessionStorage
    assert "usersColumns" in response.text
    assert "nuxAdminColumns" in response.text
    assert ".hidden-col" in inside_style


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
            "role": "user",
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


async def test_admin_set_role_requires_valid_uuid(client):
    response = await client.post(
        "/admin/users/7/role",
        json={"role": "lifetime"},
        headers={"X-Admin-UUID": "wrong"},
    )

    assert response.status_code == 403


async def test_admin_set_role_lifetime(client, mocker, admin_headers):
    user = SimpleNamespace(id=7, username="vip", role="user")
    mocker.patch.object(UserRepository, "get_by_id", AsyncMock(return_value=user))
    set_role = mocker.patch.object(
        UserRepository,
        "set_role",
        AsyncMock(return_value=(SimpleNamespace(id=7, role="lifetime"), 2, [])),
    )

    response = await client.post(
        "/admin/users/7/role", json={"role": "lifetime"}, headers=admin_headers
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": 7,
        "role": "lifetime",
        "services_updated": 2,
        "warnings": [],
    }
    assert set_role.await_args.args[1] is user
    assert set_role.await_args.args[2] == "lifetime"


async def test_admin_set_role_returns_panel_warnings(client, mocker, admin_headers):
    user = SimpleNamespace(id=7, username="vip", role="user")
    mocker.patch.object(UserRepository, "get_by_id", AsyncMock(return_value=user))
    mocker.patch.object(
        UserRepository,
        "set_role",
        AsyncMock(
            return_value=(
                SimpleNamespace(id=7, role="lifetime"),
                1,
                ["Услуга «моб»: срок в панели Remnawave не обновлён"],
            )
        ),
    )

    response = await client.post(
        "/admin/users/7/role", json={"role": "lifetime"}, headers=admin_headers
    )

    assert response.status_code == 200
    assert response.json()["warnings"] == [
        "Услуга «моб»: срок в панели Remnawave не обновлён"
    ]


async def test_admin_set_role_unknown_user(client, mocker, admin_headers):
    mocker.patch.object(UserRepository, "get_by_id", AsyncMock(return_value=None))

    response = await client.post(
        "/admin/users/99/role", json={"role": "lifetime"}, headers=admin_headers
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Пользователь не найден"


async def test_admin_set_role_rejects_unknown_role(client, admin_headers):
    response = await client.post(
        "/admin/users/7/role", json={"role": "superuser"}, headers=admin_headers
    )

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


# ---- Внешние подписки: список и привязка ----


async def test_admin_external_requires_valid_uuid(client):
    response = await client.get("/admin/external", headers={"X-Admin-UUID": "wrong"})

    assert response.status_code == 403


async def test_admin_external_combines_sources(client, mocker, admin_headers):
    mocker.patch.object(
        WireGuardRepository,
        "list_external_clients",
        AsyncMock(
            return_value=(
                [
                    {
                        "kind": "wireguard",
                        "name": "Хитрый Барсук",
                        "client_id": "peer-1",
                        "server_ip": "10.0.0.1",
                        "protocol": "amneziawg3",
                        "status": "active",
                        "allowed_ips": "10.8.0.2",
                        "expires_at": 1893456000,
                    }
                ],
                ["10.0.0.9"],
            )
        ),
    )
    mocker.patch.object(
        RemnawaveRepository,
        "list_external_users",
        AsyncMock(
            return_value=[
                {
                    "external_id": "42",
                    "name": "nux-42-abcd",
                    "link": "https://sub.test/abcd",
                    "expiration_date": datetime(2026, 1, 1, 12, 0, 0),
                    "is_active": True,
                    "status": "ACTIVE",
                }
            ]
        ),
    )

    response = await client.get("/admin/external", headers=admin_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert {item["service_type"] for item in body["services"]} == {
        "wireguard",
        "remnawave",
    }
    # Недоступный сервер попал в подсказки, а не сломал ответ
    assert body["warnings"] == ["сервер 10.0.0.9"]

    wg_item = next(
        item for item in body["services"] if item["service_type"] == "wireguard"
    )
    assert wg_item["external_id"] == "peer-1"
    assert wg_item["server"] == "10.0.0.1"
    assert wg_item["protocol"] == "amneziawg3"
    assert wg_item["expiration_date"] == "2030-01-01T00:00:00"

    rw_item = next(
        item for item in body["services"] if item["service_type"] == "remnawave"
    )
    assert rw_item["link"] == "https://sub.test/abcd"


async def test_admin_external_survives_unreachable_panel(client, mocker, admin_headers):
    mocker.patch.object(
        WireGuardRepository,
        "list_external_clients",
        AsyncMock(side_effect=RuntimeError("Amnesia недоступна")),
    )
    mocker.patch.object(
        RemnawaveRepository,
        "list_external_users",
        AsyncMock(return_value=[]),
    )

    response = await client.get("/admin/external", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["services"] == []
    assert response.json()["warnings"] == ["Amnesia"]


async def test_admin_link_wireguard_orphan(client, mocker, admin_headers):
    user = SimpleNamespace(id=5, username="pistachio", telegram_id=123456)
    mocker.patch.object(
        UserRepository, "get_by_telegram_id", AsyncMock(return_value=user)
    )
    mocker.patch.object(
        ServiceRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    attach = AsyncMock(
        return_value=SimpleNamespace(
            id=21,
            user_id=5,
            service_type="wireguard",
            name="Хитрый Барсук",
            expiration_date=datetime(2026, 1, 1),
            is_active=True,
            server_ip="10.0.0.1",
        )
    )
    mocker.patch.object(WireGuardRepository, "attach_external_client", attach)

    response = await client.post(
        "/admin/external/link",
        json={
            "service_type": "wireguard",
            "external_id": "peer-1",
            "name": "Хитрый Барсук",
            "server_ip": "10.0.0.1",
            "user": "123456",
            "expiration_date": "2026-01-01T00:00:00",
            "is_active": True,
        },
        headers=admin_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == 21
    assert body["username"] == "pistachio"
    assert attach.await_args is not None
    assert attach.await_args.args[1] == 5
    assert attach.await_args.kwargs["client_id"] == "peer-1"
    assert attach.await_args.kwargs["server_ip"] == "10.0.0.1"


async def test_admin_link_remnawave_orphan(client, mocker, admin_headers):
    user = SimpleNamespace(id=7, username="walnut", telegram_id=None)
    mocker.patch.object(
        UserRepository, "get_by_username", AsyncMock(return_value=user)
    )
    mocker.patch.object(
        ServiceRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    attach = AsyncMock(
        return_value=SimpleNamespace(
            id=22,
            user_id=7,
            service_type="remnawave",
            name="nux-7-abcd",
            expiration_date=datetime(2026, 2, 1),
            is_active=True,
            server_ip="https://panel.test",
        )
    )
    mocker.patch.object(RemnawaveRepository, "attach_external_user", attach)

    response = await client.post(
        "/admin/external/link",
        json={
            "service_type": "remnawave",
            "external_id": "42",
            "name": "nux-7-abcd",
            "link": "https://sub.test/abcd",
            "user": "@walnut",
            "expiration_date": "2026-02-01T00:00:00",
        },
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json()["id"] == 22
    assert attach.await_args is not None
    assert attach.await_args.args[1] == 7
    assert attach.await_args.kwargs["panel_user_id"] == "42"
    assert attach.await_args.kwargs["link"] == "https://sub.test/abcd"


async def test_admin_link_unknown_user(client, mocker, admin_headers):
    mocker.patch.object(UserRepository, "get_by_username", AsyncMock(return_value=None))

    response = await client.post(
        "/admin/external/link",
        json={
            "service_type": "remnawave",
            "external_id": "42",
            "name": "nux-42-abcd",
            "user": "ghost",
        },
        headers=admin_headers,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Пользователь не найден"


async def test_admin_link_rejects_duplicate(client, mocker, admin_headers):
    mocker.patch.object(
        UserRepository,
        "get_by_username",
        AsyncMock(return_value=SimpleNamespace(id=7, username="walnut")),
    )
    mocker.patch.object(
        ServiceRepository,
        "get_by_external_id",
        AsyncMock(return_value=SimpleNamespace(id=1, user_id=2)),
    )

    response = await client.post(
        "/admin/external/link",
        json={
            "service_type": "remnawave",
            "external_id": "42",
            "name": "nux-42-abcd",
            "user": "walnut",
        },
        headers=admin_headers,
    )

    assert response.status_code == 409


async def test_admin_link_rejects_unknown_type(client, admin_headers):
    response = await client.post(
        "/admin/external/link",
        json={
            "service_type": "proxy",
            "external_id": "42",
            "name": "x",
            "user": "walnut",
        },
        headers=admin_headers,
    )

    assert response.status_code == 400


async def test_admin_link_wireguard_requires_server(client, mocker, admin_headers):
    mocker.patch.object(
        UserRepository,
        "get_by_username",
        AsyncMock(return_value=SimpleNamespace(id=7, username="walnut")),
    )
    mocker.patch.object(
        ServiceRepository, "get_by_external_id", AsyncMock(return_value=None)
    )

    response = await client.post(
        "/admin/external/link",
        json={
            "service_type": "wireguard",
            "external_id": "peer-1",
            "name": "Хитрый Барсук",
            "user": "walnut",
        },
        headers=admin_headers,
    )

    assert response.status_code == 400


async def test_admin_user_options(client, mocker, admin_headers):
    mocker.patch.object(
        UserRepository,
        "list_for_options",
        AsyncMock(
            return_value=[
                (1, "alice", 111),
                (2, "bob", None),
                (3, None, 333),
            ]
        ),
    )

    response = await client.get("/admin/users/options", headers=admin_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["users"][0] == {"id": 1, "username": "alice", "telegram_id": 111}
    assert body["users"][2] == {"id": 3, "username": None, "telegram_id": 333}


async def test_admin_user_options_requires_valid_uuid(client):
    response = await client.get(
        "/admin/users/options", headers={"X-Admin-UUID": "wrong"}
    )

    assert response.status_code == 403


async def test_admin_link_by_user_id_from_dropdown(client, mocker, admin_headers):
    """Выбор из выпадающего списка: id однозначен, без поиска по логину."""
    user = SimpleNamespace(id=9, username="dropdown", telegram_id=None)
    by_id = mocker.patch.object(
        UserRepository, "get_by_id", AsyncMock(return_value=user)
    )
    mocker.patch.object(
        ServiceRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    attach = mocker.patch.object(
        RemnawaveRepository,
        "attach_external_user",
        AsyncMock(
            return_value=SimpleNamespace(
                id=30,
                user_id=9,
                service_type="remnawave",
                name="nux-9-abcd",
                expiration_date=datetime(2026, 3, 1),
                is_active=True,
                server_ip="https://panel.test",
            )
        ),
    )

    response = await client.post(
        "/admin/external/link",
        json={
            "service_type": "remnawave",
            "external_id": "77",
            "name": "nux-9-abcd",
            "user_id": 9,
        },
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json()["user_id"] == 9
    by_id.assert_awaited_once()
    assert by_id.await_args.args[1] == 9
    assert attach.await_args.kwargs["panel_user_id"] == "77"


async def test_admin_link_without_user(client, admin_headers):
    response = await client.post(
        "/admin/external/link",
        json={"service_type": "remnawave", "external_id": "77", "name": "x"},
        headers=admin_headers,
    )

    assert response.status_code == 400


# ---- Внешние подписки: удаление из сервиса ----


async def test_admin_delete_external_requires_valid_uuid(client):
    response = await client.post(
        "/admin/external/delete",
        json={"service_type": "remnawave", "external_id": "42"},
        headers={"X-Admin-UUID": "wrong"},
    )

    assert response.status_code == 403


async def test_admin_delete_external_wireguard(client, mocker, admin_headers):
    mocker.patch.object(
        ServiceRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    delete = mocker.patch.object(
        WireGuardRepository, "delete_external_client", AsyncMock()
    )

    response = await client.post(
        "/admin/external/delete",
        json={
            "service_type": "wireguard",
            "external_id": "peer-1",
            "server_ip": "10.0.0.1",
            "protocol": "amneziawg",
        },
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    delete.assert_awaited_once()
    assert delete.await_args.args[1:] == ("10.0.0.1", "peer-1", "amneziawg")


async def test_admin_delete_external_remnawave(client, mocker, admin_headers):
    mocker.patch.object(
        ServiceRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    delete = mocker.patch.object(
        RemnawaveRepository, "delete_external_user", AsyncMock()
    )

    response = await client.post(
        "/admin/external/delete",
        json={"service_type": "remnawave", "external_id": "42"},
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    delete.assert_awaited_once()
    assert delete.await_args.args[0] == "42"


async def test_admin_delete_external_rejects_linked(client, mocker, admin_headers):
    mocker.patch.object(
        ServiceRepository,
        "get_by_external_id",
        AsyncMock(return_value=SimpleNamespace(id=1, user_id=2)),
    )
    delete = mocker.patch.object(
        RemnawaveRepository, "delete_external_user", AsyncMock()
    )

    response = await client.post(
        "/admin/external/delete",
        json={"service_type": "remnawave", "external_id": "42"},
        headers=admin_headers,
    )

    assert response.status_code == 409
    delete.assert_not_awaited()


async def test_admin_delete_external_rejects_unknown_type(client, admin_headers):
    response = await client.post(
        "/admin/external/delete",
        json={"service_type": "proxy", "external_id": "42"},
        headers=admin_headers,
    )

    assert response.status_code == 400


async def test_admin_delete_external_wireguard_requires_server(
    client, admin_headers
):
    response = await client.post(
        "/admin/external/delete",
        json={"service_type": "wireguard", "external_id": "peer-1"},
        headers=admin_headers,
    )

    assert response.status_code == 400


async def test_admin_delete_external_external_error(client, mocker, admin_headers):
    mocker.patch.object(
        ServiceRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    mocker.patch.object(
        WireGuardRepository,
        "delete_external_client",
        AsyncMock(side_effect=RuntimeError("Amnesia недоступна")),
    )

    response = await client.post(
        "/admin/external/delete",
        json={
            "service_type": "wireguard",
            "external_id": "peer-1",
            "server_ip": "10.0.0.1",
        },
        headers=admin_headers,
    )

    assert response.status_code == 502
    assert "внешнего сервиса" in response.json()["detail"]
