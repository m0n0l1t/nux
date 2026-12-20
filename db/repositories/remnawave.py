from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
from remnawave import RemnawaveSDK
from remnawave.models import CreateUserRequestDto
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import REMNAWAVE_API, REMNAWAVE_BASE_URL, REMNAWAVE_SUB_URL, SQUAD
from core.logger import logger
from core.names import generate_unique_config_name
from db.models import Service
from db.repositories.nux_service import ServiceRepository


def _panel_client() -> httpx.AsyncClient:
    """HTTP-клиент панели Remnawave.

    Берём уже настроенный клиент SDK (базовый URL с суффиксом `/api`, заголовок
    `Authorization`, служебные заголовки для http), но не используем типизированные
    модели ответа: в актуальных версиях панели (API 3.x) пользователь описывается
    полем `id`, а поля `uuid` больше нет, из-за чего `UserResponseDto` из
    `remnawave==2.8.0` падает на валидации (`uuid Field required`). Поэтому
    запросы шлём напрямую и разбираем сырой JSON. Клиент нужно закрыть после
    использования (`aclose`).
    """
    sdk = RemnawaveSDK(base_url=REMNAWAVE_BASE_URL, token=REMNAWAVE_API)
    return sdk.users.client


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
        squad_id = UUID(SQUAD) if SQUAD else None
        # CreateUserRequestDto строится через model_validate: pydantic объявляет
        # опциональные поля через Field(None, ...), и статический анализ
        # считает их обязательными аргументами конструктора.
        new_user_data = CreateUserRequestDto.model_validate({
            "username": name,
            "expire_at": datetime.now(UTC) + timedelta(days=expiration_days),
            "active_internal_squads": [squad_id] if squad_id else None,
        })
        payload = new_user_data.model_dump(mode="json", by_alias=True, exclude_none=True)

        client = _panel_client()
        try:
            response = await client.post("/users", json=payload)
            response.raise_for_status()
            body = response.json()
        finally:
            await client.aclose()

        # Панель оборачивает объект в {"response": {...}}.
        created_user = body.get("response", body) if isinstance(body, dict) else body
        if not isinstance(created_user, dict) or "shortUuid" not in created_user:
            keys = sorted(created_user) if isinstance(created_user, dict) else type(created_user).__name__
            raise RuntimeError(
                f"Неожиданный ответ Remnawave при создании пользователя (поля: {keys})"
            )

        # Ссылка подписки Remnawave строится по shortUuid, а не по uuid: панель
        # сама отдаёт её как `${SUB_PUBLIC_DOMAIN}/${shortUuid}`.
        short_uuid = created_user["shortUuid"]

        expiration = datetime.now() + timedelta(days=expiration_days)
        service = await ServiceRepository.create(
            db,
            user_id=user_id,
            service_type='remnawave',
            name=display_name or name,
            link=f"{REMNAWAVE_SUB_URL}{short_uuid}",
            external_id=str(created_user["id"]),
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
            # В актуальном API пользователь удаляется по числовому id
            # (`DELETE /users/{id}`); старые записи хранили uuid.
            client = _panel_client()
            try:
                response = await client.delete(f"/users/{service.external_id}")
                response.raise_for_status()
            except httpx.HTTPError as e:
                logger.warning("Ошибка удаления в Remnawave: %s", e)
            finally:
                await client.aclose()
        await ServiceRepository.delete(db, service)
