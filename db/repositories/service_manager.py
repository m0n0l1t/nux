
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Service
from db.repositories.nux_service import ServiceRepository
from db.repositories.proxy import ProxyRepository
from db.repositories.remnawave import RemnawaveRepository
from db.repositories.wg import WireGuardRepository


class ServiceManager:
    @staticmethod
    async def delete_service(db: AsyncSession, service: Service) -> None:
        """
        Удаляет сервис: сначала ресурс во внешней системе, затем запись в БД.
        Тип сервиса определяет, какой репозиторий выполняет удаление.
        """
        if service.service_type == 'wireguard':
            await WireGuardRepository.delete(db, service)
        elif service.service_type == 'proxy':
            await ProxyRepository.delete(db, service)
        elif service.service_type == 'remnawave':
            await RemnawaveRepository.delete(db, service)
        else:
            # Если тип неизвестен – просто удаляем запись из БД
            await ServiceRepository.delete(db, service)

    @staticmethod
    async def delete_service_by_params(
        db: AsyncSession,
        user_id: int,
        name: str,
        service_type: str
    ) -> bool:
        """
        Находит сервис по user_id, name, service_type и удаляет его (внешний ресурс + запись).
        Возвращает True, если сервис найден и удалён, иначе False.
        """
        service = await ServiceRepository.get_by_user_name_type(db, user_id, name, service_type)
        if not service:
            return False

        await ServiceManager.delete_service(db, service)
        return True
