import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_admin_user
from core.config import ADMIN_UUID, REMNAWAVE_BASE_URL
from core.logger import logger
from core.roles import is_lifetime_expiration
from core.schemas import (
    AdminCreateUserRequest,
    AdminExternalDeleteRequest,
    AdminExternalLinkRequest,
    AdminExternalServiceItem,
    AdminExternalServicesResponse,
    AdminInviteCreateRequest,
    AdminKeyResponse,
    AdminServiceItem,
    AdminServicesResponse,
    AdminStatsResponse,
    AdminTopUpRequest,
    AdminUserItem,
    AdminUserOption,
    AdminUserOptionsResponse,
    AdminUserRoleRequest,
    AdminUserRoleResponse,
    AdminUsersResponse,
    BalanceResponse,
    InviteResponse,
    NotificationCreateRequest,
    NotificationListResponse,
    NotificationResponse,
    NotificationSendResponse,
    RegisterResponse,
    ServerResponse,
    ServerUpsertRequest,
)
from core.utils import days_left
from db.database import get_db
from db.models import User
from db.repositories import (
    AdminStatsRepository,
    InviteRepository,
    NotificationRepository,
    RemnawaveRepository,
    ServerRepository,
    ServiceManager,
    ServiceRepository,
    UserRepository,
    WireGuardRepository,
)
from db.repositories.wg import DEFAULT_PROTOCOL
from services.bot.broadcast import broadcast_notification
from services.bot.runtime import get_bot

router = APIRouter(prefix="/admin", tags=["Admin"])

# Папка с непубличными страницами (не смонтирована в /static)
_WEBAPP_DIR = Path(__file__).resolve().parent.parent / "webapp"

if "ADMIN_UUID" not in os.environ and "ADMIN_UUID_DEV" not in os.environ:
    print("⚠️  WARNING: ADMIN_UUID не установлен. Используется insecure default!")


def _render_admin_page() -> str:
    """Админка одним HTML: стили и скрипт вшиты в страницу.

    Отдельные `/static/admin.css` и `/static/admin.js` читались бы без ключа,
    а сама страница — подсказка, что за сайтом стоит сервис.
    """
    html = (_WEBAPP_DIR / "admin.html").read_text(encoding="utf-8")
    css = (_WEBAPP_DIR / "admin.css").read_text(encoding="utf-8")
    js = (_WEBAPP_DIR / "admin.js").read_text(encoding="utf-8")
    return html.replace("/*__ADMIN_CSS__*/", css).replace("/*__ADMIN_JS__*/", js)


def _check_admin(x_admin_uuid: str) -> None:
    """Проверяет админский ключ из заголовка `X-Admin-UUID`."""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Неверный админский ключ")


def _server_response(server, active_services: int = 0) -> ServerResponse:
    """Собирает ответ по серверу — для списка, upsert'а и статистики."""
    return ServerResponse(
        id=server.id,
        ip=server.ip,
        max_services=server.max_services,
        is_active=server.is_active,
        active_services=active_services,
        api_url=server.api_url,
        endpoint_host=server.endpoint_host,
        endpoint_port=server.endpoint_port,
    )


