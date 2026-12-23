"""Тесты бота. Telegram и БД не используются — всё через моки."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import InlineKeyboardMarkup, Message

from services.bot import handlers
from services.bot.handlers import balance as balance_module
from services.bot.handlers import invites as invites_module
from services.bot.handlers import register_all_handlers
from services.bot.handlers.balance import get_service_actions_kb
from services.bot.handlers.menu import main_menu_text
from services.bot.keyboards import (
    get_back_kb,
    get_main_menu_kb,
    get_vless_options,
    get_wg_options,
)
from services.bot.utils import summary as summary_module

HANDLER_MODULES = [
    handlers.admin,
    handlers.balance,
    handlers.cancel,
    handlers.chat_member,
    handlers.donations,
    handlers.feedback,
    handlers.instructions,
    handlers.invites,
    handlers.menu,
    handlers.remnawave,
    handlers.services,
    handlers.start,
]


def _callbacks(markup: InlineKeyboardMarkup) -> set[str]:
    return {
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    }


def test_register_all_handlers_includes_every_router():
    dp = MagicMock(spec=["include_router"])

    register_all_handlers(dp)

    assert dp.include_router.call_count == len(HANDLER_MODULES)


def test_each_handler_module_exposes_router():
    for module in HANDLER_MODULES:
        assert hasattr(module, "router"), module.__name__


def test_main_menu_keyboard_callbacks():
    markup = get_main_menu_kb(tid=123456)

    assert isinstance(markup, InlineKeyboardMarkup)
    assert {
        "donate",
        "vless",
        "wg",
        "invites",
        "feedback",
    } <= _callbacks(markup)
    # Список услуг живёт в разделах продуктов, отдельной кнопки в меню нет
    assert "my_services" not in _callbacks(markup)
    # Инструкции и тарифы живут в разделах продуктов, а не в главном меню
    assert "instructions" not in _callbacks(markup)
    assert "tariffs" not in _callbacks(markup)
    # Создание инвайта — кнопка внутри раздела «🎫 Пригласить», не в меню
    assert "create_invite" not in _callbacks(markup)
    assert "topup" not in _callbacks(markup)
    assert "balance" not in _callbacks(markup)


def test_main_menu_orders_services_first():
    """Услуги — первым рядом, ниже оплата и приглашения."""
    markup = get_main_menu_kb(tid=123456)

    rows = [[button.callback_data for button in row] for row in markup.inline_keyboard]

    assert rows == [
        ["vless", "wg"],
        ["donate", "invites"],
        ["feedback"],
    ]


def test_main_menu_keeps_admin_button_on_own_row(mocker):
    mocker.patch("services.bot.keyboards.ADMIN_TG", "424242")

    markup = get_main_menu_kb(tid=424242)

    rows = [[button.callback_data for button in row] for row in markup.inline_keyboard]

    assert rows == [
        ["admin_panel"],
        ["vless", "wg"],
        ["donate", "invites"],
        ["feedback"],
    ]


def test_main_menu_has_no_admin_button_for_regular_user():
    markup = get_main_menu_kb(tid=123456)

    assert "admin_panel" not in _callbacks(markup)


def test_main_menu_adds_admin_button_for_admin(mocker):
    mocker.patch("services.bot.keyboards.ADMIN_TG", "424242")

    markup = get_main_menu_kb(tid=424242)

    assert "admin_panel" in _callbacks(markup)


def test_back_keyboard_default_callback():
    markup = get_back_kb()

    assert _callbacks(markup) == {"back_to_menu"}


def test_back_keyboard_custom_callback():
    markup = get_back_kb("custom_back")

    assert _callbacks(markup) == {"custom_back"}


def test_wg_options_keyboard():
    markup = get_wg_options()

    assert {
        "wg_create",
        "wg_list",
        "help_guard",
        "tariffs",
        "back_to_menu",
    } == _callbacks(markup)


def test_vless_options_keyboard():
    markup = get_vless_options()

    assert {
        "vless_create",
        "vless_list",
        "help_vless",
        "tariffs",
        "back_to_menu",
    } == _callbacks(markup)


async def test_guard_help_returns_to_guard_section(mocker):
    """Инструкция «Компьютер» встроена в раздел: есть возврат в раздел."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())

    await handlers.instructions.help_guard(_callback())

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert {"wg", "instructions"} <= callbacks


