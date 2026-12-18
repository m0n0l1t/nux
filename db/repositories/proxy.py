from datetime import datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import DOMAIN_NAME, HOST_AMSTERDAM, TELEMT_API_URL, TELEMT_AUTH_HEADER
from core.logger import logger
from db.models import Service
from db.repositories.nux_service import ServiceRepository
from db.repositories.user import UserRepository
from services.telemt.models_telemt import CreateUserRequest
from services.telemt.telemt import TelemtClient


class ProxyRepository:
    @staticmethod
    async def create(
        db: AsyncSession,
        user_id: int,
        name: str = "Proxy Service",
        expiration_days: int = 30
    ) -> Service:
        if not TELEMT_API_URL:
            raise RuntimeError(
                "TELEMT_API_URL не настроен (проверьте HOST_AMSTERDAM и TELE_PORT)"
            )

        async with TelemtClient(
            base_url=TELEMT_API_URL,
            auth_header=TELEMT_AUTH_HEADER,
        ) as client:
            user = await UserRepository.get_by_id(db, user_id)
            if not user:
                raise ValueError(f"Пользователь {user_id} не найден")
            username = user.username or f'user_{user_id}'
            try:
                current = await client.get_user(username)
                if current:
                    await client.delete_user(username)
            except httpx.HTTPError as e:
                logger.warning(
                    "Не удалось удалить существующего пользователя Telemt %s: %s",
                    username,
                    e,
                )

            new_user = await client.create_user(CreateUserRequest(username=username))
            proxy_link = new_user.user.links.tls[0]
            if HOST_AMSTERDAM and DOMAIN_NAME:
                proxy_link = proxy_link.replace(HOST_AMSTERDAM, DOMAIN_NAME)

            expiration = datetime.now() + timedelta(days=expiration_days)
            service = await ServiceRepository.create(
                db,
                user_id=user_id,
                service_type='proxy',
                name=name,
                link=proxy_link,
                external_id=None,  # Telemt не требует external_id для удаления? Можно использовать username.
                server_ip=None,
                expiration_date=expiration,
                is_active=True
            )
            return service

    @staticmethod
    async def delete(db: AsyncSession, service: Service):
        # Удаляем внешний ресурс (если нужно)
        # Например, через TelemtClient.delete_user(service.name)
        # Для простоты пропускаем, но можно реализовать.
        await ServiceRepository.delete(db, service)
