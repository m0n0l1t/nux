from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SUBSCRIPTION_PERIOD_DAYS
from core.logger import logger
from core.roles import ROLE_LIFETIME, ROLES, lifetime_expiration
from core.security import hash_password, verify_password
from db.models import User
from db.repositories.nux_service import ServiceRepository
from db.repositories.remnawave import RemnawaveRepository


class UserRepository:
    @staticmethod
    async def get_by_username(db: AsyncSession, username: str) -> User | None:
        result = await db.execute(select(User).where(User.username == username))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_id(db: AsyncSession, user_id: int) -> User | None:
        result = await db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_invite(db: AsyncSession, code: str) -> User | None:
        # избегаем циклического импорта
        from db.repositories.invite import InviteRepository
        invite = await InviteRepository.get_by_code(db, code)
        if not invite:
            return None
        result = await db.execute(select(User).where(User.id == invite.used_by_user_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_telegram_id(db: AsyncSession, telegram_id: int) -> User | None:
        result = await db.execute(select(User).where(User.telegram_id == telegram_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def list_for_options(
        db: AsyncSession,
    ) -> list[tuple[int, str | None, int | None]]:
        """Все пользователи для выпадающего списка: id, логин, Telegram.

        Без подсчёта услуг и пагинации: админ выбирает владельца из списка, а не
        вспоминает его логин. Учётные записи без логина — в конце.
        """
        result = await db.execute(
            select(User.id, User.username, User.telegram_id).order_by(
                User.username.is_(None), User.username, User.id
            )
        )
        return [
            (user_id, username, telegram_id)
            for user_id, username, telegram_id in result.all()
        ]

    @staticmethod
    async def create(
        db: AsyncSession,
        username: str,
        password: str,
        invite_code: str | None = None
    ) -> User:
        hashed = hash_password(password)
        user = User(username=username, hashed_password=hashed, invite_code_used=invite_code)
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user

    @staticmethod
    async def create_from_telegram(
        db: AsyncSession,
        username: str,
        telegram_id: int,
        invite_code: str | None = None
    ) -> User:
        """Создаёт пользователя при регистрации через Telegram бота (без логина/пароля)."""
        user = User(
            telegram_id=telegram_id,
            invite_code_used=invite_code,
            telegram_registered=True,
            username=username,
            hashed_password=""  # пустой пароль, будет установлен при регистрации на сайте
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user

    @staticmethod
    async def attach_credentials(
        db: AsyncSession,
        user: User,
        username: str,
        password: str
    ) -> User | None:
        """Устанавливает логин/пароль существующему пользователю.

        Используется для аккаунтов, заведённых через Telegram-бота: логин и
        пароль добавляются к той же записи, чтобы в веб-кабинет можно было
        входить без Telegram. Возвращает None, если логин занят другим
        пользователем.
        """
        existing = await UserRepository.get_by_username(db, username)
        if existing and existing.id != user.id:
            return None

        user.username = username
        user.hashed_password = hash_password(password)
        await db.commit()
        await db.refresh(user)
        return user

    @staticmethod
    async def authenticate(db: AsyncSession, username: str, password: str) -> User | None:
        user = await UserRepository.get_by_username(db, username)
        if not user or not user.hashed_password:
            return None
        if not verify_password(password, user.hashed_password):
            return None
        return user

    @staticmethod
    async def set_role(
        db: AsyncSession, user: User, role: str
    ) -> tuple[User, int, list[str]]:
        """Меняет роль и подгоняет сроки услуг под неё.

        `lifetime` — услуги становятся бессрочными (далёкая дата окончания),
        `user` — им остаётся стандартный период подписки от текущего момента:
        прежний срок не восстановить, а мгновенно отключать услуги нечестно.

        Возвращает `(пользователь, сколько услуг изменено, предупреждения)`.
        Предупреждения — про услуги Remnawave, срок в панели которых обновить
        не удалось: роль всё равно меняется, но панель выключит подписку по
        старой дате.
        """
        if role not in ROLES:
            raise ValueError(f"Неизвестная роль: {role}")

        user.role = role
        if role == ROLE_LIFETIME:
            expiration = lifetime_expiration()
        else:
            expiration = datetime.now(UTC).replace(tzinfo=None) + timedelta(
                days=SUBSCRIPTION_PERIOD_DAYS
            )

        services = await ServiceRepository.get_by_user(db, user.id)
        warnings: list[str] = []
        for service in services:
            service.expiration_date = expiration
            service.is_active = True
            # Срок сдвинулся — напоминание об окончании должно прийти заново
            service.expiry_notified_at = None
            service.updated_at = datetime.now()

            if service.service_type != "remnawave" or not service.external_id:
                continue
            # Панель Remnawave выключает подписку по своей дате, поэтому
            # новый срок нужно продублировать в ней.
            try:
                await RemnawaveRepository.update_panel_expiration(
                    service.external_id, expiration
                )
            except Exception as exc:  # noqa: BLE001 — ошибка панели не отменяет роль
                logger.warning(
                    "Не удалось обновить срок в Remnawave для услуги %s: %s",
                    service.id,
                    exc,
                )
                warnings.append(
                    f"Услуга «{service.name}»: срок в панели Remnawave не обновлён"
                )

        await db.commit()
        await db.refresh(user)
        return user, len(services), warnings

    @staticmethod
    async def update_balance(db: AsyncSession, user_id: int, amount: float) -> float:
        """Обновляет баланс пользователя. amount может быть отрицательным."""
        user = await UserRepository.get_by_id(db, user_id)
        if not user:
            raise ValueError("User not found")
        user.balance_stars += amount
        await db.commit()
        await db.refresh(user)
        return user.balance_stars

    @staticmethod
    async def get_balance(db: AsyncSession, user_id: int) -> float:
        user = await UserRepository.get_by_id(db, user_id)
        return user.balance_stars if user else 0.0

    @staticmethod
    async def link_telegram_id(db: AsyncSession, user_id: int, telegram_id: int) -> bool:
        user = await UserRepository.get_by_id(db, user_id)
        if user and user.telegram_id is None:
            user.telegram_id = telegram_id
            await db.commit()
            return True
        return False