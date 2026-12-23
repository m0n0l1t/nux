from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
from sqlalchemy import select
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
ProtocolName = Literal["amneziawg", "amneziawg3", "xray"]
DEFAULT_PROTOCOL: ProtocolName = "amneziawg3"

# Сколько клиентов запрашивать у Amnesia за одну страницу
CLIENTS_PAGE_SIZE = 100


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
            expiration = await ServiceRepository.expiration_for_user(
                db, user_id, expiration_days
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
    async def list_external_clients(
        db: AsyncSession,
    ) -> tuple[list[dict], list[str]]:
        """Клиенты Amnesia, на которые не ссылается ни один сервис в БД.

        Возвращает `(бесхозные клиенты, IP недоступных серверов)`. Клиенты —
        обычные словари: их показывает админский раздел бота, а хранить их
        удобно в FSM-данных. xray пропускаем — это не наш тип сервиса.
        """
        known = set(
            (
                await db.execute(
                    select(Service.external_id).where(
                        Service.service_type == "wireguard",
                        Service.external_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )

        orphans: list[dict] = []
        unreachable: list[str] = []
        for server in await ServerRepository.get_active_servers(db):
            try:
                api_url, api_key = WireGuardRepository._api_settings(server)
                async with AmnesiaAdminClient(
                    base_url=api_url, api_key=api_key
                ) as client:
                    skip = 0
                    while True:
                        page = await client.get_clients(
                            skip=skip, limit=CLIENTS_PAGE_SIZE
                        )
                        for item in page.items:
                            for peer in item.peers:
                                if peer.id in known or peer.protocol == "xray":
                                    continue
                                orphans.append(
                                    {
                                        "kind": "wireguard",
                                        "name": item.username,
                                        "client_id": peer.id,
                                        "server_ip": server.ip,
                                        "protocol": peer.protocol,
                                        "status": peer.status,
                                        "allowed_ips": ", ".join(peer.allowedIps),
                                        "expires_at": peer.expiresAt,
                                    }
                                )
                        skip += len(page.items)
                        if not page.items or skip >= page.total:
                            break
            except (httpx.HTTPError, RuntimeError, ValueError) as error:
                logger.warning(
                    "Не удалось получить клиентов сервера %s: %s", server.ip, error
                )
                unreachable.append(server.ip)

        return orphans, unreachable

    @staticmethod
    async def attach_external_client(
        db: AsyncSession,
        user_id: int,
        *,
        name: str,
        client_id: str,
        server_ip: str,
        expires_at: int | None = None,
        is_active: bool = True,
    ) -> Service:
        """Привязывает существующий клиент Amnesia к аккаунту Nux.

        Amnesia не отдаёт приватный ключ клиента, поэтому `link` и
        `config_data` остаются пустыми: .conf такого сервиса не собирается,
        но конфиг оказывается в БД и им можно управлять из бота и админки.
        """
        expiration = (
            datetime.fromtimestamp(expires_at, UTC).replace(tzinfo=None)
            if expires_at
            else datetime.now(UTC).replace(tzinfo=None) + timedelta(days=30)
        )
        return await ServiceRepository.create(
            db,
            user_id=user_id,
            service_type="wireguard",
            name=name,
            link=None,
            external_id=client_id,
            server_ip=server_ip,
            expiration_date=expiration,
            is_active=is_active,
        )

    @staticmethod
    async def delete_external_client(
        db: AsyncSession,
        server_ip: str,
        client_id: str,
        protocol: str = DEFAULT_PROTOCOL,
    ) -> None:
        """Удаляет клиента Amnesia, у которого нет записи в БД.

        `protocol` берётся из списка клиентов: у бесхозного peer протокол
        может отличаться от того, с которым создаются новые клиенты.
        """
        server = await ServerRepository.get_by_ip(db, server_ip)
        api_url, api_key = WireGuardRepository._api_settings(server)

        async with AmnesiaAdminClient(
            base_url=api_url, api_key=api_key
        ) as client:
            request = DeleteClientRequest.model_validate(
                {"clientId": client_id, "protocol": protocol}
            )
            try:
                await client.delete_client(request)
                logger.info("Удалён клиент %s с сервера %s", client_id, server_ip)
            except httpx.HTTPStatusError as e:
                # 404 — клиента уже нет на сервере, это не ошибка
                if e.response.status_code == 404:
                    logger.warning(
                        "Клиент %s не найден на сервере %s, пропускаем",
                        client_id,
                        server_ip,
                    )
                    return
                logger.error("Ошибка удаления клиента %s: %s", client_id, e)
                raise

    @staticmethod
    async def _client_protocol(
        client: AmnesiaAdminClient, client_id: str
    ) -> ProtocolName | None:
        """Протокол клиента по его id в Amnesia.

        Привязанный конфиг мог быть создан с другим протоколом, а DELETE
        в Amnesia ищет клиента в пределах протокола.
        """
        skip = 0
        while True:
            page = await client.get_clients(skip=skip, limit=CLIENTS_PAGE_SIZE)
            for item in page.items:
                for peer in item.peers:
                    if peer.id == client_id:
                        return peer.protocol
            skip += len(page.items)
            if not page.items or skip >= page.total:
                return None

    @staticmethod
    async def delete(db: AsyncSession, service: Service) -> None:
        if service.server_ip and service.external_id:
            server = await ServerRepository.get_by_ip(db, service.server_ip)
            api_url, api_key = WireGuardRepository._api_settings(server)

            async with AmnesiaAdminClient(
                base_url=api_url, api_key=api_key
            ) as client:
                protocol: ProtocolName = DEFAULT_PROTOCOL
                if not service.link and not service.config_data:
                    # Привязанный конфиг мог быть создан не с DEFAULT_PROTOCOL
                    try:
                        protocol = (
                            await WireGuardRepository._client_protocol(
                                client, service.external_id
                            )
                            or DEFAULT_PROTOCOL
                        )
                    except (httpx.HTTPError, ValueError) as error:
                        logger.warning(
                            "Не удалось определить протокол клиента %s: %s",
                            service.external_id,
                            error,
                        )
                try:
                    await client.delete_client(
                        DeleteClientRequest(
                            clientId=service.external_id,
                            protocol=protocol,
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
