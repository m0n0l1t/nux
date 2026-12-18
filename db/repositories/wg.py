from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import AMNESIA_API_KEY, AMNESIA_URL
from core.logger import logger
from core.names import generate_unique_config_name
from db.models import Server, Service
from db.repositories.nux_service import ServiceRepository
from db.repositories.server import ServerRepository
from services.amnezia.amnesia import AmnesiaAdminClient
from services.amnezia.models_amnesia import (
    CreateClientRequest,
    DeleteClientRequest,
)
from services.amnezia.wireguard_models import (
    AmneziaServerConfig,
    client_config_text,
    parse_client_config,
)

# Единственный источник истины для протокола — чтобы не забыть поменять в трёх местах
DEFAULT_PROTOCOL = "amneziawg3"


class WireGuardRepository:
    @staticmethod
    def _api_settings(server: Server | None) -> tuple[str, str]:
        """URL Amnesia API и ключ: адрес — у сервера из БД, ключ — из `.env`."""
        api_url = (server.api_url if server and server.api_url else AMNESIA_URL) or ""
        if not api_url or not AMNESIA_API_KEY:
            raise RuntimeError(
                "AMNESIA_URL и AMNESIA_API_KEY должны быть настроены"
            )
        return api_url, AMNESIA_API_KEY

    @staticmethod
    def _server_payload(server: Server | None) -> dict | None:
        """Данные сервера для сборки .conf (plain dict, без ORM)."""
        if server is None:
            return None
        return {
            "ip": server.ip,
            "endpoint_host": server.endpoint_host,
            "endpoint_port": server.endpoint_port,
            "config_data": server.config_data,
        }

    @staticmethod
    async def _generate_name(db: AsyncSession, user_id: int) -> str:
        """Забавное название, не повторяющее уже выданные конфиги пользователя."""
        services = await ServiceRepository.get_by_user(db, user_id)
        existing = [
            service.name
            for service in services
            if service.service_type == "wireguard" and service.name
        ]
        return generate_unique_config_name(existing)

    @staticmethod
    async def create(
        db: AsyncSession,
        user_id: int,
        name: str | None = None,
        expiration_days: int = 30,
    ) -> Service:
        # Название необязательно: пустое заменяем сгенерированным
        name = (name or "").strip() or await WireGuardRepository._generate_name(
            db, user_id
        )

        # 1. Выбираем сервер с минимальной нагрузкой
        server_ip = await ServerRepository.select_best_server(db)
        server = await ServerRepository.get_by_ip(db, server_ip)
        api_url, api_key = WireGuardRepository._api_settings(server)

        async with AmnesiaAdminClient(
            base_url=api_url, api_key=api_key
        ) as client:
            logger.info(
                "Создание WireGuard-клиента '%s' на сервере %s", name, server_ip
            )

            new_client = await client.create_client(
                CreateClientRequest(
                    clientName=name,
                    protocol=DEFAULT_PROTOCOL,
                )
            )

            # Параметры сервера нужны для сборки .conf: без них подставить
            # Endpoint и обфускацию конкретного сервера не из чего.
            if server is not None and not server.config_data:
                await WireGuardRepository.sync_server_config(db, server, client)

            # Колонка `services.expiration_date` — `TIMESTAMP WITHOUT TIME ZONE`,
            # а asyncpg не умеет писать aware datetime в naive-колонку
            # ("can't subtract offset-naive and offset-aware datetimes").
            # Поэтому храним naive UTC, как и остальные даты в моделях.
            expiration = datetime.now(UTC).replace(tzinfo=None) + timedelta(
                days=expiration_days
            )

            service = await ServiceRepository.create(
                db,
                user_id=user_id,
                service_type="wireguard",
                name=name,
                link=new_client.client.config,      # vpn://-конфиг
                external_id=new_client.client.id,   # для PATCH/DELETE
                server_ip=server_ip,
                expiration_date=expiration,
                is_active=True,
                # Конфиг из Amnesia API сохраняем сразу: .conf собирается из БД
                config_data=parse_client_config(new_client.client.config),
            )

            logger.info(
                "Создан клиент %s (id=%s), срок до %s",
                name,
                new_client.client.id,
                expiration.isoformat(),
            )
            return service

    @staticmethod
    async def sync_server_config(
        db: AsyncSession,
        server: Server,
        client: AmnesiaAdminClient,
    ) -> None:
        """Кэширует в БД параметры AmneziaWG сервера из Amnesia API.

        `.conf` клиентов собираются по этим данным, поэтому обфускация и
        ключи берутся из фактического состояния сервера, а не из `.env`.
        Сбой Amnesia API не должен ломать создание услуги.
        """
        try:
            backup = await client.get_backup()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning(
                "Не удалось получить бэкап сервера %s: %s", server.ip, error
            )
            return

        protocol = (
            backup.amneziaWg2
            if DEFAULT_PROTOCOL == "amneziawg3"
            else backup.amnezia
        )
        if protocol is None:
            logger.warning(
                "В бэкапе сервера %s нет данных протокола %s",
                server.ip,
                DEFAULT_PROTOCOL,
            )
            return

        server.config_data = AmneziaServerConfig.from_backup(
            protocol.wgConfig,
            server_public_key=protocol.serverPublicKey,
            preshared_key=protocol.presharedKey,
        ).model_dump(mode="json", exclude_none=True)
        server.updated_at = datetime.now()
        await db.commit()
        logger.info("Сохранены параметры AmneziaWG сервера %s", server.ip)

    @staticmethod
    async def build_config(db: AsyncSession, service: Service) -> str:
        """Собирает `.conf` клиента из данных БД.

        Используются сохранённый конфиг сервиса и параметры того сервера,
        на котором он выдан (`service.server_ip`).
        """
        server = None
        if service.server_ip:
            server = await ServerRepository.get_by_ip(db, service.server_ip)

        return client_config_text(
            service.link,
            config_data=service.config_data,
            server=WireGuardRepository._server_payload(server),
        )

    @staticmethod
    async def delete(db: AsyncSession, service: Service) -> None:
        if service.server_ip and service.external_id:
            server = await ServerRepository.get_by_ip(db, service.server_ip)
            api_url, api_key = WireGuardRepository._api_settings(server)

            async with AmnesiaAdminClient(
                base_url=api_url, api_key=api_key
            ) as client:
                try:
                    await client.delete_client(
                        DeleteClientRequest(
                            clientId=service.external_id,
                            protocol=DEFAULT_PROTOCOL,
                        )
                    )
                    logger.info(
                        "Удалён клиент %s с сервера %s",
                        service.external_id,
                        service.server_ip,
                    )
                except httpx.HTTPStatusError as e:
                    # 404 — клиента уже нет на сервере, это не ошибка
                    if e.response.status_code == 404:
                        logger.warning(
                            "Клиент %s не найден на сервере %s, пропускаем",
                            service.external_id,
                            service.server_ip,
                        )
                    else:
                        logger.error(
                            "Ошибка удаления клиента %s: %s",
                            service.external_id,
                            e,
                        )
                        raise
                except httpx.HTTPError as e:
                    logger.error(
                        "Сетевая ошибка при удалении клиента %s: %s",
                        service.external_id,
                        e,
                    )
                    raise

        # Удаляем запись из БД
        await ServiceRepository.delete(db, service)
