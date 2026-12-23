"""Предложения по улучшению сервиса.

Пользователь пишет идею в боте (`services/bot/handlers/feedback.py`), она
сохраняется здесь и сразу уходит администратору. Раздел «💡 Идеи» админки
бота читает накопленные предложения через `list_recent`.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from db.models import Feedback

# Статусы предложения
STATUS_NEW = "new"
STATUS_PROCESSED = "processed"


class FeedbackRepository:
    @staticmethod
    async def create(db: AsyncSession, user_id: int, message: str) -> Feedback:
        """Сохраняет предложение пользователя."""
        feedback = Feedback(user_id=user_id, message=message)
        db.add(feedback)
        await db.commit()
        await db.refresh(feedback)
        return feedback

    @staticmethod
    async def list_recent(db: AsyncSession, limit: int = 100) -> list[Feedback]:
        """Предложения вместе с авторами — от новых к старым.

        Владельцы подгружаются сразу (`selectinload`): в async-сессии ленивая
        подгрузка связи упадёт с `MissingGreenlet`.
        """
        result = await db.execute(
            select(Feedback)
            .options(selectinload(Feedback.user))
            .order_by(Feedback.created_at.desc(), Feedback.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_by_id(db: AsyncSession, feedback_id: int) -> Feedback | None:
        result = await db.execute(select(Feedback).where(Feedback.id == feedback_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_id_with_user(
        db: AsyncSession, feedback_id: int
    ) -> Feedback | None:
        """Предложение вместе с автором — для карточки в админке бота."""
        result = await db.execute(
            select(Feedback)
            .options(selectinload(Feedback.user))
            .where(Feedback.id == feedback_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def mark_processed(
        db: AsyncSession, feedback_id: int
    ) -> Feedback | None:
        """Отмечает предложение обработанным. None — такого предложения нет."""
        feedback = await FeedbackRepository.get_by_id(db, feedback_id)
        if feedback is None:
            return None
        if feedback.status != STATUS_PROCESSED:
            feedback.status = STATUS_PROCESSED
            await db.commit()
            await db.refresh(feedback)
        return feedback
