from datetime import UTC, datetime, timedelta

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.roles import (
    is_lifetime_expiration,
    is_lifetime_role,
    lifetime_expiration,
)
from db.models import Service, User


class ServiceRepository:
    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> Service:
        service = Service(**kwargs)
        db.add(service)
        await db.commit()
        await db.refresh(service)
        return service

    @staticmethod
    async def get_by_id(db: AsyncSession, service_id: int, user_id: int | None = None) -> Service | None:
        query = select(Service).where(Service.id == service_id)
        if user_id is not None:
            query = query.where(Service.user_id == user_id)
        result = await db.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_external_id(
        db: AsyncSession, service_type: str, external_id: str
    ) -> Service | None:
        """Сервис по его id во внешней системе.

        Нужен при привязке уже существующих конфигов: один и тот же клиент
        Amnesia или пользователь Remnawave не должен попасть в базу дважды.
        """
        result = await db.execute(
            select(Service).where(
                Service.service_type == service_type,
                Service.external_id == external_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_user(db: AsyncSession, user_id: int) -> list[Service]:
        result = await db.execute(
            select(Service)
            .where(Service.user_id == user_id)
            .order_by(Service.created_at.desc())
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_by_id_with_user(db: AsyncSession, service_id: int) -> Service | None:
        """Сервис вместе с владельцем — для админских экранов бота.

        Владелец загружается сразу (`selectinload`): в async-сессии ленивая
        подгрузка связи упадёт с `MissingGreenlet`.
        """
        result = await db.execute(
            select(Service)
            .options(selectinload(Service.user))
            .where(Service.id == service_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_all_with_users(
        db: AsyncSession, service_type: str | None = None
    ) -> list[Service]:
        """Все сервисы всех пользователей, новые сверху.

        Нужен админскому разделу бота, чтобы показать и почистить конфиги.
        """
        query = (
            select(Service)
            .options(selectinload(Service.user))
            .order_by(Service.created_at.desc(), Service.id.desc())
        )
        if service_type:
            query = query.where(Service.service_type == service_type)
        result = await db.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def list_for_admin(
        db: AsyncSession,
        search: str | None = None,
        service_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[Service]]:
        """Все услуги с владельцами и пагинацией — для админки сайта.

        Возвращает `(общее_количество, [услуги])`. Владельцы подгружаются сразу
        (`selectinload`): ответ собирается без ленивой подгрузки, иначе в
        async-сессии будет `MissingGreenlet`. `search` ищет по названию услуги,
        логину и Telegram ID владельца.
        """
        filters = []
        if service_type:
            filters.append(Service.service_type == service_type)
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            filters.append(
                or_(
                    Service.name.ilike(pattern),
                    User.username.ilike(pattern),
                    cast(User.telegram_id, String).like(pattern),
                )
            )

        query = (
            select(Service)
            .join(User, Service.user_id == User.id)
            .options(selectinload(Service.user))
            .where(*filters)
            .order_by(Service.created_at.desc(), Service.id.desc())
            .limit(limit)
            .offset(offset)
        )
        total_query = (
            select(func.count(Service.id))
            .join(User, Service.user_id == User.id)
            .where(*filters)
        )

        result = await db.execute(query)
        services = list(result.scalars().all())
        total = (await db.execute(total_query)).scalar() or 0
        return int(total), services

    @staticmethod
    async def get_by_telegram_id(db: AsyncSession, telegram_id: int, service_type: str) -> list[Service]:
        """Получить все сервисы пользователя по telegram_id."""
        result = await db.execute(
            select(Service)
            .join(User, Service.user_id == User.id)
            .where(User.telegram_id == telegram_id, Service.service_type == service_type)
            .order_by(Service.created_at.desc())

        )
        return list(result.scalars().all())

    @staticmethod
    async def get_expiring(
        db: AsyncSession, days: int, now: datetime | None = None
    ) -> list[Service]:
        """Сервисы, которые истекают в ближайшие `days` дней.

        Берём только активные сервисы пользователей с привязанным Telegram
        и без ранее отправленного уведомления (`expiry_notified_at`).
        `days_left()` отбрасывает дробную часть, поэтому «осталось `days`
        дней и меньше» — это `expiration_date < now + (days + 1)`.
        """
        now = now or datetime.now(UTC).replace(tzinfo=None)
        result = await db.execute(
            select(Service)
            .join(User, Service.user_id == User.id)
            .options(selectinload(Service.user))
            .where(
                Service.is_active.is_(True),
                Service.expiry_notified_at.is_(None),
                Service.expiration_date > now,
                Service.expiration_date < now + timedelta(days=days + 1),
                User.telegram_id.is_not(None),
                User.is_active.is_(True),
            )
            .order_by(Service.expiration_date)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_expired(
        db: AsyncSession, grace_hours: int = 0, now: datetime | None = None
    ) -> list[Service]:
        """Услуги, у которых срок истёк (с учётом грейс-периода) — на удаление.

        Владелец подгружается сразу (`selectinload`): после удаления нужно
        предупредить его в Telegram, а ленивая подгрузка в async-сессии упадёт
        с `MissingGreenlet`. Берём услуги независимо от `is_active`: истёкший
        срок — достаточное основание удалить и конфиг, и запись.
        """
        now = now or datetime.now(UTC).replace(tzinfo=None)
        threshold = now - timedelta(hours=max(grace_hours, 0))
        result = await db.execute(
            select(Service)
            .options(selectinload(Service.user))
            .where(Service.expiration_date <= threshold)
            .order_by(Service.expiration_date)
        )
        return list(result.scalars().all())

    @staticmethod
    async def mark_expiry_notified(db: AsyncSession, service: Service) -> Service:
        """Запоминает, что пользователя уже предупредили о скором окончании."""
        service.expiry_notified_at = datetime.now(UTC).replace(tzinfo=None)
        await db.commit()
        await db.refresh(service)
        return service

    @staticmethod
    async def expiration_for_user(
        db: AsyncSession, user_id: int, days: int
    ) -> datetime:
        """Срок новой услуги с учётом роли владельца.

        Бессрочному пользователю сразу ставим далёкую дату, остальным — `days`
        дней от текущего момента (naive UTC, как и везде в моделях).
        """
        user = await db.get(User, user_id)
        if is_lifetime_role(user):
            return lifetime_expiration()
        return datetime.now(UTC).replace(tzinfo=None) + timedelta(days=days)

    @staticmethod
    def extend_expiration(
        service: Service, days: int, now: datetime | None = None
    ) -> datetime:
        """Сдвигает срок действия сервиса на `days` дней, не коммитя изменения.

        Дни прибавляются к текущему сроку, если он ещё не истёк, иначе — к
        текущему моменту: оплата не должна «сгорать» на уже истёкшей услуге.
        Коммит оставляет вызывающий — это нужно, чтобы подтверждение платежа
        и начисление дней шли одной транзакцией.

        Бессрочную услугу не двигаем: `9999-12-31` плюс дни уже не помещается в
        `datetime`, а срок ей всё равно не нужен.
        """
        now = now or datetime.now(UTC).replace(tzinfo=None)
        if is_lifetime_expiration(service.expiration_date):
            service.is_active = True
            service.expiry_notified_at = None
            service.updated_at = datetime.now()
            return service.expiration_date
        base = service.expiration_date
        if base is None or base < now:
            base = now
        service.expiration_date = base + timedelta(days=days)
        service.is_active = True
        # Срок сдвинулся — напоминание об окончании должно прийти заново
        service.expiry_notified_at = None
        service.updated_at = datetime.now()
        return service.expiration_date

    @staticmethod
    async def update(db: AsyncSession, service: Service, **kwargs) -> Service:
        for key, value in kwargs.items():
            if hasattr(service, key):
                setattr(service, key, value)
        service.updated_at = datetime.now()
        await db.commit()
        await db.refresh(service)
        return service

    @staticmethod
    async def deactivate(db: AsyncSession, service: Service) -> Service:
        service.is_active = False
        service.updated_at = datetime.now()
        await db.commit()
        await db.refresh(service)
        return service

    @staticmethod
    async def delete(db: AsyncSession, service: Service):
        await db.delete(service)
        await db.commit()

    @staticmethod
    async def get_by_user_name_type(
            db: AsyncSession,
            user_id: int,
            name: str,
            service_type: str
    ) -> Service | None:
        """
        Находит сервис по user_id, name и service_type.
        Возвращает Service или None.
        """
        result = await db.execute(
            select(Service)
            .where(
                and_(
                    Service.user_id == user_id,
                    Service.name == name,
                    Service.service_type == service_type
                )
            )
        )
        return result.scalar_one_or_none()