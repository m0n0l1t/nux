from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.schemas import InviteCreateRequest, InviteResponse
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
