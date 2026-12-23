from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
from remnawave import RemnawaveSDK
from remnawave.models import CreateUserRequestDto
from sqlalchemy import select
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


def _subscription_link(user: dict) -> str | None:
    """Ссылка подписки пользователя панели.

    Панель отдаёт `subscriptionUrl`; если его нет, собираем ссылку из
    `shortUuid` так же, как при создании подписки (`/users` → shortUuid).
    """
    url = user.get("subscriptionUrl")
    if url:
        return str(url)
    short_uuid = user.get("shortUuid")
    if short_uuid and REMNAWAVE_SUB_URL:
        return f"{REMNAWAVE_SUB_URL}{short_uuid}"
    return None


def _panel_datetime(value) -> datetime | None:
    """Дата из ответа Remnawave → naive UTC (так даты хранятся в моделях)."""
    if not value:
        return None
    if isinstance(value, str):
        try:
            # Python 3.11 принимает суффикс `Z` в fromisoformat напрямую.
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _panel_user_active(user: dict) -> bool:
    """Активен ли пользователь панели: по `status`, иначе по флагу `isActive`."""
    status = str(user.get("status") or "").upper()
    if status:
        return status == "ACTIVE"
    return bool(user.get("isActive", True))


def _panel_id(value: str | int) -> int | None:
    """Числовой id пользователя панели; None, если значение — не число."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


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
        # Срок считаем один раз по роли владельца: бессрочному пользователю
        # он сразу далёкий, и в панель, и в БД должен уйти одинаковый.
        expiration = await ServiceRepository.expiration_for_user(
            db, user_id, expiration_days
        )
        expire_at = expiration.replace(tzinfo=UTC)
        # CreateUserRequestDto строится через model_validate: pydantic объявляет
        # опциональные поля через Field(None, ...), и статический анализ
        # считает их обязательными аргументами конструктора.
        new_user_data = CreateUserRequestDto.model_validate({
            "username": name,
            "expire_at": expire_at,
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
    async def attach_external_user(
        db: AsyncSession,
        user_id: int,
        *,
        name: str,
        # Панель отдаёт id числом — приводим к строке при записи в БД.
        panel_user_id: str | int,
        link: str | None = None,
        expires_at: datetime | None = None,
        is_active: bool = True,
    ) -> Service:
        """Привязывает существующего пользователя Remnawave к аккаунту Nux.

        В панели ничего не создаётся: `external_id` хранит id пользователя
        панели, по нему подписка удаляется. Название (`name`) — техническое имя
        панели, чтобы админ узнавал подписку.
        """
        expiration = expires_at or (datetime.now(UTC) + timedelta(days=30))
        if expiration.tzinfo is not None:
            expiration = expiration.astimezone(UTC).replace(tzinfo=None)
        return await ServiceRepository.create(
            db,
            user_id=user_id,
            service_type="remnawave",
            name=name,
            link=link,
            external_id=str(panel_user_id),
            server_ip=REMNAWAVE_BASE_URL,
            expiration_date=expiration,
            is_active=is_active,
        )

    @staticmethod
    async def list_external_users(db: AsyncSession) -> list[dict]:
        """Пользователи Remnawave, на которых не ссылается ни один сервис в БД.

        Панель отдаёт пользователей страницами (`GET /users?start=&size=`);
        ответ разбираем как сырой JSON: `UserResponseDto` из SDK не подходит,
        в API 3.x у пользователя `id`, а не `uuid` (см. `_panel_client`).
        """
        known = set(
            (
                await db.execute(
                    select(Service.external_id).where(
                        Service.service_type == "remnawave",
                        Service.external_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )

        external: list[dict] = []
        client = _panel_client()
        try:
            start = 0
            size = 100
            while True:
                response = await client.get(
                    "/users", params={"size": size, "start": start}
                )
                response.raise_for_status()
                body = response.json()
                # Панель оборачивает объект в {"response": {...}}.
                payload = (
                    body.get("response", body) if isinstance(body, dict) else body
                )
                page = payload.get("users") if isinstance(payload, dict) else None
                total = payload.get("total", 0) if isinstance(payload, dict) else 0
                if not isinstance(page, list):
                    keys = (
                        sorted(payload)
                        if isinstance(payload, dict)
                        else type(payload).__name__
                    )
                    raise TypeError(
                        "Неожиданный ответ Remnawave при списке пользователей "
                        f"(поля: {keys})"
                    )

                for user in page:
                    if not isinstance(user, dict):
                        continue
                    panel_user_id = user.get("id")
                    if panel_user_id is None or str(panel_user_id) in known:
                        continue
                    external.append(
                        {
                            "external_id": str(panel_user_id),
                            "name": user.get("username") or f"id {panel_user_id}",
                            "link": _subscription_link(user),
                            "expiration_date": _panel_datetime(
                                user.get("expireAt")
                            ),
                            "is_active": _panel_user_active(user),
                            "status": user.get("status"),
                        }
                    )

                start += len(page)
                if not page or start >= int(total or 0):
                    break
        finally:
            await client.aclose()

        return external

    @staticmethod
    async def update_panel_expiration(
        external_id: str | int, expires_at: datetime
    ) -> None:
        """Ставит пользователю панели новый срок (`expireAt`).

        Панель принимает идентификатор по-разному: в API 3.x это числовой `id`,
        в прежних версиях — `uuid`. Пробуем `id`, при отказе — `uuid`, чтобы
        метод работал с обеими версиями. Ошибку пробрасываем: вызывающий сам
        решает, считать ли её критичной.
        """
        expire = expires_at
        if expire.tzinfo is None:
            expire = expire.replace(tzinfo=UTC)
        expire_at = expire.astimezone(UTC).isoformat().replace("+00:00", "Z")

        candidates: list[dict] = []
        numeric_id = _panel_id(external_id)
        if numeric_id is not None:
            candidates.append({"id": numeric_id, "expireAt": expire_at})
        candidates.append({"uuid": str(external_id), "expireAt": expire_at})

        client = _panel_client()
        last_error: Exception | None = None
        try:
            for payload in candidates:
                response = await client.patch("/users", json=payload)
                if response.is_success:
                    logger.info(
                        "Remnawave: обновлён срок пользователя %s", external_id
                    )
                    return
                # 400/404/422 — идентификатор не того типа: пробуем следующий
                if response.status_code not in (400, 404, 422):
                    response.raise_for_status()
                last_error = RuntimeError(
                    f"HTTP {response.status_code}: {response.text[:200]}"
                )
        finally:
            await client.aclose()

        if last_error is not None:
            raise last_error
        raise RuntimeError(
            f"Не удалось обновить срок пользователя Remnawave {external_id}"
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

    @staticmethod
    async def delete_external_user(external_id: str | int) -> None:
        """Удаляет пользователя Remnawave, у которого нет записи в БД.

        Работает по числовому id панели, как и `delete`. 404 считаем успехом:
        пользователь уже удалён, показывать админу ошибку незачем.
        """
        client = _panel_client()
        try:
            response = await client.delete(f"/users/{external_id}")
            if response.status_code == 404:
                logger.warning(
                    "Пользователь Remnawave %s не найден, пропускаем", external_id
                )
                return
            response.raise_for_status()
        finally:
            await client.aclose()
        logger.info("Удалён пользователь Remnawave %s", external_id)