async def test_vless_help_returns_to_vless_section(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())

    await handlers.instructions.help_vless(_callback())

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert {"vless", "instructions"} <= callbacks


def test_service_actions_keyboard_offers_donation_only():
    """Оплата и продление — только донатом, кнопки звёзд нет."""
    markup = get_service_actions_kb(service_id=7)

    assert _callbacks(markup) == {
        "donate",
        "delete_service_7",
        "my_services",
    }


def test_main_menu_text_contains_user():
    user = SimpleNamespace(username="nux")

    text = main_menu_text(user)

    assert "nux" in text
    assert "⭐" not in text


def test_main_menu_text_appends_summary():
    """Сводка по услугам попадает в шапку меню, если передана."""
    user = SimpleNamespace(username="nux")

    text = main_menu_text(user, "📦 Услуг: <b>1</b> · ⏳ осталось: <b>5</b> дн.")

    assert "Услуг: <b>1</b>" in text
    assert main_menu_text(user) != text


# ---- Меню зациклены: списки редактируют сообщение, а не шлют новые ----

def _async_ctx(value):
    """Мок async-контекстного менеджера (для get_db_session)."""
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=value)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


def _callback() -> MagicMock:
    callback = MagicMock()
    callback.message = Message.model_construct(message_id=10)
    callback.from_user = MagicMock(id=1)
    callback.answer = AsyncMock()
    callback.data = "list"
    return callback


def _service(service_id: int) -> SimpleNamespace:
    return SimpleNamespace(
        id=service_id,
        name=f"svc-{service_id}",
        service_type="wireguard",
        link="vpn://config",
        server_ip=None,
        is_active=True,
        expiration_date=datetime(2026, 1, 1),
        created_at=datetime(2025, 12, 1),
    )


async def test_services_list_edits_message(mocker):
    mocker.patch.object(Message, "edit_text", AsyncMock())
    answer = mocker.patch.object(Message, "answer", AsyncMock())
    mocker.patch.object(balance_module, "get_db_session", return_value=_async_ctx(AsyncMock()))
    mocker.patch.object(
        balance_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        balance_module.ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(1)]),
    )

    assert await balance_module._render_services(_callback(), 0) is True
    answer.assert_not_awaited()


async def test_services_list_has_pagination_for_many_items(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(balance_module, "get_db_session", return_value=_async_ctx(AsyncMock()))
    mocker.patch.object(
        balance_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        balance_module.ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=[_service(i) for i in range(1, 8)]),
    )

    await balance_module._render_services(_callback(), 0)

    markup = edit.await_args.kwargs["reply_markup"]
    assert f"{balance_module.SERVICES_PREFIX}_1" in _callbacks(markup)


async def test_invites_list_shows_quota_and_empty_hint(mocker):
    """Вместо пустого списка — счётчики и что делать дальше."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    answer = mocker.patch.object(Message, "answer", AsyncMock())
    mocker.patch.object(invites_module, "get_db_session", return_value=_async_ctx(AsyncMock()))
    mocker.patch.object(
        invites_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1, invite_quota=5)),
    )
    mocker.patch.object(
        invites_module.InviteRepository,
        "get_by_creator",
        AsyncMock(return_value=[]),
    )

    assert await invites_module._render_invites(_callback(), 0) is True
    answer.assert_not_awaited()

    text = edit.await_args.args[0]
    assert "Неиспользованных: <b>0</b>" in text
    assert "Можно создать ещё: <b>5</b> из 5" in text
    assert "Рабочих ссылок нет" in text


async def test_invites_list_has_create_button(mocker):
    """Создание инвайта доступно из раздела «🎫 Инвайты», а не из меню."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(invites_module, "get_db_session", return_value=_async_ctx(AsyncMock()))
    mocker.patch.object(
        invites_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1, invite_quota=5)),
    )
    mocker.patch.object(
        invites_module.InviteRepository, "get_by_creator", AsyncMock(return_value=[])
    )

    assert await invites_module._render_invites(_callback(), 0) is True

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert {"create_invite", "back_to_menu"} <= callbacks


