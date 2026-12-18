import os
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.schemas import (
    AdminCreateUserRequest,
    AdminInviteCreateRequest,
    AdminTopUpRequest,
    BalanceResponse,
    InviteResponse,
    RegisterResponse,
    ServerResponse,
    ServerUpsertRequest,
)
from db.database import get_db
from db.models import User
from db.repositories import InviteRepository, ServerRepository, UserRepository

router = APIRouter(prefix="/admin", tags=["Admin"])

# В режиме разработки используем default значение ADMIN_UUID = os.getenv("ADMIN_UUID") or os.getenv("ADMIN_UUID_DEV", "admin-secret-dev")
if "ADMIN_UUID" not in os.environ and "ADMIN_UUID_DEV" not in os.environ:
    print("⚠️  WARNING: ADMIN_UUID не установлен. Используется insecure default!")
ADMIN_UUID = os.getenv("ADMIN_UUID") or os.getenv("ADMIN_UUID_DEV", "admin-secret-dev")

@router.post("/invites", response_model=InviteResponse)
async def admin_create_invite(
    request: AdminInviteCreateRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")
    # берём первого пользователя как админа
    result = await db.execute(select(User).limit(1))
    admin = result.scalar_one_or_none()
    if not admin:
        raise HTTPException(400, "No user exists")
    invite = await InviteRepository.create(db, admin.id, request.expires_at)
    return invite

@router.post("/topup", response_model=BalanceResponse)
async def admin_topup_balance(
    request: AdminTopUpRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Админское начисление звёзд пользователю (для тестов)"""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")

    # Ищем пользователя по username или user_id
    user = None
    if request.username:
        user = await UserRepository.get_by_username(db, request.username)
    elif request.user_id:
        user = await UserRepository.get_by_id(db, request.user_id)

    if not user:
        raise HTTPException(404, "User not found")

    new_balance = await UserRepository.update_balance(db, user.id, request.amount_stars)

    return BalanceResponse(balance_stars=new_balance, username=user.username or "")


@router.post("/create-first-user", response_model=RegisterResponse)
async def create_first_user(
    request: AdminCreateUserRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Создать первого пользователя без инвайта (только для настройки)"""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")

    # Проверяем что пользователей ещё нет
    result = await db.execute(select(User))
    users = result.scalars().all()

    if len(users) > 0:
        raise HTTPException(400, "Пользователи уже существуют. Используйте /auth/register")

    # Создаём пользователя
    user = await UserRepository.create(db, request.username, request.password, invite_code="admin")

    # Начисляем тестовые звёзды
    await UserRepository.update_balance(db, user.id, 100)

    return {"message": "First user created", "user_id": user.id}


@router.get("/servers", response_model=list[ServerResponse])
async def admin_list_servers(
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Список серверов с нагрузкой — показывает, есть ли кому выдавать услуги."""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")

    rows = await ServerRepository.get_all_with_load(db)
    return [
        ServerResponse(
            id=server.id,
            ip=server.ip,
            max_services=server.max_services,
            is_active=server.is_active,
            active_services=count,
            api_url=server.api_url,
            endpoint_host=server.endpoint_host,
            endpoint_port=server.endpoint_port,
        )
        for server, count in rows
    ]


@router.post("/servers", response_model=ServerResponse)
async def admin_upsert_server(
    request: ServerUpsertRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Добавить или обновить сервер — работает без доступа к БД и .env."""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")

    ip = request.ip.strip()
    if not ip:
        raise HTTPException(400, "IP сервера не может быть пустым")

    server = await ServerRepository.upsert(
        db,
        ip,
        max_services=request.max_services,
        is_active=request.is_active,
        api_url=request.api_url,
        endpoint_host=request.endpoint_host,
        endpoint_port=request.endpoint_port,
    )
    return ServerResponse(
        id=server.id,
        ip=server.ip,
        max_services=server.max_services,
        is_active=server.is_active,
        api_url=server.api_url,
        endpoint_host=server.endpoint_host,
        endpoint_port=server.endpoint_port,
    )
