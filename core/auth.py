from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import ExpiredSignatureError, JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    ALGORITHM,
    SECRET_KEY,
    is_admin_telegram_id,
)
from db.database import get_db
from db.models import User

security = HTTPBearer()


def create_access_token(data: dict[str, Any]) -> str:
    to_encode = data.copy()
    expire = datetime.now() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    # Приводим sub к строке, если он есть
    if "sub" in to_encode:
        to_encode["sub"] = str(to_encode["sub"])
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(security)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = payload.get("sub")
        if user_id is None:
            raise HTTPException(401, "Invalid token")
    except (JWTError, ExpiredSignatureError):
        raise HTTPException(401, "Invalid or expired token")
    # локальный импорт, чтобы избежать циклической зависимости auth <-> repositories.user
    from db.repositories.user import UserRepository
    user = await UserRepository.get_by_id(db, int(user_id))
    if not user or not user.is_active:
        raise HTTPException(401, "User inactive or not found")
    return user


def is_site_admin(user: User | None) -> bool:
    """Админ ли пользователь на сайте.

    Права даёт либо явный флаг `users.is_admin` в БД, либо привязка Telegram
    к `ADMIN_TG` — та же, по которой работает админка в боте.
    """
    if not user:
        return False
    # `getattr`: у тестовых заглушек флага может не быть
    return bool(getattr(user, "is_admin", False)) or is_admin_telegram_id(
        user.telegram_id
    )


async def get_admin_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Текущий пользователь, если он админ сайта; остальным — 403."""
    if not is_site_admin(current_user):
        raise HTTPException(403, "Недостаточно прав")
    return current_user