async def test_invites_list_hides_create_button_when_quota_exhausted(mocker):
    """Лимит исчерпан — кнопка создания скрыта, вместо неё подсказка."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(invites_module, "get_db_session", return_value=_async_ctx(AsyncMock()))
    mocker.patch.object(
        invites_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1, invite_quota=2)),
    )
    mocker.patch.object(
        invites_module.InviteRepository,
        "get_by_creator",
        AsyncMock(
            return_value=[
                SimpleNamespace(
                    code="free-1", used_by_user_id=None, created_at=None, expires_at=None
                ),
                SimpleNamespace(
                    code="free-2", used_by_user_id=None, created_at=None, expires_at=None
                ),
            ]
        ),
    )

    assert await invites_module._render_invites(_callback(), 0) is True

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert "create_invite" not in callbacks
    assert "back_to_menu" in callbacks
    text = edit.await_args.args[0]
    assert "Можно создать ещё: <b>0</b> из 2" in text
    assert "лимит неиспользованных инвайтов исчерпан" in text.lower()


async def test_create_invite_hides_create_more_on_last_invite(mocker):
    """Последний разрешённый инвайт — «Создать ещё» больше не предлагаем."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(invites_module, "get_db_session", return_value=_async_ctx(AsyncMock()))
    mocker.patch.object(
        invites_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1, invite_quota=1)),
    )
    mocker.patch.object(
        invites_module.InviteRepository, "get_by_creator", AsyncMock(return_value=[])
    )
    mocker.patch.object(
        invites_module.InviteRepository,
        "create",
        AsyncMock(return_value=SimpleNamespace(code="abc-123")),
    )

    await invites_module.create_invite_cmd(_callback())

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert "create_invite" not in callbacks
    assert "invites" in callbacks


