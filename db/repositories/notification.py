"""Уведомления администратора.

Объявление создаётся в админке сайта (`POST /admin/notifications`), уходит в
Telegram и висит в кабинете, пока пользователь не нажмёт «Понятно» — тогда
появляется запись в `notification_reads`.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Notification, NotificationRead, User


class NotificationRepository:
    @staticmethod
    async def create(
        db: AsyncSession,
        message: str,
        title: str | None = None,
    ) -> Notification:
        """Сохраняет объявление (до рассылки — счётчики пока нулевые)."""
        notification = Notification(title=title, message=message)
        db.add(notification)
        await db.commit()
        await db.refresh(notification)
        return notification

    @staticmethod
    async def save_delivery_stats(
        db: AsyncSession,
        notification: Notification,
        total: int,
        sent: int,
        failed: int,
    ) -> Notification:
        """Записывает итоги рассылки в Telegram."""
        notification.telegram_total = total
        notification.telegram_sent = sent
        notification.telegram_failed = failed
        await db.commit()
        await db.refresh(notification)
        return notification

    @staticmethod
    async def list_recent(db: AsyncSession, limit: int = 50) -> list[Notification]:
        """История объявлений для админки — от новых к старым."""
        result = await db.execute(
            select(Notification)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    @staticmethod
    async def list_unread(
        db: AsyncSession, user_id: int, limit: int = 20
    ) -> list[Notification]:
        """Объявления, которые пользователь ещё не подтвердил.

        `exists`-подзапрос вместо `NOT IN`: так не нужно тащить список id в
        приложение и запрос одинаково работает на PostgreSQL и SQLite.
        """
        already_read = (
            select(NotificationRead.id)
            .where(
                NotificationRead.notification_id == Notification.id,
                NotificationRead.user_id == user_id,
            )
            .exists()
        )
        result = await db.execute(
            select(Notification)
            .where(~already_read)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    @staticmethod
    async def mark_read(db: AsyncSession, notification_id: int, user_id: int) -> bool:
        """Отмечает объявление прочитанным. False — отметка уже была или его нет."""
        notification = await db.execute(
            select(Notification.id).where(Notification.id == notification_id)
        )
        if notification.scalar_one_or_none() is None:
            # Без проверки вставка упёрлась бы во внешний ключ и дала 500
            return False

        existing = await db.execute(
            select(NotificationRead.id).where(
                NotificationRead.notification_id == notification_id,
                NotificationRead.user_id == user_id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            return False

        db.add(NotificationRead(notification_id=notification_id, user_id=user_id))
        await db.commit()
        return True

    @staticmethod
    async def list_telegram_recipients(db: AsyncSession) -> list[int]:
        """Telegram ID пользователей, которым можно писать: активные и привязанные."""
        result = await db.execute(
            select(User.telegram_id).where(
                User.telegram_id.is_not(None),
                User.is_active.is_(True),
            )
        )
        return [telegram_id for telegram_id in result.scalars().all() if telegram_id]
