"""Синхронизация таблицы `servers` со списком `SERVERS_IP_LIST` из `.env`.

`ServerRepository.select_best_server` выбирает сервер для новых услуг, поэтому
пустая таблица `servers` ломает создание конфига «Компьютер» («Нет доступных
серверов»).
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SERVERS_IP_LIST
from core.logger import logger
from db.models import Server

DEFAULT_MAX_SERVICES = 100


def parse_servers_ip_list(raw: str | None) -> list[str]:
    """Разбирает строку вида "1.2.3.4, 5.6.7.8" в список IP без пустых значений."""
    if not raw:
        return []
    return [ip.strip() for ip in raw.split(",") if ip.strip()]


async def init_servers(db: AsyncSession) -> list[str]:
    """
    Добавляет в `servers` отсутствующие IP из `SERVERS_IP_LIST`.

    Существующие записи не трогаем и ничего не удаляем: сервер мог быть
    выключен вручную или использоваться уже созданными услугами.
    Возвращает список добавленных IP.
    """
    ips = parse_servers_ip_list(SERVERS_IP_LIST)
    if not ips:
        logger.warning(
            "SERVERS_IP_LIST не задан — серверы из .env не добавлены; "
            "если таблица servers пуста, создание конфига «Компьютер» упадёт "
            "с ошибкой «Нет доступных серверов»"
        )
        return []

    result = await db.execute(select(Server).where(Server.ip.in_(ips)))
    existing = {server.ip for server in result.scalars().all()}

    added = [ip for ip in ips if ip not in existing]
    for ip in added:
        db.add(Server(ip=ip, max_services=DEFAULT_MAX_SERVICES, is_active=True))

    if added:
        await db.commit()
        logger.info("Добавлены серверы из SERVERS_IP_LIST: %s", ", ".join(added))
    else:
        logger.info("Таблица servers актуальна (%d записей)", len(existing))

    return added
