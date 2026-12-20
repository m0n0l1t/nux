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
    """Одна карточка списка инвайтов: ссылка на регистрацию, статус и дата."""
    used = "✅ Использован" if invite.used_by_user_id else "🟢 Не использован"
    created = (
        invite.created_at.strftime("%d.%m.%Y %H:%M")
        if invite.created_at
        else "—"
    )
    return f"{used} · {created}\n👉 {build_invite_link(invite.code)}"


def _share_url(link: str) -> str:
    """Кнопка «Отправить другу» — открывает выбор чата в Telegram."""
    text = quote("Присоединяйся к Nux — регистрируйся по моей ссылке!")
    return f"https://t.me/share/url?url={quote(link, safe='')}&text={text}"


async def _render_invites(callback: CallbackQuery, page: int) -> bool:
    """Единый экран со списком инвайтов и пагинацией.

    Возвращает False, если пользователь не авторизован (ответ уже отправлен).
    """
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return False
        invites = await InviteRepository.get_by_creator(db, user.id)

    # Свежие инвайты — первыми
    invites = sorted(
        invites,
        key=lambda inv: inv.created_at.timestamp() if inv.created_at else 0,
        reverse=True,
    )

    kb = InlineKeyboardBuilder()
    if invites:
        page_invites, page, total_pages = paginate(invites, page)
        lines = [f"🎫 <b>Ваши инвайты</b>\n\nВсего: <b>{len(invites)}</b>"]
        if total_pages > 1:
            lines.append(f"Страница {page + 1}/{total_pages}")
        lines.append("")
        lines.extend(_invite_line(inv) for inv in page_invites)

        pager = pagination_row(INVITES_PREFIX, page, total_pages)
        if pager:
            kb.row(*pager)
    else:
        lines = [
            "🎫 <b>Ваши инвайты</b>",
            "",
            "У вас пока нет созданных инвайтов.",
        ]

    kb.row(InlineKeyboardButton(text="✨ Создать инвайт", callback_data="create_invite"))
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
        unused = [inv for inv in invites if inv.used_by_user_id is None]
        if user.invite_quota is not None and len(unused) >= user.invite_quota:
            await callback.answer(
                f"Вы исчерпали лимит неиспользованных инвайтов ({user.invite_quota})",
                show_alert=True
            )
            return
        invite = await InviteRepository.create(db, user.id, None)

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
    kb.row(InlineKeyboardButton(text="✨ Создать ещё", callback_data="create_invite"))
    kb.row(InlineKeyboardButton(text="🎫 Мои инвайты", callback_data="invites"))
    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    await show_screen(callback, text, kb.as_markup())
    await callback.answer("✅ Инвайт создан")
