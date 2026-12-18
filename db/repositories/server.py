from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Server, Service


class ServerRepository:
    @staticmethod
    async def get_active_servers(db: AsyncSession) -> list[Server]:
        result = await db.execute(select(Server).where(Server.is_active == True))
        return list(result.scalars().all())

    @staticmethod
    async def get_by_ip(db: AsyncSession, ip: str) -> Server | None:
        result = await db.execute(select(Server).where(Server.ip == ip))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_all_with_load(db: AsyncSession) -> list[tuple[Server, int]]:
        """Все серверы с количеством активных услуг на каждом."""
        result = await db.execute(
            select(Server, func.count(Service.id))
            .outerjoin(
                Service,
                (Service.server_ip == Server.ip) & (Service.is_active == True),
            )
            .group_by(Server.id)
            .order_by(Server.id)
        )
        return [(server, count) for server, count in result.all()]

    @staticmethod
    async def upsert(
        db: AsyncSession,
        ip: str,
        max_services: int = 100,
        is_active: bool = True,
        api_url: str | None = None,
        endpoint_host: str | None = None,
        endpoint_port: int | None = None,
    ) -> Server:
        """Создаёт сервер или обновляет существующий по IP.

        None в необязательных полях означает «не менять», чтобы частичное
        обновление не затирало уже заданные адрес API и хост подключения.
        """
        server = await ServerRepository.get_by_ip(db, ip)
        if server is None:
            server = Server(
                ip=ip, max_services=max_services, is_active=is_active
            )
            db.add(server)
        else:
            server.max_services = max_services
            server.is_active = is_active

        if api_url is not None:
            server.api_url = api_url.strip() or None
        if endpoint_host is not None:
            server.endpoint_host = endpoint_host.strip() or None
        if endpoint_port is not None:
            server.endpoint_port = endpoint_port

        await db.commit()
        await db.refresh(server)
        return server

    @staticmethod
    async def select_best_server(db: AsyncSession) -> str:
        """
        Выбирает IP сервера с наименьшим количеством активных сервисов.
        Возвращает IP-адрес.
        """
        servers = await ServerRepository.get_active_servers(db)
        if not servers:
            raise ValueError("Нет доступных серверов")

        # Подсчёт нагрузки для каждого сервера
        load = {}
        for server in servers:
            result = await db.execute(
                select(func.count(Service.id))
                .where(Service.server_ip == server.ip)
                .where(Service.is_active == True)
            )
            count = result.scalar() or 0
            load[server.ip] = count

        # Выбираем сервер с минимальной нагрузкой
        best_ip = min(load, key=lambda ip: load[ip])
        return best_ip