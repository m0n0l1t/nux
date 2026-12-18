"""Админский бот: бесхозные конфиги Amnesia/Telemt — список, привязка, удаление."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import Chat, InlineKeyboardMarkup, Message

from services.bot.handlers import admin as admin_module
from services.bot.handlers.admin import (
    ADMIN_ORPHANS_PREFIX,
    ORPHAN_INDEX_KEY,
    ORPHANS_KEY,
)
from services.bot.states import AdminState
from services.bot.utils.navigation import PAGE_SIZE

ADMIN_TG = "424242"


class FakeState:
    """Минимальная замена FSMContext: только данные и состояние."""

    def __init__(self, data: dict | None = None):
        self.data = dict(data or {})
        self.state = None

    async def get_data(self) -> dict:
        return dict(self.data)

    async def update_data(self, data: dict | None = None, **kwargs) -> None:
        self.data.update(data or {})
        self.data.update(kwargs)

    async def clear(self) -> None:
        self.data.clear()
        self.state = None

    async def set_state(self, state) -> None:
        self.state = state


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


def _callback(data: str, tg_id: int = 424242) -> MagicMock:
    callback = MagicMock()
    callback.message = Message.model_construct(
        message_id=10, chat=Chat.model_construct(id=1)
    )
    callback.from_user = MagicMock(id=tg_id)
    callback.answer = AsyncMock()
    callback.data = data
    return callback


def _wg_orphan(name: str = "Хитрый Барсук", client_id: str = "peer-1") -> dict:
    return {
        "kind": "wireguard",
        "name": name,
        "client_id": client_id,
        "server_ip": "1.1.1.1",
        "protocol": "amneziawg3",
        "status": "active",
        "allowed_ips": "10.8.1.7/32",
        "expires_at": 1790000000,
    }


def _proxy_orphan(username: str = "legacy") -> dict:
    return {
        "kind": "proxy",
        "username": username,
        "link": f"tg://proxy?server={username}",
        "expiration": "2030-01-01T00:00:00Z",
        "total_octets": 2 * 1024 ** 3,
    }


def _patch_orphan_sources(mocker, wg=(), wg_unreachable=(), proxy=()) -> None:
    mocker.patch.object(
        admin_module,
        "get_db_session",
        return_value=_async_ctx(AsyncMock()),
    )
    mocker.patch(
        "services.bot.handlers.admin.WireGuardRepository.list_external_clients",
        AsyncMock(return_value=(list(wg), list(wg_unreachable))),
    )
    mocker.patch(
        "services.bot.handlers.admin.ProxyRepository.list_external_users",
        AsyncMock(return_value=list(proxy)),
    )


# ---- Список бесхозных конфигов ----

async def test_orphans_list_renders_found_orphans_and_warnings(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    _patch_orphan_sources(
        mocker,
        wg=[_wg_orphan()],
        wg_unreachable=["5.6.7.8"],
        proxy=[_proxy_orphan()],
    )
    callback = _callback("admin_orphans")
    state = FakeState()

    await admin_module.list_orphans(callback, state)

    text = edit.await_args.args[0]
    assert "Найдено: <b>2</b>" in text
    assert "сервер 5.6.7.8" in text
    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert {"admin_orphan_0", "admin_orphan_1", "admin_panel"} <= callbacks
    assert len((await state.get_data())[ORPHANS_KEY]) == 2
    callback.answer.assert_awaited_once()


async def test_orphans_list_survives_broken_service(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch(
        "services.bot.handlers.admin.WireGuardRepository.list_external_clients",
        AsyncMock(side_effect=RuntimeError("amnesia down")),
    )
    mocker.patch(
        "services.bot.handlers.admin.ProxyRepository.list_external_users",
        AsyncMock(return_value=[_proxy_orphan()]),
    )
    state = FakeState()

    await admin_module.list_orphans(_callback("admin_orphans"), state)

    text = edit.await_args.args[0]
    assert "Найдено: <b>1</b>" in text
    assert "Amnesia" in text


async def test_orphans_list_empty_state(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    _patch_orphan_sources(mocker)

    await admin_module.list_orphans(_callback("admin_orphans"), FakeState())

    text = edit.await_args.args[0]
    assert "Всё чисто" in text
    assert {"admin_orphans", "admin_panel"} == _callbacks(
        edit.await_args.kwargs["reply_markup"]
    )


async def test_orphans_list_denied_for_regular_user(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    _patch_orphan_sources(mocker, wg=[_wg_orphan()])
    callback = _callback("admin_orphans", tg_id=1)

    await admin_module.list_orphans(callback, FakeState())

    edit.assert_not_awaited()
    callback.answer.assert_awaited_once()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_orphans_page_keeps_global_indices(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    orphans = [
        _wg_orphan(name=f"peer-{index}", client_id=f"peer-{index}")
        for index in range(PAGE_SIZE + 1)
    ]
    state = FakeState({ORPHANS_KEY: orphans})

    await admin_module.list_orphans_page(
        _callback(f"{ADMIN_ORPHANS_PREFIX}_1"), state
    )

    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert f"admin_orphan_{PAGE_SIZE}" in callbacks
    assert "admin_orphan_0" not in callbacks


# ---- Карточка и удаление бесхозного конфига ----

async def test_orphan_detail_shows_actions(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    state = FakeState({ORPHANS_KEY: [_wg_orphan()]})

    await admin_module.orphan_detail(_callback("admin_orphan_0"), state)

    text = edit.await_args.args[0]
    assert "Хитрый Барсук" in text
    assert "Peer ID" in text
    assert {"admin_orphan_link_0", "admin_orphan_del_0", "admin_orphans"} == (
        _callbacks(edit.await_args.kwargs["reply_markup"])
    )


async def test_orphan_detail_stale_index_alerts(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    callback = _callback("admin_orphan_3")

    await admin_module.orphan_detail(callback, FakeState())

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_orphan_delete_ask_names_external_service(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    state = FakeState({ORPHANS_KEY: [_proxy_orphan()]})

    await admin_module.orphan_delete_ask(_callback("admin_orphan_del_0"), state)

    text = edit.await_args.args[0]
    assert "Telemt" in text
    assert "admin_orphan_drop_0" in _callbacks(
        edit.await_args.kwargs["reply_markup"]
    )


async def test_orphan_delete_removes_wireguard_client(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    delete = mocker.patch(
        "services.bot.handlers.admin.WireGuardRepository.delete_external_client",
        AsyncMock(),
    )
    state = FakeState({ORPHANS_KEY: [_wg_orphan(), _proxy_orphan()]})
    callback = _callback("admin_orphan_drop_0")

    await admin_module.orphan_delete(callback, state)

    delete.assert_awaited_once()
    assert delete.await_args.args[1:] == ("1.1.1.1", "peer-1", "amneziawg3")
    data = await state.get_data()
    assert [item["kind"] for item in data[ORPHANS_KEY]] == ["proxy"]
    assert "Найдено: <b>1</b>" in edit.await_args.args[0]
    callback.answer.assert_awaited_once_with("✅ Конфиг удалён из сервиса")


async def test_orphan_delete_removes_telemt_user(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    delete = mocker.patch(
        "services.bot.handlers.admin.ProxyRepository.delete_external_user",
        AsyncMock(),
    )
    state = FakeState({ORPHANS_KEY: [_proxy_orphan()]})

    await admin_module.orphan_delete(_callback("admin_orphan_drop_0"), state)

    delete.assert_awaited_once_with("legacy")
    assert "Всё чисто" in edit.await_args.args[0]


async def test_orphan_delete_keeps_list_on_service_error(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch(
        "services.bot.handlers.admin.ProxyRepository.delete_external_user",
        AsyncMock(side_effect=RuntimeError("telemt down")),
    )
    state = FakeState({ORPHANS_KEY: [_proxy_orphan()]})
    callback = _callback("admin_orphan_drop_0")

    await admin_module.orphan_delete(callback, state)

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True
    assert len((await state.get_data())[ORPHANS_KEY]) == 1


# ---- Привязка бесхозного конфига к пользователю ----

async def test_orphan_attach_ask_waits_for_user(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    state = FakeState({ORPHANS_KEY: [_wg_orphan()]})
    callback = _callback("admin_orphan_link_0")

    await admin_module.orphan_attach_ask(callback, state)

    data = await state.get_data()
    assert state.state == AdminState.waiting_user
    assert data[ORPHAN_INDEX_KEY] == 0
    assert data["screen_chat_id"] == 1
    assert data["screen_message_id"] == 10
    assert "Привязка конфига" in edit.await_args.args[0]
    callback.answer.assert_awaited_once()


def _attach_message(text: str, tg_id: int = 424242) -> MagicMock:
    message = MagicMock()
    message.text = text
    message.from_user = MagicMock(id=tg_id)
    message.answer = AsyncMock()
    message.bot = MagicMock(edit_message_text=AsyncMock())
    return message


def _attach_state(orphan: dict, index: int = 0) -> FakeState:
    state = FakeState(
        {
            ORPHANS_KEY: [orphan],
            ORPHAN_INDEX_KEY: index,
            "screen_chat_id": 1,
            "screen_message_id": 10,
        }
    )
    state.state = AdminState.waiting_user
    return state


async def test_orphan_attach_creates_wireguard_service(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch(
        "services.bot.handlers.admin.UserRepository.get_by_telegram_id",
        AsyncMock(
            return_value=SimpleNamespace(id=3, username="vasya", telegram_id=12345)
        ),
    )
    attach = mocker.patch(
        "services.bot.handlers.admin.WireGuardRepository.attach_external_client",
        AsyncMock(return_value=SimpleNamespace(name="Хитрый Барсук")),
    )
    state = _attach_state(_wg_orphan())
    message = _attach_message("12345")

    await admin_module.orphan_attach(message, state)

    attach.assert_awaited_once()
    assert attach.await_args.args[1] == 3
    assert attach.await_args.kwargs["client_id"] == "peer-1"
    text = message.bot.edit_message_text.await_args.kwargs["text"]
    assert "привязан" in text
    assert "vasya" in text
    assert ".conf" in text
    assert state.state is None
    assert await state.get_data() == {}


async def test_orphan_attach_creates_proxy_service(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch(
        "services.bot.handlers.admin.UserRepository.get_by_username",
        AsyncMock(return_value=SimpleNamespace(id=4, username="petya")),
    )
    attach = mocker.patch(
        "services.bot.handlers.admin.ProxyRepository.attach_external_user",
        AsyncMock(return_value=SimpleNamespace(name="petya_proxy")),
    )
    state = _attach_state(_proxy_orphan())
    message = _attach_message("@petya")

    await admin_module.orphan_attach(message, state)

    attach.assert_awaited_once()
    assert attach.await_args.args[1] == 4
    assert attach.await_args.kwargs["username"] == "legacy"
    text = message.bot.edit_message_text.await_args.kwargs["text"]
    assert "petya_proxy" in text
    assert ".conf" not in text


async def test_orphan_attach_unknown_user_keeps_waiting(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch(
        "services.bot.handlers.admin.UserRepository.get_by_telegram_id",
        AsyncMock(return_value=None),
    )
    mocker.patch(
        "services.bot.handlers.admin.UserRepository.get_by_id",
        AsyncMock(return_value=None),
    )
    attach = mocker.patch(
        "services.bot.handlers.admin.WireGuardRepository.attach_external_client",
        AsyncMock(),
    )
    state = _attach_state(_wg_orphan())
    message = _attach_message("999")

    await admin_module.orphan_attach(message, state)

    attach.assert_not_awaited()
    assert "не найден" in message.answer.await_args.args[0]
    assert state.state == AdminState.waiting_user


async def test_orphan_attach_reports_repository_error(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch(
        "services.bot.handlers.admin.UserRepository.get_by_username",
        AsyncMock(return_value=SimpleNamespace(id=4, username="petya")),
    )
    mocker.patch(
        "services.bot.handlers.admin.ProxyRepository.attach_external_user",
        AsyncMock(side_effect=ValueError("У пользователя уже есть прокси")),
    )
    state = _attach_state(_proxy_orphan())
    message = _attach_message("petya")

    await admin_module.orphan_attach(message, state)

    assert "уже есть прокси" in message.answer.await_args.args[0]
    message.bot.edit_message_text.assert_not_awaited()


async def test_orphan_attach_denied_for_regular_user(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    attach = mocker.patch(
        "services.bot.handlers.admin.WireGuardRepository.attach_external_client",
        AsyncMock(),
    )
    state = _attach_state(_wg_orphan())
    message = _attach_message("12345", tg_id=1)

    await admin_module.orphan_attach(message, state)

    attach.assert_not_awaited()
    message.answer.assert_not_awaited()
    assert state.state is None