def _to_naive_utc(value: datetime | None) -> datetime | None:
    """Приводит дату из запроса к naive UTC — так даты хранятся в моделях."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


async def _find_admin_user(db: AsyncSession, query: str) -> User | None:
    """Пользователь по логину, Telegram ID или внутреннему id.

    Так же ищет админский раздел бота: число сначала считаем Telegram ID,
    а если такого нет — внутренним id аккаунта.
    """
    query = query.strip().lstrip("@")
    if not query:
        return None
    if query.isdigit():
        number = int(query)
        user = await UserRepository.get_by_telegram_id(db, number)
        if user is not None:
            return user
        return await UserRepository.get_by_id(db, number)
    return await UserRepository.get_by_username(db, query)


def _service_item_response(service, user) -> AdminServiceItem:
    """Ответ по услуге в том же формате, что и в списке услуг админки."""
    return AdminServiceItem(
        id=service.id,
        user_id=service.user_id,
        username=user.username,
        telegram_id=user.telegram_id,
        service_type=service.service_type,
        name=service.name,
        expiration_date=service.expiration_date,
        days_left=(
            days_left(service.expiration_date) if service.expiration_date else 0
        ),
        lifetime=is_lifetime_expiration(service.expiration_date),
        is_active=service.is_active,
        server_ip=service.server_ip,
    )


@router.get("", include_in_schema=False)
@router.get("/", include_in_schema=False)
async def admin_page(
    key: str | None = Query(None, description="Админский ключ (ADMIN_UUID)"),
    x_admin_uuid: Annotated[str | None, Header(alias="X-Admin-UUID")] = None,
):
    """Админская панель — открывается только с админским ключом.

    Ключ передаётся в query (`/admin?key=...`): обычный переход в браузере не
    умеет слать заголовки. Без верного ключа отвечаем 404, чтобы страницу
    нельзя было обнаружить простым перебором адресов.
    """
    admin_key = x_admin_uuid or key
    if admin_key != ADMIN_UUID:
        raise HTTPException(404, "Not Found")

    html = _render_admin_page()
    if key:
        # Страница сама берёт ключ из sessionStorage — кладём его туда заранее,
        # чтобы не просить ввести повторно.
        # `<` экранируем: ключ не должен закрыть тег </script>.
        key_js = json.dumps(key).replace("<", "\\u003c")
        bootstrap = (
            "<script>sessionStorage.setItem('nuxAdminKey', "
            f"{key_js});</script>"
        )
        html = html.replace("<body>", f"<body>\n{bootstrap}", 1)
    return HTMLResponse(html)


@router.get("/key", response_model=AdminKeyResponse, include_in_schema=False)
async def admin_key(
    _admin: Annotated[User, Depends(get_admin_user)],
):
    """Ключ админки для админа, вошедшего на сайт.

    Доступ решает не ключ, а привязка Telegram (`ADMIN_TG`): ключ нужен только
    потому, что админка открывается отдельной вкладкой и не может прислать JWT.
    Вызывать его можно только из кабинета — гость получает 404 от маскировки.
    """
    return AdminKeyResponse(key=ADMIN_UUID)


@router.get("/stats", response_model=AdminStatsResponse)
async def admin_stats(
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Сводная статистика: пользователи, услуги, оплаты и нагрузка серверов."""
    _check_admin(x_admin_uuid)

    overview = await AdminStatsRepository.get_overview(db)
    servers = await ServerRepository.get_all_with_load(db)
    return AdminStatsResponse(
        **overview,
        servers=[_server_response(server, count) for server, count in servers],
    )


@router.get("/users", response_model=AdminUsersResponse)
async def admin_list_users(
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
    search: str | None = Query(
        None, max_length=100, description="Поиск по логину, инвайту или Telegram ID"
    ),
    limit: int = Query(50, ge=1, le=200, description="Сколько пользователей вернуть"),
    offset: int = Query(0, ge=0, description="Смещение для пагинации"),
):
    """Пользователи с количеством услуг — статистика для админки сайта."""
    _check_admin(x_admin_uuid)

    total, rows = await AdminStatsRepository.list_users(
        db, search=search, limit=limit, offset=offset
    )
    return AdminUsersResponse(
        total=total,
        limit=limit,
        offset=offset,
        users=[
            AdminUserItem(
                id=user.id,
                username=user.username,
                telegram_id=user.telegram_id,
                is_active=user.is_active,
                is_admin=getattr(user, "is_admin", False),
                role=getattr(user, "role", "user"),
                balance_stars=user.balance_stars,
                invite_code_used=user.invite_code_used,
                created_at=user.created_at,
                services_total=services_total,
                services_active=services_active,
            )
            for user, services_total, services_active in rows
        ],
    )


