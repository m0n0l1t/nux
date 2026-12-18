from datetime import UTC, datetime, timedelta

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
    def _proxy_link(user) -> str | None:
        """Первая TLS-ссылка пользователя Telemt с подменой хоста на домен."""
        links = getattr(getattr(user, "links", None), "tls", None)
        if not links:
            return None
        link = links[0]
        if HOST_AMSTERDAM and DOMAIN_NAME:
            link = link.replace(HOST_AMSTERDAM, DOMAIN_NAME)
        return link

    @staticmethod
    def _parse_expiration(value: str | None) -> datetime | None:
        """Разбирает `expiration_rfc3339` из Telemt в naive UTC для БД."""
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            logger.warning("Некорректная дата окончания прокси: %s", value)
            return None
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(UTC).replace(tzinfo=None)
        return parsed

    @staticmethod
    def telemt_username(service: Service, user=None) -> str:
        """Имя пользователя Telemt, за которым стоит сервис прокси.

        Привязанный сервис хранит имя в `external_id`; иначе это username
        владельца (или `user_<id>`, если username не задан).
        """
        if service.external_id:
            return service.external_id
        username = getattr(user, "username", None) if user is not None else None
        return username or f'user_{service.user_id}'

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
            proxy_link = ProxyRepository._proxy_link(new_user.user)
            if not proxy_link:
                raise RuntimeError("Telemt не вернул TLS-ссылку пользователя")

            expiration = datetime.now() + timedelta(days=expiration_days)
            service = await ServiceRepository.create(
                db,
                user_id=user_id,
                service_type='proxy',
                name=name,
                link=proxy_link,
                external_id=None,  # внешнее имя — username пользователя Nux
                server_ip=None,
                expiration_date=expiration,
                is_active=True
            )
            return service

    @staticmethod
    async def list_external_users(db: AsyncSession) -> list[dict]:
        """Пользователи Telemt, на которых не ссылается ни один сервис в БД."""
        if not TELEMT_API_URL:
            raise RuntimeError(
                "TELEMT_API_URL не настроен (проверьте HOST_AMSTERDAM и TELE_PORT)"
            )

        services = await ServiceRepository.get_all_with_users(db, 'proxy')
        known = {
            ProxyRepository.telemt_username(service, getattr(service, "user", None))
            for service in services
        }

        async with TelemtClient(
            base_url=TELEMT_API_URL,
            auth_header=TELEMT_AUTH_HEADER,
        ) as client:
            users = await client.list_users()

        return [
            {
                "kind": "proxy",
                "username": user.username,
                "link": ProxyRepository._proxy_link(user),
                "expiration": user.expiration_rfc3339,
                "total_octets": user.total_octets,
            }
            for user in users
            if user.username not in known
        ]

    @staticmethod
    async def attach_external_user(
        db: AsyncSession,
        user_id: int,
        *,
        username: str,
        link: str | None,
        expiration: str | None = None,
        expiration_days: int = 30,
    ) -> Service:
        """Привязывает существующего пользователя Telemt к аккаунту Nux."""
        user = await UserRepository.get_by_id(db, user_id)
        if user is None:
            raise ValueError(f"Пользователь {user_id} не найден")

        name = f"{user.username or f'user_{user.id}'}_proxy"
        existing = await ServiceRepository.get_by_user_name_type(
            db, user_id, name, 'proxy'
        )
        if existing:
            raise ValueError("У пользователя уже есть прокси")

        expires = ProxyRepository._parse_expiration(expiration) or (
            datetime.now() + timedelta(days=expiration_days)
        )
        return await ServiceRepository.create(
            db,
            user_id=user_id,
            service_type='proxy',
            name=name,
            link=link,
            # Имя в Telemt может не совпадать с username аккаунта Nux
            external_id=username,
            server_ip=None,
            expiration_date=expires,
            is_active=True,
        )

    @staticmethod
    async def delete_external_user(username: str) -> None:
        """Удаляет пользователя Telemt по имени. 404 — не ошибка."""
        if not TELEMT_API_URL:
            raise RuntimeError(
                "TELEMT_API_URL не настроен (проверьте HOST_AMSTERDAM и TELE_PORT)"
            )

        async with TelemtClient(
            base_url=TELEMT_API_URL,
            auth_header=TELEMT_AUTH_HEADER,
        ) as client:
            try:
                await client.delete_user(username)
                logger.info("Удалён пользователь Telemt %s", username)
            except httpx.HTTPStatusError as e:
                # 404 — пользователя уже нет в Telemt, это не ошибка
                if e.response.status_code == 404:
                    logger.warning(
                        "Пользователь Telemt %s не найден, пропускаем", username
                    )
                    return
                logger.error(
                    "Ошибка удаления пользователя Telemt %s: %s", username, e
                )
                raise
            except httpx.HTTPError as e:
                logger.error(
                    "Сетевая ошибка при удалении пользователя Telemt %s: %s",
                    username,
                    e,
                )
                raise

    @staticmethod
    async def delete(db: AsyncSession, service: Service) -> None:
        """Удаляет пользователя Telemt и запись сервиса в БД.

        В Telemt учётка одна на аккаунт Nux, поэтому внешний пользователь
        удаляется только если у владельца не остаётся других прокси — иначе
        снесли бы рабочие конфиги.
        """
        other_proxies = [
            item
            for item in await ServiceRepository.get_by_user(db, service.user_id)
            if item.service_type == 'proxy' and item.id != service.id
        ]
        if other_proxies:
            logger.info(
                "У пользователя %s есть другие прокси, аккаунт Telemt оставляем",
                service.user_id,
            )
            await ServiceRepository.delete(db, service)
            return

        user = await UserRepository.get_by_id(db, service.user_id)
        username = ProxyRepository.telemt_username(service, user)

        if not TELEMT_API_URL:
            logger.warning(
                "TELEMT_API_URL не настроен: удалена только запись прокси %s",
                username,
            )
            await ServiceRepository.delete(db, service)
            return

        await ProxyRepository.delete_external_user(username)
        await ServiceRepository.delete(db, service)
