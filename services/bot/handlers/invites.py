from urllib.parse import quote

from aiogram import Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import build_invite_link
from db.repositories import InviteRepository, UserRepository
from services.bot.utils.db_helpers import get_db_session
from services.bot.utils.navigation import (
    page_from_callback,
    paginate,
    pagination_row,
    show_screen,
)

router = Router()

# Префикс пагинации списка инвайтов
INVITES_PREFIX = "invites_page"


def _invite_line(invite) -> str:
    """Строка списка инвайтов: готовая ссылка для друга."""
    return f"👉 {build_invite_link(invite.code)}"


def _quota_left(quota: int | None, unused: int) -> int | None:
    """Сколько ещё инвайтов можно создать. None — без ограничений."""
    if quota is None:
        return None
    return max(0, quota - unused)


def _quota_line(quota: int | None, unused: int) -> str:
    """Сколько ещё неиспользованных инвайтов можно создать."""
    left = _quota_left(quota, unused)
    if left is None:
        return "➕ Можно создать ещё: без ограничений"
    return f"➕ Можно создать ещё: <b>{left}</b> из {quota}"


def _share_url(link: str) -> str:
    """Кнопка «Отправить другу» — открывает выбор чата в Telegram."""
    text = quote("Присоединяйся к Nux — регистрируйся по моей ссылке!")
    return f"https://t.me/share/url?url={quote(link, safe='')}&text={text}"


async def _render_invites(callback: CallbackQuery, page: int) -> bool:
    """Экран инвайтов: остаток лимита и ссылки неиспользованных.

    Полный список с использованными не показываем: их ссылки уже мертвы, а
    история только разрастается и вытесняет то, что ещё можно передать.

    Возвращает False, если пользователь не авторизован (ответ уже отправлен).
    """
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return False
        invites = await InviteRepository.get_by_creator(db, user.id)

    # Репозиторий уже отдаёт свежие ссылки первыми
    available = [inv for inv in invites if InviteRepository.is_available(inv)]
    quota_left = _quota_left(user.invite_quota, len(available))
    can_create = quota_left is None or quota_left > 0

    kb = InlineKeyboardBuilder()
    lines = [
        "🎫 <b>Ваши инвайты</b>",
        "",
        f"🟢 Неиспользованных: <b>{len(available)}</b>",
        _quota_line(user.invite_quota, len(available)),
    ]

    if available:
        page_invites, page, total_pages = paginate(available, page)
        if total_pages > 1:
            lines.append(f"Страница {page + 1}/{total_pages}")
        lines.append("")
        lines.extend(_invite_line(inv) for inv in page_invites)

        pager = pagination_row(INVITES_PREFIX, page, total_pages)
        if pager:
            kb.row(*pager)
    elif can_create:
        lines += ["", "Рабочих ссылок нет — создайте инвайт."]
    else:
        lines += ["", "Рабочих ссылок нет, а лимит уже исчерпан."]

    if can_create:
        kb.row(
            InlineKeyboardButton(text="✨ Создать инвайт", callback_data="create_invite")
        )
    else:
        # Кнопка скрыта: сервер всё равно откажет, но пусть не обещает лишнего
        lines += [
            "",
            (
                "⚠️ Лимит неиспользованных инвайтов исчерпан — "
                "передайте уже созданные ссылки."
            ),
        ]

    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    await show_screen(callback, "\n".join(lines), kb.as_markup())
    return True


@router.callback_query(lambda c: c.data == "invites")
async def list_invites(callback: CallbackQuery):
    if await _render_invites(callback, 0):
        await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith(f"{INVITES_PREFIX}_"))
async def invites_page(callback: CallbackQuery):
    if not callback.data:
        await callback.answer()
        return
    if await _render_invites(callback, page_from_callback(callback.data)):
        await callback.answer()


@router.callback_query(lambda c: c.data == "create_invite")
async def create_invite_cmd(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь", show_alert=True)
            return
        invites = await InviteRepository.get_by_creator(db, user.id)
        unused = [inv for inv in invites if InviteRepository.is_available(inv)]
        if user.invite_quota is not None and len(unused) >= user.invite_quota:
            await callback.answer(
                f"Вы исчерпали лимит неиспользованных инвайтов ({user.invite_quota})",
                show_alert=True
            )
            return
        invite = await InviteRepository.create(db, user.id, None)
        # После создания лимит мог закончиться — «Создать ещё» тогда не нужна
        quota_left = _quota_left(user.invite_quota, len(unused) + 1)

    # Сразу отдаём готовую ссылку: код в ней уже подставлен.
    link = build_invite_link(invite.code)
    text = (
        "🎉 <b>Инвайт создан!</b>\n\n"
        "Отправьте другу эту ссылку — он зарегистрируется на сайте, "
        "а после регистрации привяжет Telegram:\n\n"
        f"👉 {link}\n\n"
        "💡 Ссылка одноразовая: один инвайт = один пользователь."
    )

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="📤 Отправить другу", url=_share_url(link)))
    if quota_left is None or quota_left > 0:
        kb.row(InlineKeyboardButton(text="✨ Создать ещё", callback_data="create_invite"))
    kb.row(InlineKeyboardButton(text="🎫 Мои инвайты", callback_data="invites"))
    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    await show_screen(callback, text, kb.as_markup())
    await callback.answer("✅ Инвайт создан")
