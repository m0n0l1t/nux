"""Тесты раздела «Мобильный»: подписки Remnawave прямо из бота."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import InlineKeyboardMarkup, Message

from services.bot.handlers import remnawave as vless_module
from services.bot.keyboards import get_vless_options


def _callbacks(markup: InlineKeyboardMarkup) -> set[str]:
    return {
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    }


def _async_ctx(value):
    """Мок async-контекстного менеджера (для get_db_session)."""
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=value)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


def _callback(data: str = "vless", tg_id: int = 42) -> MagicMock:
    callback = MagicMock()
    callback.message = Message.model_construct(message_id=10)
    callback.from_user = MagicMock(id=tg_id)
    callback.answer = AsyncMock()
    callback.data = data
    return callback


def _service(service_id: int, **kwargs) -> SimpleNamespace:
    base = {
        "id": service_id,
        "user_id": 1,
        "name": f"Подписка {service_id}",
        "service_type": "remnawave",
        "link": f"https://sub.example.com/{service_id}",
        "external_id": f"uuid-{service_id}",
        "server_ip": "https://panel.example.com",
        "is_active": True,
        "expiration_date": datetime.now() + timedelta(days=30),
        "created_at": datetime(2026, 1, 1, 12, 0),
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_vless_options_keyboard_has_create_list_and_back():
    assert {
        "vless_create",
        "vless_list",
        "help_vless",
        "tariffs",
        "back_to_menu",
    } == _callbacks(get_vless_options())


async def test_create_vless_creates_and_shows_detail(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    create = mocker.patch.object(
        vless_module.RemnawaveRepository,
        "create_for_user",
        AsyncMock(return_value=_service(7)),
    )
    callback = _callback("vless_create")

    await vless_module.create_vless(callback)

    create.assert_awaited_once()
    # Репозиторий сам строит техническое имя и забавное название
    assert create.await_args.args[1] == 1
    assert len(create.await_args.args) == 2
    text = edit.await_args.args[0]
    assert "создана" in text
    assert "https://sub.example.com/7" in text
    assert {"vless_delete_7", "vless_list"} <= _callbacks(
        edit.await_args.kwargs["reply_markup"]
    )
    callback.answer.assert_awaited_once()


async def test_create_vless_error_is_html_escaped(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        vless_module.RemnawaveRepository,
        "create_for_user",
        AsyncMock(side_effect=RuntimeError("<class 'httpx.Error'>: boom")),
    )

    await vless_module.create_vless(_callback("vless_create"))

    text = edit.await_args.args[0]
    assert "<class" not in text
    assert "&lt;class" in text


async def test_create_vless_requires_authorization(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=None),
    )
    create = mocker.patch.object(
        vless_module.RemnawaveRepository, "create_for_user", AsyncMock()
    )
    callback = _callback("vless_create")

    await vless_module.create_vless(callback)

    create.assert_not_awaited()
    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_list_vless_shows_items_and_pagination(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        vless_module.ServiceRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=[_service(i) for i in range(1, 8)]),
    )

    assert await vless_module._render_list(_callback("vless_list"), 0) is True

    text = edit.await_args.args[0]
    assert "Всего подписок: <b>7</b>" in text
    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert f"{vless_module.VLESS_LIST_PREFIX}_1" in callbacks
    assert "vless_detail_1" in callbacks
    assert "vless_create" in callbacks


async def test_list_vless_empty_state_has_options(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        vless_module.ServiceRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=[]),
    )

    await vless_module._render_list(_callback("vless_list"), 0)

    assert {"vless_create", "vless_list", "back_to_menu"} <= _callbacks(
        edit.await_args.kwargs["reply_markup"]
    )


async def test_vless_detail_shows_link_and_delete(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        vless_module.ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(5)),
    )

    await vless_module.vless_detail(_callback("vless_detail_5"))

    text = edit.await_args.args[0]
    assert "https://sub.example.com/5" in text
    assert "vless_delete_5" in _callbacks(edit.await_args.kwargs["reply_markup"])


async def test_vless_detail_not_found_alerts(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        vless_module.ServiceRepository, "get_by_id", AsyncMock(return_value=None)
    )
    callback = _callback("vless_detail_404")

    await vless_module.vless_detail(callback)

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_vless_delete_asks_for_confirmation(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        vless_module.ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(5)),
    )

    await vless_module.vless_delete_ask(_callback("vless_delete_5"))

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert {"vless_confirm_5", "vless_detail_5"} <= callbacks


async def test_vless_confirm_removes_subscription_and_rerenders_list(mocker):
    mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        vless_module.ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(5)),
    )
    mocker.patch.object(
        vless_module.ServiceRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=[]),
    )
    delete = mocker.patch.object(
        vless_module.RemnawaveRepository, "delete", AsyncMock()
    )
    callback = _callback("vless_confirm_5")

    await vless_module.vless_delete(callback)

    delete.assert_awaited_once()
    assert delete.await_args.args[1].id == 5
    callback.answer.assert_any_await("✅ Подписка удалена")


async def test_vless_confirm_reports_delete_error(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        vless_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        vless_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        vless_module.ServiceRepository,
        "get_by_id",
        AsyncMock(return_value=_service(5)),
    )
    mocker.patch.object(
        vless_module.RemnawaveRepository,
        "delete",
        AsyncMock(side_effect=RuntimeError("api down")),
    )
    callback = _callback("vless_confirm_5")

    await vless_module.vless_delete(callback)

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True