async def test_invites_list_hides_used_links(mocker):
    """Использованные инвайты не вываливаем списком — только счётчики."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(invites_module, "get_db_session", return_value=_async_ctx(AsyncMock()))
    mocker.patch.object(
        invites_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1, invite_quota=5)),
    )
    mocker.patch.object(
        invites_module.InviteRepository,
        "get_by_creator",
        AsyncMock(
            return_value=[
                SimpleNamespace(
                    code="used-1", used_by_user_id=9, created_at=None, expires_at=None
                ),
                SimpleNamespace(
                    code="free-1", used_by_user_id=None, created_at=None, expires_at=None
                ),
            ]
        ),
    )

    assert await invites_module._render_invites(_callback(), 0) is True

    text = edit.await_args.args[0]
    assert "Неиспользованных: <b>1</b>" in text
    assert "Можно создать ещё: <b>4</b> из 5" in text
    assert "?invite=free-1" in text
    assert "used-1" not in text


async def test_create_invite_edits_message_and_has_back_button(mocker):
    """«✨ Создать инвайт» перерисовывает список в том же сообщении."""
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    answer = mocker.patch.object(Message, "answer", AsyncMock())
    mocker.patch.object(invites_module, "get_db_session", return_value=_async_ctx(AsyncMock()))
    mocker.patch.object(
        invites_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1, invite_quota=None)),
    )
    mocker.patch.object(
        invites_module.InviteRepository,
        "get_by_creator",
        AsyncMock(
            return_value=[
                SimpleNamespace(
                    code="abc-123",
                    used_by_user_id=None,
                    created_at=None,
                    expires_at=None,
                )
            ]
        ),
    )
    mocker.patch.object(
        invites_module.InviteRepository,
        "create",
        AsyncMock(return_value=SimpleNamespace(code="abc-123")),
    )
    callback = _callback()

    await invites_module.create_invite_cmd(callback)

    edit.assert_awaited_once()
    answer.assert_not_awaited()
    assert "?invite=abc-123" in edit.await_args.args[0]
    markup = edit.await_args.kwargs["reply_markup"]
    assert {"create_invite", "back_to_menu"} <= _callbacks(markup)
    callback.answer.assert_awaited_once()


async def test_wg_create_generates_name_and_edits_message(mocker):
    """Кнопка «Создать» не спрашивает имя — оно генерируется само."""
    services_module = handlers.services
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        services_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        services_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    create = mocker.patch.object(
        services_module.WireGuardRepository,
        "create",
        AsyncMock(return_value=_service(1)),
    )
    callback = _callback()

    await services_module.create_wg(callback)

    # Имя не передаём — репозиторий подберёт его сам
    assert create.await_args.args[1] == 1
    assert len(create.await_args.args) == 2
    edit.assert_awaited_once()
    assert "svc-1" in edit.await_args.args[0]
    callback.answer.assert_awaited_once()


async def test_wg_create_error_is_html_escaped(mocker):
    """Текст исключения не должен ломать HTML-разметку сообщения."""
    services_module = handlers.services
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        services_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        services_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        services_module.WireGuardRepository,
        "create",
        AsyncMock(side_effect=RuntimeError("<class 'asyncpg.Error'>: boom")),
    )
    callback = _callback()

    await services_module.create_wg(callback)

    text = edit.await_args.args[0]
    assert "<class" not in text
    assert "&lt;class" in text


# ---- Привязка Telegram к аккаунту сайта ----

async def test_start_payload_links_telegram_to_web_account(mocker):
    """Deep-link /start <инвайт> привязывает Telegram к веб-аккаунту."""
    start_module = handlers.start
    invite = SimpleNamespace(code="CODE", used_by_user_id=5, expires_at=None)
    mocker.patch.object(
        start_module.InviteRepository, "get_by_code", AsyncMock(return_value=invite)
    )
    web_user = SimpleNamespace(id=5, username="web", balance_stars=3.0, telegram_id=None)
    mocker.patch.object(
        start_module.UserRepository, "get_by_id", AsyncMock(return_value=web_user)
    )
    mocker.patch.object(
        start_module.UserRepository, "get_by_telegram_id", AsyncMock(return_value=None)
    )
    link = mocker.patch.object(
        start_module.UserRepository, "link_telegram_id", AsyncMock(return_value=True)
    )

    text, markup, ok = await start_module._resolve_invite(
        AsyncMock(), SimpleNamespace(id=99, username="tg"), "CODE"
    )

    assert ok is True
    assert "web" in text
    assert isinstance(markup, InlineKeyboardMarkup)
    link.assert_awaited_once()


async def test_start_payload_rejects_foreign_telegram_account(mocker):
    """Инвайт уже привязан к другому Telegram — не пускаем."""
    start_module = handlers.start
    invite = SimpleNamespace(code="CODE", used_by_user_id=5, expires_at=None)
    mocker.patch.object(
        start_module.InviteRepository, "get_by_code", AsyncMock(return_value=invite)
    )
    web_user = SimpleNamespace(id=5, username="web", balance_stars=3.0, telegram_id=777)
    mocker.patch.object(
        start_module.UserRepository, "get_by_id", AsyncMock(return_value=web_user)
    )
    link = mocker.patch.object(start_module.UserRepository, "link_telegram_id", AsyncMock())

    _text, _markup, ok = await start_module._resolve_invite(
        AsyncMock(), SimpleNamespace(id=99, username="tg"), "CODE"
    )

    assert ok is False
    link.assert_not_awaited()


async def test_start_payload_invalid_invite(mocker):
    start_module = handlers.start
    mocker.patch.object(
        start_module.InviteRepository, "get_by_code", AsyncMock(return_value=None)
    )

    text, _markup, ok = await start_module._resolve_invite(
        AsyncMock(), SimpleNamespace(id=99, username="tg"), "BAD"
    )

    assert ok is False
    assert "инвайт" in text.lower()


# ---- Сводка в шапке: число услуг и дни до ближайшего окончания ----

def _summary_service(is_active: bool, expiring_in_days: int = 5) -> SimpleNamespace:
    return SimpleNamespace(
        is_active=is_active,
        expiration_date=datetime.now() + timedelta(days=expiring_in_days),
    )


async def _summary_of(mocker, services) -> str:
    mocker.patch.object(
        summary_module.ServiceRepository,
        "get_by_user",
        AsyncMock(return_value=services),
    )
    return await summary_module.services_summary(AsyncMock(), SimpleNamespace(id=1))


async def test_services_summary_without_services(mocker):
    assert await _summary_of(mocker, []) == "📦 Услуг пока нет"


async def test_services_summary_all_inactive(mocker):
    text = await _summary_of(mocker, [_summary_service(False), _summary_service(False)])

    assert "Услуг: <b>2</b>" in text
    assert "все отключены" in text


async def test_services_summary_reports_overdue(mocker):
    text = await _summary_of(mocker, [_summary_service(True, -1)])

    assert "Услуг: <b>1</b>" in text
    assert "просроченные" in text


async def test_services_summary_shows_nearest_expiration(mocker):
    """Дни считаем по самому близкому сроку среди активных услуг."""
    text = await _summary_of(
        mocker,
        [_summary_service(True, 10), _summary_service(True, 20), _summary_service(False)],
    )

    assert "Услуг: <b>3</b>" in text
    assert "осталось" in text
    # 10 дней округляются вниз до 9 — точное число не фиксируем
    assert "<b>20</b>" not in text
