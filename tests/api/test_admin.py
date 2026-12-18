"""Тесты админских эндпоинтов. Репозитории и БД замоканы."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import InviteRepository, ServerRepository, UserRepository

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
    assert upsert.await_args.args[1] == "9.9.9.9"
    assert upsert.await_args.kwargs["endpoint_host"] == "vpn.example.com"


async def test_admin_upsert_server_rejects_blank_ip(client):
    response = await client.post(
        "/admin/servers",
        json={"ip": "   "},
        headers={"X-Admin-UUID": "test-admin-uuid"},
    )

    assert response.status_code == 400
