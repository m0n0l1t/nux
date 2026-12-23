from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.schemas import InviteCreateRequest, InviteResponse, InviteSummaryResponse
from db.database import get_db
from db.models import User
from db.repositories import InviteRepository

router = APIRouter(prefix="/invites", tags=["Invites"])

@router.post("", response_model=InviteResponse)
async def create_invite(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    request: InviteCreateRequest | None = None,
):
    expires_at = request.expires_at if request else None
    invite = await InviteRepository.create(db, current_user.id, expires_at)
    return invite

@router.get("", response_model=list[InviteResponse])
async def list_invites(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    invites = await InviteRepository.get_by_creator(db, current_user.id)
    return invites

@router.get("/summary", response_model=InviteSummaryResponse)
async def invite_summary(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Счётчики инвайтов и ссылки только по рабочим — то, что рисует кабинет.

    Полный список вместе с использованными отдаёт `GET /invites`; интерфейсы
    его больше не запрашивают, потому что история только заслоняет полезное.
    """
    invites = await InviteRepository.get_by_creator(db, current_user.id)
    unused = [invite for invite in invites if InviteRepository.is_available(invite)]
    used = sum(1 for invite in invites if invite.used_by_user_id is not None)
    return InviteSummaryResponse(
        quota=current_user.invite_quota,
        unused=len(unused),
        used=used,
        invites=[InviteResponse.model_validate(invite) for invite in unused],
    )
