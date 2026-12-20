from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.schemas import (
    LinkCredentialsRequest,
    RegisterResponse,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
)
from db.database import get_db
from db.models import Invite, User
from db.repositories import InviteRepository, UserRepository

router = APIRouter(tags=["Authentication"])


async def _attach_credentials(
    db: AsyncSession, invite: Invite, username: str, password: str
) -> User:
    """Добавляет логин/пароль аккаунту, уже заведённому по этому инвайту.

    Так пользователь, который начал регистрацию в Telegram-боте, может задать
    пароль и входить на сайт, даже если Telegram недоступен.
    """
    user_id = invite.used_by_user_id
    if user_id is None:
        raise HTTPException(400, "Инвайт недействителен")
    user = await UserRepository.get_by_id(db, user_id)
    if user is None:
        raise HTTPException(400, "Инвайт недействителен")
    if user.hashed_password:
        raise HTTPException(
            400, "У этого аккаунта уже есть логин и пароль — войдите под ними"
        )

    linked = await UserRepository.attach_credentials(db, user, username, password)
    if linked is None:
        raise HTTPException(400, "Логин уже занят")
    return linked


@router.post("/register", response_model=RegisterResponse)
async def register(
    request: UserRegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)]
):
    invite = await InviteRepository.get_by_code(db, request.invite_code)
    if not invite:
        raise HTTPException(400, "Инвайт не найден")
    if invite.expires_at and invite.expires_at < datetime.now():
        raise HTTPException(400, "Срок действия инвайта истёк")

    # Инвайт уже использован: аккаунт заведён через бота. Если пароля ещё нет —
    # привязываем логин/пароль к той же записи, а не создаём дубликат.
    if invite.used_by_user_id:
        user = await _attach_credentials(
            db, invite, request.username, request.password
        )
        return {"message": "Credentials linked", "user_id": user.id}

    if await UserRepository.get_by_username(db, request.username):
        raise HTTPException(400, "Логин уже занят")

    user = await UserRepository.create(db, request.username, request.password, request.invite_code)
    invite.used_by_user_id = user.id
    invite.used_at = datetime.now()
    await db.commit()
    return {"message": "Registered", "user_id": user.id}


@router.post("/link-credentials", response_model=RegisterResponse)
async def link_credentials(
    request: LinkCredentialsRequest,
    db: Annotated[AsyncSession, Depends(get_db)]
):
    """Задаёт логин/пароль аккаунту, зарегистрированному через Telegram-бота.

    Инвайт выступает ключом аккаунта: он уже привязан к пользователю, поэтому
    новый пользователь не создаётся.
    """
    invite = await InviteRepository.get_by_code(db, request.invite_code)
    if not invite:
        raise HTTPException(400, "Инвайт не найден")
    if not invite.used_by_user_id:
        raise HTTPException(
            400, "Инвайт ещё не использован — сначала зарегистрируйтесь в боте"
        )

    user = await _attach_credentials(db, invite, request.username, request.password)
    return {"message": "Credentials linked successfully", "user_id": user.id}


@router.post("/token", response_model=TokenResponse)
async def login(
    request: UserLoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)]
):
    user = await UserRepository.authenticate(db, request.username, request.password)
    if not user:
        raise HTTPException(401, "Неверный логин или пароль")
    from core.auth import create_access_token
    token = create_access_token({"sub": str(user.id)})
    return {"access_token": token, "token_type": "bearer"}
