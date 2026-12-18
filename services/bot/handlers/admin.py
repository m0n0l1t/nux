"""Админские команды бота: панель, список всех конфигов и их удаление.

Конфиги удаляются через `ServiceManager`: сначала ресурс во внешней системе
(Amnesia / Telemt / Remnawave), затем запись в БД.
"""

import logging
from collections import Counter
from datetime import UTC, datetime
from html import escape

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import is_admin_telegram_id
from core.utils import days_left
from db.repositories import (
    ProxyRepository,
    ServiceManager,
    ServiceRepository,
    UserRepository,
    WireGuardRepository,
)
from services.bot.states import AdminState
from services.bot.utils.db_helpers import get_db_session
from services.bot.utils.navigation import (
    PAGE_SIZE,
    page_from_callback,
    paginate,
    pagination_row,
    remember_screen,
    show_saved_screen,
    show_screen,
)

router = Router()
logger = logging.getLogger(__name__)

# Префикс пагинации админского списка конфигов
ADMIN_CONFIGS_PREFIX = "admin_configs_page"

# Префикс пагинации списка бесхозных конфигов
ADMIN_ORPHANS_PREFIX = "admin_orphans_page"

# Ключи FSM-данных списка бесхозных конфигов
ORPHANS_KEY = "admin_orphans"
ORPHAN_WARNINGS_KEY = "admin_orphan_warnings"
ORPHAN_INDEX_KEY = "admin_orphan_index"

# Подписи типов сервисов в админском разделе
SERVICE_TYPE_LABELS = {
    "wireguard": "🔐 NuxGuard",
    "proxy": "📡 NuxTunnel",
    "remnawave": "🌐 Remnawave",
}

# Ограничение Telegram на длину текста кнопки
MAX_BUTTON_TEXT = 64


# ---- Клавиатуры ----

def get_admin_menu_kb() -> InlineKeyboardMarkup:
    """Меню админского раздела."""
    kb = InlineKeyboardBuilder()
    kb.button(text="🗂 Конфиги", callback_data="admin_configs")
    kb.button(text="🧹 Лишние", callback_data="admin_orphans")
    kb.button(text="💰 Баланс бота", callback_data="balance_bot")
    kb.adjust(2)
    kb.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
    return kb.as_markup()


# ---- Вспомогательные функции ----

async def _ensure_admin(callback: CallbackQuery) -> bool:
    """Пускает в админский раздел только ID из ADMIN_TG."""
    if callback.from_user and is_admin_telegram_id(callback.from_user.id):
        return True
    await callback.answer("Недостаточно прав", show_alert=True)
    return False


def _type_label(service_type: str) -> str:
    return SERVICE_TYPE_LABELS.get(service_type, service_type)


def _status_icon(service) -> str:
    """Иконка состояния: работает / срок истёк / выключен."""
    if not service.is_active:
        return "⛔️"
    if service.expiration_date and days_left(service.expiration_date) < 0:
        return "⌛️"
    return "✅"


def _status_text(service) -> str:
    if not service.is_active:
        return "⛔️ Выключен"
    if service.expiration_date and days_left(service.expiration_date) < 0:
        return "⌛️ Срок истёк"
    return "✅ Работает"


def _owner_text(service) -> str:
    """Владелец конфига: @username (tg id), если он известен."""
    user = getattr(service, "user", None)
    if user is None:
        return f"id {service.user_id}"
    name = f"@{user.username}" if getattr(user, "username", None) else f"id {user.id}"
    telegram_id = getattr(user, "telegram_id", None)
    if telegram_id:
        name += f" (tg {telegram_id})"
    return name


def _expires_text(service) -> str:
    if not service.expiration_date:
        return "—"
    return (
        f"{service.expiration_date.strftime('%d.%m.%Y')} "
        f"({days_left(service.expiration_date)} дн.)"
    )


def _config_button(service) -> InlineKeyboardButton:
    """Кнопка конфига в общем списке: статус, имя и владелец."""
    owner = getattr(getattr(service, "user", None), "username", None)
    label = f"{_status_icon(service)} {service.name or 'без имени'}"
    if owner:
        label += f" · @{owner}"
    if len(label) > MAX_BUTTON_TEXT - 1:
        label = label[: MAX_BUTTON_TEXT - 2] + "…"
    return InlineKeyboardButton(
        text=label, callback_data=f"admin_config_detail_{service.id}"
    )


# ---- Экраны ----

