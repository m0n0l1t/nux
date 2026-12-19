from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

from remnawave import RemnawaveSDK
from remnawave.exceptions import ApiError
from remnawave.models import CreateUserRequestDto, CreateUserResponseDto
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import REMNAWAVE_API, REMNAWAVE_BASE_URL, REMNAWAVE_SUB_URL, SQUAD
from core.logger import logger
from core.names import generate_unique_config_name
from db.models import Service
from db.repositories.nux_service import ServiceRepository


class RemnawaveRepository:
    @staticmethod
    async def create(
        db: AsyncSession,
        user_id: int,
        name: str,
        expiration_days: int = 30,
        display_name: str | None = None,
    ) -> Service:
        """Создаёт пользователя Remnawave и запись сервиса в БД.

        `name` — имя пользователя Remnawave (латиница/цифры), `display_name` —
        название для интерфейса (если не задано — берётся `name`).
        """
        remnawave = RemnawaveSDK(base_url=REMNAWAVE_BASE_URL, token=REMNAWAVE_API)
        squad_id = UUID(SQUAD) if SQUAD else None
        # CreateUserRequestDto строится через model_validate: pydantic объявляет
        # опциональные поля через Field(None, ...), и статический анализ
        # считает их обязательными аргументами конструктора.
        new_user_data = CreateUserRequestDto.model_validate({
            "username": name,
            "expire_at": datetime.now(UTC) + timedelta(days=expiration_days),
            "active_internal_squads": [squad_id] if squad_id else None,
        })
        created_user = cast(
            CreateUserResponseDto,
            await remnawave.users.create_user(new_user_data),
        )

        expiration = datetime.now() + timedelta(days=expiration_days)
        service = await ServiceRepository.create(
            db,
            user_id=user_id,
            service_type='remnawave',
            name=display_name or name,
            link=f"{REMNAWAVE_SUB_URL}{created_user.uuid}",
            external_id=str(created_user.uuid),
            server_ip=REMNAWAVE_BASE_URL,
            expiration_date=expiration,
            is_active=True
        )
        return service

    @staticmethod
    async def create_for_user(
        db: AsyncSession,
        user_id: int,
        display_name: str | None = None,
        expiration_days: int = 30,
    ) -> Service:
        """Создаёт подписку для аккаунта: техническое имя + отображаемое название.

        Имя пользователя Remnawave строится из id аккаунта и uuid, а название
        для интерфейса берётся из `display_name` или подбирается забавным.
        """
        services = await ServiceRepository.get_by_user(db, user_id)
        existing = [
            s.name
            for s in services
            if s.service_type == "remnawave" and s.name
        ]
        username = f"nux-{user_id}-{uuid4().hex[:8]}"
        return await RemnawaveRepository.create(
            db,
            user_id,
            username,
            expiration_days=expiration_days,
            display_name=display_name or generate_unique_config_name(existing),
        )

    @staticmethod
    async def delete(db: AsyncSession, service: Service):
        if service.server_ip and service.external_id:
            remnawave = RemnawaveSDK(base_url=REMNAWAVE_BASE_URL, token=REMNAWAVE_API)
            try:
                await remnawave.users.delete_user(service.external_id)
            except ApiError as e:
                logger.warning("Ошибка удаления в Remnawave: %s", e)
        await ServiceRepository.delete(db, service)