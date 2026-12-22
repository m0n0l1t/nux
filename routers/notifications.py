"""Уведомления в кабинете.

Объявление пишет админ в админке сайта (`POST /admin/notifications`), оно
уходит в Telegram и висит здесь, пока пользователь не нажмёт «Понятно».
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.schemas import NotificationListResponse, NotificationResponse
from db.database import get_db
from db.models import User
from db.repositories import NotificationRepository

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("", response_model=NotificationListResponse)
async def list_my_notifications(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(20, ge=1, le=100, description="Сколько объявлений вернуть"),
):
    """Непрочитанные объявления текущего пользователя — от новых к старым."""
    notifications = await NotificationRepository.list_unread(
        db, current_user.id, limit=limit
    )
    return NotificationListResponse(
        notifications=[
            NotificationResponse.model_validate(item) for item in notifications
        ]
    )


@router.post("/{notification_id}/read")
async def mark_notification_read(
    notification_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Отмечает объявление прочитанным — оно пропадает из кабинета."""
    await NotificationRepository.mark_read(db, notification_id, current_user.id)
    return {"ok": True}