@router.post("/users/{user_id}/role", response_model=AdminUserRoleResponse)
async def admin_set_user_role(
    user_id: int,
    request: AdminUserRoleRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Выдаёт или снимает роль «бессрочный».

    Роль хранится в `users.role`, а сроки услуг пользователя подгоняются под
    неё: бессрочным — далёкая дата окончания, обычным — стандартный период
    подписки от текущего момента.
    """
    _check_admin(x_admin_uuid)

    user = await UserRepository.get_by_id(db, user_id)
    if not user:
        raise HTTPException(404, "Пользователь не найден")

    user, services_updated, warnings = await UserRepository.set_role(
        db, user, request.role
    )
    logger.info(
        "Администратор сменил роль пользователя %s на %s (услуг: %s)",
        user_id,
        request.role,
        services_updated,
    )
    return AdminUserRoleResponse(
        id=user.id,
        role=request.role,
        services_updated=services_updated,
        warnings=warnings,
    )


@router.get("/users/options", response_model=AdminUserOptionsResponse)
async def admin_user_options(
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Все пользователи для выпадающего списка привязки внешнего конфига.

    Отдаём только id, логин и Telegram, без пагинации и счётчиков услуг:
    админку это не нагружает, а админу не нужно вспоминать логин вручную.
    """
    _check_admin(x_admin_uuid)

    rows = await UserRepository.list_for_options(db)
    return AdminUserOptionsResponse(
        total=len(rows),
        users=[
            AdminUserOption(id=user_id, username=username, telegram_id=telegram_id)
            for user_id, username, telegram_id in rows
        ],
    )


@router.get("/services", response_model=AdminServicesResponse)
async def admin_list_services(
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
    search: str | None = Query(
        None, max_length=100, description="Поиск по названию, логину или Telegram ID"
    ),
    service_type: str | None = Query(
        None, max_length=50, description="Тип услуги: wireguard или remnawave"
    ),
    limit: int = Query(50, ge=1, le=200, description="Сколько услуг вернуть"),
    offset: int = Query(0, ge=0, description="Смещение для пагинации"),
):
    """Все услуги с владельцами — из этого списка админ может их удалить."""
    _check_admin(x_admin_uuid)

    total, services = await ServiceRepository.list_for_admin(
        db, search=search, service_type=service_type, limit=limit, offset=offset
    )
    return AdminServicesResponse(
        total=total,
        limit=limit,
        offset=offset,
        services=[
            AdminServiceItem(
                id=service.id,
                user_id=service.user_id,
                username=service.user.username if service.user else None,
                telegram_id=service.user.telegram_id if service.user else None,
                service_type=service.service_type,
                name=service.name,
                expiration_date=service.expiration_date,
                days_left=(
                    days_left(service.expiration_date) if service.expiration_date else 0
                ),
                lifetime=is_lifetime_expiration(service.expiration_date),
                is_active=service.is_active,
                server_ip=service.server_ip,
            )
            for service in services
        ],
    )


@router.delete("/services/{service_id}")
async def admin_delete_service(
    service_id: int,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Удаляет услугу: сначала внешний ресурс (Amnesia/Remnawave), потом запись в БД."""
    _check_admin(x_admin_uuid)

    service = await ServiceRepository.get_by_id_with_user(db, service_id)
    if not service:
        raise HTTPException(404, "Услуга не найдена")

    try:
        await ServiceManager.delete_service(db, service)
    except Exception:  # noqa: BLE001 — любая ошибка внешнего API не должна скрывать 404/502
        # Внешний сервис не принял удаление — запись в БД осталась целой
        logger.exception("Не удалось удалить услугу %s", service_id)
        raise HTTPException(
            502,
            "Не удалось удалить услугу из внешнего сервиса. Подробности в логах.",
        ) from None

    logger.info(
        "Администратор удалил услугу %s (%s)", service_id, service.service_type
    )
    return {"ok": True}


@router.get("/external", response_model=AdminExternalServicesResponse)
async def admin_list_external(
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
    service_type: str | None = Query(
        None, max_length=50, description="wireguard или remnawave; пусто — оба"
    ),
):
    """Конфиги и подписки, которые есть в Amnesia/Remnawave, но не в базе Nux.

    По этому списку админ привязывает уже существующие конфиги к пользователям
    сайта, не создавая дубли в панелях. Сбой внешнего сервиса не ломает ответ:
    ресурсы другого сервиса всё равно показываются, а имя недоступного попадает
    в `warnings`.
    """
    _check_admin(x_admin_uuid)

    wanted = {service_type} if service_type else {"wireguard", "remnawave"}
    services: list[AdminExternalServiceItem] = []
    warnings: list[str] = []

    if "wireguard" in wanted:
        try:
            orphans, unreachable = await WireGuardRepository.list_external_clients(db)
        except Exception:  # noqa: BLE001 — недоступность Amnesia не должна ломать список
            logger.exception("Не удалось получить бесхозные конфиги Amnesia")
            warnings.append("Amnesia")
        else:
            for item in orphans:
                expires_at = item.get("expires_at")
                services.append(
                    AdminExternalServiceItem(
                        service_type="wireguard",
                        external_id=item["client_id"],
                        name=item["name"],
                        server=item.get("server_ip"),
                        link=None,
                        expiration_date=(
                            datetime.fromtimestamp(expires_at, UTC).replace(tzinfo=None)
                            if expires_at
                            else None
                        ),
                        is_active=item.get("status") == "active",
                        details=(
                            f"Протокол: {item.get('protocol') or '—'}; "
                            f"адреса: {item.get('allowed_ips') or '—'}"
                        ),
                        protocol=item.get("protocol"),
                    )
                )
            warnings.extend(f"сервер {ip}" for ip in unreachable)

    if "remnawave" in wanted:
        try:
            external_users = await RemnawaveRepository.list_external_users(db)
        except Exception:  # noqa: BLE001 — панель Remnawave может быть недоступна
            logger.exception("Не удалось получить бесхозные подписки Remnawave")
            warnings.append("Remnawave")
        else:
            for user in external_users:
                services.append(
                    AdminExternalServiceItem(
                        service_type="remnawave",
                        external_id=user["external_id"],
                        name=user["name"],
                        server=REMNAWAVE_BASE_URL,
                        link=user.get("link"),
                        expiration_date=user.get("expiration_date"),
                        is_active=user.get("is_active", True),
                        details=f"Статус в панели: {user.get('status') or '—'}",
                    )
                )

    services.sort(key=lambda item: (item.service_type, item.name.lower()))
    return AdminExternalServicesResponse(
        total=len(services), services=services, warnings=warnings
    )


@router.post("/external/link", response_model=AdminServiceItem)
async def admin_link_external(
    request: AdminExternalLinkRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Привязывает существующий внешний конфиг/подписку к пользователю сайта.

    Во внешней панели ничего не создаётся: `external_id` связывает уже
    существующий ресурс с аккаунтом. Повторная привязка того же ресурса
    запрещена (409), иначе в базе появились бы дубли.
    """
    _check_admin(x_admin_uuid)

    if request.service_type not in ("wireguard", "remnawave"):
        raise HTTPException(400, "Неизвестный тип услуги")

    if request.user_id is not None:
        user = await UserRepository.get_by_id(db, request.user_id)
    elif request.user:
        user = await _find_admin_user(db, request.user)
    else:
        raise HTTPException(400, "Не указан пользователь")
    if user is None:
        raise HTTPException(404, "Пользователь не найден")

    existing = await ServiceRepository.get_by_external_id(
        db, request.service_type, request.external_id
    )
    if existing is not None:
        raise HTTPException(409, "Этот конфиг уже привязан к пользователю")

    expiration = _to_naive_utc(request.expiration_date)
    # Колонка services.name — 100 символов: длинное имя клиента Amnesia обрезаем,
    # а не отвечаем 422 — привязать конфиг важнее точного совпадения названия.
    name = (request.name.strip() or request.external_id)[:100]

    if request.service_type == "wireguard":
        if not request.server_ip:
            raise HTTPException(400, "Не указан сервер конфига")
        service = await WireGuardRepository.attach_external_client(
            db,
            user.id,
            name=name,
            client_id=request.external_id,
            server_ip=request.server_ip,
            expires_at=(
                int(expiration.replace(tzinfo=UTC).timestamp())
                if expiration
                else None
            ),
            is_active=request.is_active,
        )
    else:
        service = await RemnawaveRepository.attach_external_user(
            db,
            user.id,
            name=name,
            panel_user_id=request.external_id,
            link=request.link,
            expires_at=expiration,
            is_active=request.is_active,
        )

    logger.info(
        "Администратор привязал %s %s к пользователю %s",
        request.service_type,
        request.external_id,
        user.id,
    )
    return _service_item_response(service, user)


@router.post("/external/delete")
async def admin_delete_external(
    request: AdminExternalDeleteRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Удаляет бесхозный конфиг/подписку из внешнего сервиса.

    Записи в базе у такого ресурса нет, поэтому удаляется только внешний ресурс.
    Если ресурс успели привязать к пользователю, отвечаем 409: живую услугу
    удаляют из общего списка услуг.
    """
    _check_admin(x_admin_uuid)

    if request.service_type not in ("wireguard", "remnawave"):
        raise HTTPException(400, "Неизвестный тип услуги")

    server_ip = request.server_ip or ""
    if request.service_type == "wireguard" and not server_ip:
        raise HTTPException(400, "Не указан сервер конфига")

    existing = await ServiceRepository.get_by_external_id(
        db, request.service_type, request.external_id
    )
    if existing is not None:
        raise HTTPException(
            409, "Этот конфиг уже привязан к пользователю — удалите его как услугу"
        )

    try:
        if request.service_type == "wireguard":
            await WireGuardRepository.delete_external_client(
                db,
                server_ip,
                request.external_id,
                request.protocol or DEFAULT_PROTOCOL,
            )
        else:
            await RemnawaveRepository.delete_external_user(request.external_id)
    except Exception:  # noqa: BLE001 — сбой внешнего API не должен скрывать 400
        logger.exception(
            "Не удалось удалить бесхозный %s %s",
            request.service_type,
            request.external_id,
        )
        raise HTTPException(
            502,
            "Не удалось удалить конфиг из внешнего сервиса. Подробности в логах.",
        ) from None

    logger.info(
        "Администратор удалил бесхозный %s %s",
        request.service_type,
        request.external_id,
    )
    return {"ok": True}


@router.get("/notifications", response_model=NotificationListResponse)
async def admin_list_notifications(
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(50, ge=1, le=200, description="Сколько объявлений вернуть"),
):
    """История объявлений: что уже уходило в Telegram и кабинет."""
    _check_admin(x_admin_uuid)

    notifications = await NotificationRepository.list_recent(db, limit=limit)
    return NotificationListResponse(
        notifications=[
            NotificationResponse.model_validate(item) for item in notifications
        ]
    )


@router.post("/notifications", response_model=NotificationSendResponse)
async def admin_send_notification(
    request: NotificationCreateRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Сохраняет объявление и сразу рассылает его в Telegram.

    Объявление видят в кабинете все пользователи (до кнопки «Понятно»),
    а в бота оно уходит тем, кто привязал Telegram. Если бот не запущен
    (нет токена или локальный режим), объявление всё равно сохраняется —
    без рассылки.
    """
    _check_admin(x_admin_uuid)

    message = request.message.strip()
    if not message:
        raise HTTPException(400, "Введите текст уведомления")
    title = (request.title or "").strip() or None

    notification = await NotificationRepository.create(db, message, title=title)

    recipients = await NotificationRepository.list_telegram_recipients(db)
    bot = get_bot()
    sent = 0
    failed = 0
    if bot is not None and recipients:
        try:
            sent, failed = await broadcast_notification(
                bot, recipients, title=title, message=message
            )
        except Exception:  # noqa: BLE001 — объявление уже сохранено, рассылка вторична
            logger.exception("Не удалось разослать объявление #%s", notification.id)

    notification = await NotificationRepository.save_delivery_stats(
        db, notification, total=len(recipients), sent=sent, failed=failed
    )
    logger.info(
        "Объявление #%s: в Telegram отправлено %s из %s, не дошло %s",
        notification.id,
        sent,
        len(recipients),
        failed,
    )
    return NotificationSendResponse(
        notification=NotificationResponse.model_validate(notification),
        telegram_configured=bot is not None,
    )


@router.post("/invites", response_model=InviteResponse)
async def admin_create_invite(
    request: AdminInviteCreateRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")
    # берём первого пользователя как админа
    result = await db.execute(select(User).limit(1))
    admin = result.scalar_one_or_none()
    if not admin:
        raise HTTPException(400, "No user exists")
    invite = await InviteRepository.create(db, admin.id, request.expires_at)
    return invite

@router.post("/topup", response_model=BalanceResponse)
async def admin_topup_balance(
    request: AdminTopUpRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Админское начисление звёзд пользователю (для тестов)"""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")

    # Ищем пользователя по username или user_id
    user = None
    if request.username:
        user = await UserRepository.get_by_username(db, request.username)
    elif request.user_id:
        user = await UserRepository.get_by_id(db, request.user_id)

    if not user:
        raise HTTPException(404, "User not found")

    new_balance = await UserRepository.update_balance(db, user.id, request.amount_stars)

    return BalanceResponse(balance_stars=new_balance, username=user.username or "")


@router.post("/create-first-user", response_model=RegisterResponse)
async def create_first_user(
    request: AdminCreateUserRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Создать первого пользователя без инвайта (только для настройки)"""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")

    # Проверяем что пользователей ещё нет
    result = await db.execute(select(User))
    users = result.scalars().all()

    if len(users) > 0:
        raise HTTPException(400, "Пользователи уже существуют. Используйте /auth/register")

    # Создаём пользователя
    user = await UserRepository.create(db, request.username, request.password, invite_code="admin")

    # Начисляем тестовые звёзды
    await UserRepository.update_balance(db, user.id, 100)

    return {"message": "First user created", "user_id": user.id}


@router.get("/servers", response_model=list[ServerResponse])
async def admin_list_servers(
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Список серверов с нагрузкой — показывает, есть ли кому выдавать услуги."""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")

    rows = await ServerRepository.get_all_with_load(db)
    return [_server_response(server, count) for server, count in rows]


@router.post("/servers", response_model=ServerResponse)
async def admin_upsert_server(
    request: ServerUpsertRequest,
    x_admin_uuid: Annotated[str, Header(alias="X-Admin-UUID")],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Добавить или обновить сервер — работает без доступа к БД и .env."""
    if x_admin_uuid != ADMIN_UUID:
        raise HTTPException(403, "Invalid admin UUID")

    ip = request.ip.strip()
    if not ip:
        raise HTTPException(400, "IP сервера не может быть пустым")

    server = await ServerRepository.upsert(
        db,
        ip,
        max_services=request.max_services,
        is_active=request.is_active,
        api_url=request.api_url,
        endpoint_host=request.endpoint_host,
        endpoint_port=request.endpoint_port,
    )
    return _server_response(server)
