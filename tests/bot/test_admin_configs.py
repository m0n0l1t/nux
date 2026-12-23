"""Тесты админского раздела бота: список всех конфигов и их удаление."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import InlineKeyboardMarkup, Message

from services.bot.handlers import admin as admin_module
from services.bot.handlers.admin import (
    ADMIN_CONFIGS_PREFIX,
    get_admin_menu_kb,
)

ADMIN_TG = "424242"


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


def _callback(data: str = "admin_configs", tg_id: int = 424242) -> MagicMock:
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
        "name": f"svc-{service_id}",
        "service_type": "wireguard",
        "link": "vpn://config",
        "external_id": f"ext-{service_id}",
        "server_ip": "1.2.3.4",
        "is_active": True,
        "expiration_date": datetime.now() + timedelta(days=10),
        "created_at": datetime(2026, 1, 1, 12, 0),
        "user": SimpleNamespace(id=1, username="owner", telegram_id=42),
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_admin_menu_keyboard_has_configs_orphans_and_feedback():
    markup = get_admin_menu_kb()

    assert {"admin_configs", "admin_orphans", "admin_feedback", "back_to_menu"} == _callbacks(markup)


async def test_admin_list_denied_for_regular_user(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    mocker.patch.object(Message, "edit_text", AsyncMock())
    get_all = mocker.patch.object(
        admin_module.ServiceRepository, "get_all_with_users", AsyncMock(return_value=[])
    )
    callback = _callback(data="admin_configs", tg_id=1)

    assert await admin_module._render_admin_configs(callback, 0) is False

    get_all.assert_not_awaited()
    callback.answer.assert_awaited_once()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_admin_list_renders_all_configs_with_pagination(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.ServiceRepository,
        "get_all_with_users",
        AsyncMock(return_value=[_service(i) for i in range(1, 8)]),
    )

    assert await admin_module._render_admin_configs(_callback(), 0) is True

    text = edit.await_args.args[0]
    assert "Всего: <b>7</b>" in text
    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert f"{ADMIN_CONFIGS_PREFIX}_1" in callbacks
    assert "admin_config_detail_1" in callbacks


async def test_admin_list_marks_expired_configs(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    expired = _service(1, expiration_date=datetime.now() - timedelta(days=1))
    mocker.patch.object(
        admin_module.ServiceRepository,
        "get_all_with_users",
        AsyncMock(return_value=[expired, _service(2)]),
    )

    await admin_module._render_admin_configs(_callback(), 0)

    text = edit.await_args.args[0]
    assert "Истёк срок: <b>1</b>" in text
    labels = [
        button.text
        for row in edit.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert any(label.startswith("⌛️") for label in labels)


async def test_admin_list_empty_state_has_back_button(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.ServiceRepository,
        "get_all_with_users",
        AsyncMock(return_value=[]),
    )

    await admin_module._render_admin_configs(_callback(), 0)

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert "admin_panel" in callbacks


async def test_admin_config_detail_shows_owner_and_delete(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.ServiceRepository,
        "get_by_id_with_user",
        AsyncMock(return_value=_service(5)),
    )

    assert await admin_module._render_admin_config(_callback("admin_config_detail_5"), 5)

    text = edit.await_args.args[0]
    assert "@owner" in text
    assert "1.2.3.4" in text
    assert "admin_config_delete_5" in _callbacks(edit.await_args.kwargs["reply_markup"])


async def test_admin_delete_asks_for_confirmation(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.ServiceRepository,
        "get_by_id_with_user",
        AsyncMock(return_value=_service(5)),
    )

    await admin_module._render_delete_confirm(_callback("admin_config_delete_5"), 5)

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert {"admin_config_confirm_5", "admin_config_detail_5"} <= callbacks


async def test_admin_delete_removes_from_service_and_db(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.ServiceRepository,
        "get_by_id_with_user",
        AsyncMock(return_value=_service(5)),
    )
    delete = mocker.patch.object(
        admin_module.ServiceManager, "delete_service", AsyncMock()
    )
    mocker.patch.object(
        admin_module.ServiceRepository,
        "get_all_with_users",
        AsyncMock(return_value=[]),
    )
    callback = _callback("admin_config_confirm_5")

    await admin_module.admin_config_delete(callback)

    delete.assert_awaited_once()
    assert delete.await_args.args[1].id == 5
    callback.answer.assert_awaited_once_with("✅ Конфиг удалён")


async def test_admin_delete_reports_service_error(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.ServiceRepository,
        "get_by_id_with_user",
        AsyncMock(return_value=_service(5)),
    )
    mocker.patch.object(
        admin_module.ServiceManager,
        "delete_service",
        AsyncMock(side_effect=RuntimeError("api down")),
    )
    callback = _callback("admin_config_confirm_5")

    await admin_module.admin_config_delete(callback)

    edit.assert_not_awaited()
    callback.answer.assert_awaited_once()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_admin_delete_denied_for_regular_user(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    delete = mocker.patch.object(
        admin_module.ServiceManager, "delete_service", AsyncMock()
    )
    callback = _callback("admin_config_confirm_5", tg_id=1)

    await admin_module.admin_config_delete(callback)

    delete.assert_not_awaited()
    callback.answer.assert_awaited_once()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_cmd_admin_denied_for_regular_user(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    message = MagicMock()
    message.from_user = MagicMock(id=1)
    message.answer = AsyncMock()

    await admin_module.cmd_admin(message, AsyncMock())

    assert "Недостаточно прав" in message.answer.await_args.args[0]


async def test_cmd_admin_opens_panel_for_admin(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    message = MagicMock()
    message.from_user = MagicMock(id=424242)
    message.answer = AsyncMock()
    state = AsyncMock()

    await admin_module.cmd_admin(message, state)

    text = message.answer.await_args.args[0]
    assert "Админка" in text
    assert "admin_configs" in _callbacks(message.answer.await_args.kwargs["reply_markup"])
    state.clear.assert_awaited_once()