async def _render_admin_configs(callback: CallbackQuery, page: int) -> bool:
    """Экран со всеми конфигами всех пользователей и пагинацией.

    Возвращает False, если пользователь не администратор (ответ уже отправлен).
    """
    if not await _ensure_admin(callback):
        return False

    async with get_db_session() as db:
        services = await ServiceRepository.get_all_with_users(db)

    kb = InlineKeyboardBuilder()
    if not services:
        kb.row(InlineKeyboardButton(text="🔙 В админку", callback_data="admin_panel"))
        await show_screen(
            callback,
            "🗂 <b>Все конфиги</b>\n\nВ базе пока нет ни одного конфига.",
            kb.as_markup(),
        )
        return True

    page_services, page, total_pages = paginate(services, page)
    for service in page_services:
        kb.row(_config_button(service))

    pager = pagination_row(ADMIN_CONFIGS_PREFIX, page, total_pages)
    if pager:
        kb.row(*pager)
    kb.row(InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_configs"))
    kb.row(InlineKeyboardButton(text="🔙 В админку", callback_data="admin_panel"))

    counts = Counter(service.service_type for service in services)
    stats = " · ".join(
        f"{_type_label(kind)}: {count}" for kind, count in counts.items()
    )
    expired = sum(
        1
        for service in services
        if service.expiration_date and days_left(service.expiration_date) < 0
    )
    text = f"🗂 <b>Все конфиги</b>\n\nВсего: <b>{len(services)}</b>\n{stats}"
    if expired:
        text += f"\nИстёк срок: <b>{expired}</b>"
    if total_pages > 1:
        text += f"\nСтраница {page + 1}/{total_pages}"
    text += "\n\nВыберите конфиг:"
    await show_screen(callback, text, kb.as_markup())
    return True


async def _render_admin_config(callback: CallbackQuery, service_id: int) -> bool:
    """Карточка конфига с кнопкой удаления."""
    if not await _ensure_admin(callback):
        return False

    async with get_db_session() as db:
        service = await ServiceRepository.get_by_id_with_user(db, service_id)

    if not service:
        await callback.answer("Конфиг не найден", show_alert=True)
        return False

    created = (
        service.created_at.strftime("%d.%m.%Y %H:%M") if service.created_at else "—"
    )
    text = (
        f"🗂 <b>{escape(service.name or 'Без имени')}</b>\n\n"
        f"Тип: {_type_label(service.service_type)}\n"
        f"Владелец: {escape(_owner_text(service))}\n"
        f"Статус: {_status_text(service)}\n"
        f"Действует до: {_expires_text(service)}\n"
        f"Сервер: {escape(service.server_ip) if service.server_ip else '—'}\n"
        f"Внешний ID: {escape(service.external_id) if service.external_id else '—'}\n"
        f"Создан: {created}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(
        text="🗑 Удалить конфиг",
        callback_data=f"admin_config_delete_{service.id}",
    )
    kb.button(text="🔙 К списку", callback_data="admin_configs")
    kb.adjust(1)
    await show_screen(callback, text, kb.as_markup())
    return True


async def _render_delete_confirm(callback: CallbackQuery, service_id: int) -> bool:
    """Подтверждение удаления: конфиг пропадёт и из БД, и из сервиса."""
    if not await _ensure_admin(callback):
        return False

    async with get_db_session() as db:
        service = await ServiceRepository.get_by_id_with_user(db, service_id)

    if not service:
        await callback.answer("Конфиг не найден", show_alert=True)
        return False

    text = (
        "⚠️ <b>Удаление конфига</b>\n\n"
        f"Конфиг «{escape(service.name or 'Без имени')}» "
        f"({_type_label(service.service_type)}) владельца "
        f"{escape(_owner_text(service))} будет удалён из базы и из сервиса.\n\n"
        "Действие необратимо."
    )
    kb = InlineKeyboardBuilder()
    kb.button(
        text="✅ Да, удалить",
        callback_data=f"admin_config_confirm_{service.id}",
    )
    kb.button(text="↩️ Отмена", callback_data=f"admin_config_detail_{service.id}")
    kb.adjust(1)
    await show_screen(callback, text, kb.as_markup())
    return True


# ---- Бесхозные конфиги ----

async def _collect_orphans(db) -> tuple[list[dict], list[str]]:
    """Конфиги, которые есть в сервисах, но не привязаны к базе Nux.

    Возвращает `(список бесхозных конфигов, подсказки о недоступных сервисах)`.
    Ошибка одного сервиса не мешает показать результат по остальным.
    """
    orphans: list[dict] = []
    warnings: list[str] = []

    try:
        wg_orphans, unreachable = await WireGuardRepository.list_external_clients(db)
    except Exception:
        logger.exception("Не удалось проверить клиентов Amnesia")
        warnings.append("Amnesia")
    else:
        orphans.extend(wg_orphans)
        warnings.extend(f"сервер {ip}" for ip in unreachable)

    try:
        orphans.extend(await ProxyRepository.list_external_users(db))
    except Exception:
        logger.exception("Не удалось проверить пользователей Telemt")
        warnings.append("Telemt")

    return orphans, warnings


async def _orphan_at(state: FSMContext, index: int) -> dict | None:
    """Бесхозный конфиг из FSM-данных по его индексу в списке."""
    data = await state.get_data()
    orphans = data.get(ORPHANS_KEY) or []
    if 0 <= index < len(orphans):
        return orphans[index]
    return None


def _orphan_title(item: dict) -> str:
    if item["kind"] == "wireguard":
        return item["name"]
    return item["username"]


def _orphan_expiry_text(item: dict) -> str:
    """Дата окончания бесхозного конфига (у Amnesia и Telemt разные форматы)."""
    if item["kind"] == "wireguard":
        expires_at = item.get("expires_at")
        if not expires_at:
            return "—"
        return datetime.fromtimestamp(expires_at, UTC).strftime("%d.%m.%Y")

    value = item.get("expiration")
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(str(value)).strftime("%d.%m.%Y")
    except ValueError:
        return str(value)


def _traffic_text(octets: int | None) -> str:
    if not octets:
        return "—"
    return f"{octets / (1024 ** 3):.2f} ГБ"


def _orphan_button(item: dict, index: int) -> InlineKeyboardButton:
    icon = "🔐" if item["kind"] == "wireguard" else "📡"
    label = f"{icon} {_orphan_title(item)}"
    if len(label) > MAX_BUTTON_TEXT - 1:
        label = label[: MAX_BUTTON_TEXT - 2] + "…"
    return InlineKeyboardButton(
        text=label, callback_data=f"admin_orphan_{index}"
    )


async def _render_orphans(
    callback: CallbackQuery,
    state: FSMContext,
    page: int,
    *,
    reload: bool = False,
) -> bool:
    """Экран бесхозных конфигов. С `reload` заново опрашивает сервисы."""
    if not await _ensure_admin(callback):
        return False

    if reload:
        await state.clear()
        async with get_db_session() as db:
            orphans, warnings = await _collect_orphans(db)
        await state.update_data(
            {ORPHANS_KEY: orphans, ORPHAN_WARNINGS_KEY: warnings}
        )
    else:
        data = await state.get_data()
        orphans = data.get(ORPHANS_KEY) or []
        warnings = data.get(ORPHAN_WARNINGS_KEY) or []

    kb = InlineKeyboardBuilder()
    if not orphans:
        text = (
            "🧹 <b>Лишние конфиги</b>\n\n"
            "Всё чисто: в Amnesia и Telemt нет конфигов вне базы."
        )
        if warnings:
            text += "\n\n⚠️ Не удалось проверить: " + escape(", ".join(warnings))
        kb.row(
            InlineKeyboardButton(
                text="🔄 Проверить снова", callback_data="admin_orphans"
            )
        )
        kb.row(InlineKeyboardButton(text="🔙 В админку", callback_data="admin_panel"))
        await show_screen(callback, text, kb.as_markup())
        return True

    page_items, page, total_pages = paginate(orphans, page)
    start = page * PAGE_SIZE
    for offset, item in enumerate(page_items):
        kb.row(_orphan_button(item, start + offset))

    pager = pagination_row(ADMIN_ORPHANS_PREFIX, page, total_pages)
    if pager:
        kb.row(*pager)
    kb.row(
        InlineKeyboardButton(text="🔄 Проверить снова", callback_data="admin_orphans")
    )
    kb.row(InlineKeyboardButton(text="🔙 В админку", callback_data="admin_panel"))

    text = f"🧹 <b>Лишние конфиги</b>\n\nНайдено: <b>{len(orphans)}</b>"
    if warnings:
        text += "\n⚠️ Не удалось проверить: " + escape(", ".join(warnings))
    if total_pages > 1:
        text += f"\nСтраница {page + 1}/{total_pages}"
    text += (
        "\n\nЭти конфиги есть в сервисе, но не привязаны к базе. "
        "Выберите, чтобы привязать или удалить:"
    )
    await show_screen(callback, text, kb.as_markup())
    return True


def _orphan_text(item: dict) -> str:
    if item["kind"] == "wireguard":
        status = "✅ Активен" if item["status"] == "active" else "⛔️ Выключен"
        return (
            f"🔐 <b>{escape(item['name'])}</b>\n\n"
            "Клиент Amnesia без записи в базе.\n"
            f"Сервер: {escape(item['server_ip'])}\n"
            f"Протокол: {item['protocol']}\n"
            f"Статус: {status}\n"
            f"Адреса: {escape(item['allowed_ips'] or '—')}\n"
            f"Действует до: {_orphan_expiry_text(item)}\n"
            f"Peer ID: <code>{escape(item['client_id'])}</code>\n\n"
            "⚠️ Скачать .conf нельзя: Amnesia не отдаёт приватный ключ клиента."
        )

    link = item.get("link")
    return (
        f"📡 <b>{escape(item['username'])}</b>\n\n"
        "Пользователь Telemt без записи в базе.\n"
        f"Действует до: {_orphan_expiry_text(item)}\n"
        f"Трафик: {_traffic_text(item.get('total_octets'))}\n"
        f"Ссылка: {escape(link) if link else '—'}"
    )


async def _render_orphan(callback: CallbackQuery, state: FSMContext, index: int) -> bool:
    """Карточка бесхозного конфига с привязкой и удалением."""
    if not await _ensure_admin(callback):
        return False

    item = await _orphan_at(state, index)
    if item is None:
        await callback.answer(
            "Список устарел, проверьте лишние конфиги снова", show_alert=True
        )
        return False

    kb = InlineKeyboardBuilder()
    kb.button(
        text="🔗 Привязать к пользователю",
        callback_data=f"admin_orphan_link_{index}",
    )
    kb.button(
        text="🗑 Удалить из сервиса",
        callback_data=f"admin_orphan_del_{index}",
    )
    kb.button(text="🔙 К списку", callback_data="admin_orphans")
    kb.adjust(1)
    await show_screen(callback, _orphan_text(item), kb.as_markup())
    return True


async def _render_orphan_delete(
    callback: CallbackQuery, state: FSMContext, index: int
) -> bool:
    """Подтверждение удаления бесхозного конфига из внешнего сервиса."""
    if not await _ensure_admin(callback):
        return False

    item = await _orphan_at(state, index)
    if item is None:
        await callback.answer(
            "Список устарел, проверьте лишние конфиги снова", show_alert=True
        )
        return False

    source = "Amnesia" if item["kind"] == "wireguard" else "Telemt"
    text = (
        "⚠️ <b>Удаление из сервиса</b>\n\n"
        f"Конфиг «{escape(_orphan_title(item))}» будет удалён из {source}. "
        "Записи в базе у него нет, поэтому откатить удаление нельзя."
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Да, удалить", callback_data=f"admin_orphan_drop_{index}")
    kb.button(text="↩️ Отмена", callback_data=f"admin_orphan_{index}")
    kb.adjust(1)
    await show_screen(callback, text, kb.as_markup())
    return True


async def _find_user(db, query: str):
    """Пользователь по username, Telegram ID или внутреннему id."""
    if query.isdigit():
        user = await UserRepository.get_by_telegram_id(db, int(query))
        if user:
            return user
        return await UserRepository.get_by_id(db, int(query))
    return await UserRepository.get_by_username(db, query)


# ---- Обработчики ----

@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    """Админская панель командой /admin (только для ADMIN_TG)."""
    from_user = message.from_user
    if from_user is None or not is_admin_telegram_id(from_user.id):
        await message.answer("⛔️ Недостаточно прав")
        return
    await state.clear()
    await message.answer(
        "🛠 <b>Админка</b>\n\nВыберите раздел:",
        parse_mode="HTML",
        reply_markup=get_admin_menu_kb(),
    )


@router.callback_query(lambda c: c.data == "admin_panel")
async def show_admin_panel(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_admin(callback):
        return
    await state.clear()
    await show_screen(
        callback,
        "🛠 <b>Админка</b>\n\nВыберите раздел:",
        get_admin_menu_kb(),
    )
    await callback.answer()


@router.callback_query(lambda c: c.data == "balance_bot")
async def show_balance_bot(callback: CallbackQuery, bot: Bot):
    if not await _ensure_admin(callback):
        return
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    try:
        star_amount = await bot.get_my_star_balance()
        text = f"⭐️ <b>Баланс бота</b>\n\nТекущий баланс: <b>{star_amount.amount}</b> ⭐️"
    except Exception as e:  # noqa: BLE001 - ошибка Telegram API не должна ломать меню
        logger.error(f"Не удалось получить баланс бота: {e}")
        await callback.answer("❌ Не удалось получить баланс бота", show_alert=True)
        return

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="🔙 В админку", callback_data="admin_panel"))
    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    await show_screen(callback, text, kb.as_markup())
    await callback.answer()


@router.callback_query(lambda c: c.data == "admin_configs")
async def list_admin_configs(callback: CallbackQuery):
    if await _render_admin_configs(callback, 0):
        await callback.answer()


@router.callback_query(
    lambda c: c.data and c.data.startswith(f"{ADMIN_CONFIGS_PREFIX}_")
)
async def list_admin_configs_page(callback: CallbackQuery):
    if not callback.data:
        await callback.answer()
        return
    if await _render_admin_configs(callback, page_from_callback(callback.data)):
        await callback.answer()


@router.callback_query(
    lambda c: c.data and c.data.startswith("admin_config_detail_")
)
async def admin_config_detail(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    if await _render_admin_config(callback, page_from_callback(callback.data)):
        await callback.answer()


@router.callback_query(
    lambda c: c.data and c.data.startswith("admin_config_delete_")
)
async def admin_config_delete_ask(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    if await _render_delete_confirm(callback, page_from_callback(callback.data)):
        await callback.answer()


@router.callback_query(
    lambda c: c.data and c.data.startswith("admin_config_confirm_")
)
async def admin_config_delete(callback: CallbackQuery):
    """Удаляет конфиг из внешнего сервиса и из БД, затем обновляет список."""
    if not callback.data:
        await callback.answer()
        return
    if not await _ensure_admin(callback):
        return

    service_id = page_from_callback(callback.data)
    async with get_db_session() as db:
        service = await ServiceRepository.get_by_id_with_user(db, service_id)
        if not service:
            await callback.answer("Конфиг не найден", show_alert=True)
            return

        try:
            await ServiceManager.delete_service(db, service)
        except Exception:
            logger.exception("Не удалось удалить конфиг %s", service_id)
            await callback.answer(
                "❌ Не удалось удалить конфиг из сервиса. Подробности в логах.",
                show_alert=True,
            )
            return

    logger.info(
        "Администратор %s удалил конфиг %s", callback.from_user.id, service_id
    )
    await _render_admin_configs(callback, 0)
    await callback.answer("✅ Конфиг удалён")


# ---- Лишние конфиги: поиск, привязка, удаление ----

@router.callback_query(lambda c: c.data == "admin_orphans")
async def list_orphans(callback: CallbackQuery, state: FSMContext):
    if await _render_orphans(callback, state, 0, reload=True):
        await callback.answer()


@router.callback_query(
    lambda c: c.data and c.data.startswith(f"{ADMIN_ORPHANS_PREFIX}_")
)
async def list_orphans_page(callback: CallbackQuery, state: FSMContext):
    if not callback.data:
        await callback.answer()
        return
    if await _render_orphans(
        callback, state, page_from_callback(callback.data)
    ):
        await callback.answer()


@router.callback_query(
    lambda c: c.data
    and c.data.startswith("admin_orphan_")
    and c.data[len("admin_orphan_"):].isdigit()
)
async def orphan_detail(callback: CallbackQuery, state: FSMContext):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    if await _render_orphan(callback, state, page_from_callback(callback.data)):
        await callback.answer()


@router.callback_query(
    lambda c: c.data and c.data.startswith("admin_orphan_del_")
)
async def orphan_delete_ask(callback: CallbackQuery, state: FSMContext):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    index = page_from_callback(callback.data)
    if await _render_orphan_delete(callback, state, index):
        await callback.answer()


@router.callback_query(
    lambda c: c.data and c.data.startswith("admin_orphan_drop_")
)
async def orphan_delete(callback: CallbackQuery, state: FSMContext):
    """Удаляет бесхозный конфиг только из внешнего сервиса."""
    if not callback.data:
        await callback.answer()
        return
    if not await _ensure_admin(callback):
        return

    index = page_from_callback(callback.data)
    item = await _orphan_at(state, index)
    if item is None:
        await callback.answer(
            "Список устарел, проверьте лишние конфиги снова", show_alert=True
        )
        return

    try:
        async with get_db_session() as db:
            if item["kind"] == "wireguard":
                await WireGuardRepository.delete_external_client(
                    db, item["server_ip"], item["client_id"], item["protocol"]
                )
            else:
                await ProxyRepository.delete_external_user(item["username"])
    except Exception:
        logger.exception("Не удалось удалить бесхозный конфиг %s", index)
        await callback.answer(
            "❌ Не удалось удалить конфиг из сервиса. Подробности в логах.",
            show_alert=True,
        )
        return

    data = await state.get_data()
    orphans = list(data.get(ORPHANS_KEY) or [])
    if 0 <= index < len(orphans):
        orphans.pop(index)
    await state.update_data({ORPHANS_KEY: orphans})

    logger.info(
        "Администратор %s удалил бесхозный конфиг %s",
        callback.from_user.id,
        _orphan_title(item),
    )
    await _render_orphans(callback, state, 0)
    await callback.answer("✅ Конфиг удалён из сервиса")


@router.callback_query(
    lambda c: c.data and c.data.startswith("admin_orphan_link_")
)
async def orphan_attach_ask(callback: CallbackQuery, state: FSMContext):
    """Спрашивает пользователя, к которому привязать бесхозный конфиг."""
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    if not await _ensure_admin(callback):
        return

    index = page_from_callback(callback.data)
    item = await _orphan_at(state, index)
    if item is None:
        await callback.answer(
            "Список устарел, проверьте лишние конфиги снова", show_alert=True
        )
        return

    await remember_screen(state, callback.message)
    await state.update_data({ORPHAN_INDEX_KEY: index})
    await state.set_state(AdminState.waiting_user)

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="🔙 К лишним", callback_data="admin_orphans"))
    await show_screen(
        callback,
        "🔗 <b>Привязка конфига</b>\n\n"
        f"Конфиг: <b>{escape(_orphan_title(item))}</b>\n\n"
        "Отправьте <b>username</b> или <b>Telegram ID</b> пользователя, "
        "к которому его нужно привязать.\n\n"
        "Отмена — /cancel",
        kb.as_markup(),
    )
    await callback.answer()


@router.message(AdminState.waiting_user)
async def orphan_attach(message: Message, state: FSMContext):
    """Создаёт запись сервиса для бесхозного конфига и владельца."""
    from_user = message.from_user
    if from_user is None or not is_admin_telegram_id(from_user.id):
        await state.clear()
        return

    query = (message.text or "").strip().lstrip("@")
    if not query:
        await message.answer("Отправьте username или Telegram ID пользователя.")
        return

    data = await state.get_data()
    index = data.get(ORPHAN_INDEX_KEY)
    orphans = data.get(ORPHANS_KEY) or []
    item = (
        orphans[index]
        if isinstance(index, int) and 0 <= index < len(orphans)
        else None
    )
    if item is None:
        await message.answer("Список устарел — откройте админку заново: /admin")
        await state.clear()
        return

    async with get_db_session() as db:
        user = await _find_user(db, query)
        if user is None:
            await message.answer(
                "❌ Пользователь не найден. Проверьте username или Telegram ID."
            )
            return

        try:
            if item["kind"] == "wireguard":
                service = await WireGuardRepository.attach_external_client(
                    db,
                    user.id,
                    name=item["name"],
                    client_id=item["client_id"],
                    server_ip=item["server_ip"],
                    expires_at=item.get("expires_at"),
                    is_active=item.get("status") == "active",
                )
            else:
                service = await ProxyRepository.attach_external_user(
                    db,
                    user.id,
                    username=item["username"],
                    link=item.get("link"),
                    expiration=item.get("expiration"),
                )
        except ValueError as error:
            await message.answer(f"❌ {escape(str(error))}")
            return
        except Exception:
            logger.exception("Не удалось привязать бесхозный конфиг к %s", user.id)
            await message.answer(
                "❌ Не удалось привязать конфиг. Подробности в логах."
            )
            await state.clear()
            return

    owner = user.username or f"id {user.id}"
    text = (
        f"✅ Конфиг <b>{escape(service.name)}</b> привязан к "
        f"<b>{escape(owner)}</b>"
    )
    if item["kind"] == "wireguard":
        text += (
            "\n\n⚠️ Скачивание .conf недоступно: приватный ключ остался "
            "у устройства пользователя. Если нужен файл — выпустите новый конфиг."
        )

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="🧹 К лишним", callback_data="admin_orphans"))
    kb.row(InlineKeyboardButton(text="🔙 В админку", callback_data="admin_panel"))
    await show_saved_screen(state, message.bot, text, kb.as_markup(), fallback=message)
    await state.clear()
