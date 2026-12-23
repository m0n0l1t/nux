from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.roles import is_lifetime_expiration
from core.schemas import (
    WireGuardCreateRequest,
    WireGuardListResponse,
    WireGuardResponse,
)
from core.utils import days_left
from db.database import get_db
from db.models import User
from db.repositories import ServiceRepository, WireGuardRepository
from services.amnezia.wireguard_models import parse_connection_info

router = APIRouter(prefix="/wireguard", tags=["WireGuard"])


@router.post("", response_model=WireGuardResponse)
async def create_wireguard(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    request: WireGuardCreateRequest | None = None,
):
    # Без названия репозиторий придумает забавное сам
    svc = await WireGuardRepository.create(
        db, current_user.id, request.name if request else None
    )
    address, public_key = parse_connection_info(svc.link)
    return WireGuardResponse(
        id=svc.id,
        name=svc.name,
        expiration_date=svc.expiration_date,
        days_left=days_left(svc.expiration_date),
        lifetime=is_lifetime_expiration(svc.expiration_date),
        address=address,
        public_key=public_key,
    )


@router.get("", response_model=list[WireGuardListResponse])
async def list_wireguard(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    services = await ServiceRepository.get_by_user(db, current_user.id)
    result = []
    for s in services:
        address, public_key = parse_connection_info(s.link)
        result.append(
            WireGuardListResponse(
                id=s.id,
                name=s.name,
                expiration_date=s.expiration_date,
                days_left=days_left(s.expiration_date),
                lifetime=is_lifetime_expiration(s.expiration_date),
                address=address,
                public_key=public_key,
            )
        )
    return result


@router.get("/{service_id}/config")
async def download_wireguard_config(
    service_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    svc = await ServiceRepository.get_by_id(db, service_id, current_user.id)
    if not svc or not svc.link:
        raise HTTPException(404, "Service not found")

    config = await WireGuardRepository.build_config(db, svc)
    return PlainTextResponse(
        content=config,
        media_type="text/plain",
        headers={
            "Content-Disposition": f"attachment; filename=computer_{svc.name}.conf"
        },
    )


@router.delete("/{service_id}")
async def delete_wireguard(
    service_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    svc = await ServiceRepository.get_by_id(db, service_id, current_user.id)
    if not svc:
        raise HTTPException(404, "Service not found")
    await WireGuardRepository.delete(db, svc)
    return {"ok": True}
