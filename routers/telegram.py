from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.config import BOT_USERNAME
from core.schemas import TelegramConnectResponse
from db.database import get_db
from db.models import User
from db.repositories import InviteRepository

router = APIRouter(prefix="/telegram", tags=["Telegram"])


@router.post("/connect", response_model=TelegramConnectResponse)
async def connect_telegram(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Выдаёт код и deep-link для привязки Telegram к аккаунту сайта.

    Кодом служит инвайт, с которым зарегистрирован аккаунт: бот по нему находит
    пользователя и сохраняет его `telegram_id`. Так веб-аккаунт и Telegram
    связываются в одну запись, и дальше можно входить и через сайт, и через бота.
    """
    if current_user.telegram_id is not None:
        raise HTTPException(400, "Telegram already linked")

    code = current_user.invite_code_used
    if not code:
        raise HTTPException(400, "No invite code to link Telegram")

    # Инвайт должен действительно принадлежать этому пользователю
    invite = await InviteRepository.get_by_code(db, code)
    if not invite or invite.used_by_user_id != current_user.id:
        raise HTTPException(400, "No invite code to link Telegram")

    return TelegramConnectResponse(
        code=code,
        bot_username=BOT_USERNAME,
        deep_link=f"https://t.me/{BOT_USERNAME}?start={code}",
    )
