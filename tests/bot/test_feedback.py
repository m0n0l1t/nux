"""Тесты предложений по улучшению сервиса: ввод в боте и админский раздел."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.exceptions import TelegramAPIError
from aiogram.types import Chat, InlineKeyboardMarkup, Message

from services.bot.handlers import admin as admin_module
from services.bot.handlers import feedback as feedback_module
from services.bot.handlers.admin import ADMIN_FEEDBACK_PREFIX
from services.bot.states import FeedbackState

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


def _callback(data: str = "feedback", tg_id: int = 42) -> MagicMock:
    callback = MagicMock()
    callback.message = Message.model_construct(
        message_id=10, chat=Chat.model_construct(id=1)
    )
    callback.from_user = MagicMock(id=tg_id)
    callback.answer = AsyncMock()
    callback.data = data
    return callback


def _message(text: str, tg_id: int = 42) -> MagicMock:
    """Сообщение пользователя с текстом идеи."""
    message = MagicMock()
    message.text = text
    message.from_user = MagicMock(id=tg_id, username="tester", full_name="Test User")
    message.answer = AsyncMock()
    message.bot = MagicMock()
    message.bot.send_message = AsyncMock()
    return message


def _feedback(feedback_id: int, **kwargs) -> SimpleNamespace:
    base = {
        "id": feedback_id,
        "user_id": 1,
        "message": f"идея {feedback_id}",
        "status": "new",
        "created_at": datetime(2026, 1, 1, 12, 0),
        "user": SimpleNamespace(id=1, username="owner", telegram_id=42),
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


# ---- Ввод предложения ----

async def test_start_feedback_requires_auth(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        feedback_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        feedback_module.UserRepository, "get_by_telegram_id", AsyncMock(return_value=None)
    )
    state = FakeState()
    callback = _callback()

    await feedback_module.start_feedback(callback, state)

    edit.assert_not_awaited()
    assert state.state is None
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_start_feedback_shows_prompt_and_waits_for_text(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        feedback_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        feedback_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    state = FakeState()
    callback = _callback()

    await feedback_module.start_feedback(callback, state)

    assert state.state == FeedbackState.waiting_text
    # Сообщение-экран запомнено, чтобы вернуть в него главное меню
    assert state.data["screen_message_id"] == 10
    text = edit.await_args.args[0]
    assert "Предложить идею" in text
    assert "back_to_menu" in _callbacks(edit.await_args.kwargs["reply_markup"])
    callback.answer.assert_awaited_once()


async def test_cmd_feedback_sends_prompt(mocker):
    mocker.patch.object(
        feedback_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        feedback_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    message = _message("/feedback")
    message.answer.return_value = Message.model_construct(
        message_id=11, chat=Chat.model_construct(id=1)
    )
    state = FakeState()

    await feedback_module.cmd_feedback(message, state)

    message.answer.assert_awaited_once()
    assert state.state == FeedbackState.waiting_text
    assert state.data["screen_message_id"] == 11


async def test_save_feedback_rejects_short_text(mocker):
    create = mocker.patch.object(
        feedback_module.FeedbackRepository, "create", AsyncMock()
    )
    message = _message("ок")
    state = FakeState()

    await feedback_module.save_feedback(message, state)

    create.assert_not_awaited()
    assert "Слишком коротко" in message.answer.await_args.args[0]
    # Сценарий не сбрасывается — можно дописать и прислать снова
    assert state.state is None


async def test_save_feedback_rejects_long_text(mocker):
    create = mocker.patch.object(
        feedback_module.FeedbackRepository, "create", AsyncMock()
    )
    message = _message("а" * (feedback_module.MAX_TEXT_LENGTH + 1))

    await feedback_module.save_feedback(message, FakeState())

    create.assert_not_awaited()
    assert "Слишком длинно" in message.answer.await_args.args[0]


async def test_save_feedback_stores_and_notifies_admin(mocker):
    mocker.patch.object(feedback_module, "ADMIN_TG", ADMIN_TG)
    mocker.patch.object(
        feedback_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        feedback_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    create = mocker.patch.object(
        feedback_module.FeedbackRepository,
        "create",
        AsyncMock(return_value=SimpleNamespace(id=5, message="Добавьте тёмную тему")),
    )
    message = _message("Добавьте тёмную тему")
    state = FakeState()

    await feedback_module.save_feedback(message, state)

    create.assert_awaited_once()
    assert create.await_args.args[1:] == (1, "Добавьте тёмную тему")
    message.bot.send_message.assert_awaited_once()
    chat_id = message.bot.send_message.await_args.args[0]
    assert chat_id == int(ADMIN_TG)
    admin_text = message.bot.send_message.await_args.args[1]
    assert "Новое предложение #5" in admin_text
    assert "Добавьте тёмную тему" in admin_text
    # Меню вернулось в сообщение-экран (его нет в данных → новое сообщение)
    assert "Спасибо" in message.answer.await_args.args[0]
    assert state.state is None


async def test_save_feedback_skips_admin_self_notification(mocker):
    mocker.patch.object(feedback_module, "ADMIN_TG", ADMIN_TG)
    mocker.patch.object(
        feedback_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        feedback_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        feedback_module.FeedbackRepository,
        "create",
        AsyncMock(return_value=SimpleNamespace(id=5, message="Идея админа")),
    )
    message = _message("Идея админа", tg_id=int(ADMIN_TG))

    await feedback_module.save_feedback(message, FakeState())

    message.bot.send_message.assert_not_awaited()
    assert "Спасибо" in message.answer.await_args.args[0]


async def test_save_feedback_survives_notification_failure(mocker):
    mocker.patch.object(feedback_module, "ADMIN_TG", ADMIN_TG)
    mocker.patch.object(
        feedback_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        feedback_module.UserRepository,
        "get_by_telegram_id",
        AsyncMock(return_value=MagicMock(id=1)),
    )
    mocker.patch.object(
        feedback_module.FeedbackRepository,
        "create",
        AsyncMock(return_value=SimpleNamespace(id=5, message="Идея")),
    )
    message = _message("Очень нужная идея")
    message.bot.send_message = AsyncMock(
        side_effect=TelegramAPIError(method=MagicMock(), message="bot blocked")
    )
    state = FakeState()

    await feedback_module.save_feedback(message, state)

    # Идея сохранена, пользователь получил подтверждение, сценарий закрыт
    assert "Спасибо" in message.answer.await_args.args[0]
    assert state.state is None


# ---- Админский раздел «💡 Идеи» ----

def test_admin_menu_keyboard_has_feedback_section():
    assert "admin_feedback" in _callbacks(admin_module.get_admin_menu_kb())


async def test_admin_feedback_denied_for_regular_user(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    mocker.patch.object(Message, "edit_text", AsyncMock())
    list_recent = mocker.patch.object(
        admin_module.FeedbackRepository, "list_recent", AsyncMock(return_value=[])
    )
    callback = _callback("admin_feedback", tg_id=1)

    assert await admin_module._render_admin_feedback(callback, 0) is False

    list_recent.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_admin_feedback_lists_items_with_pagination(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.FeedbackRepository,
        "list_recent",
        AsyncMock(return_value=[_feedback(i) for i in range(1, 8)]),
    )

    assert await admin_module._render_admin_feedback(
        _callback("admin_feedback", tg_id=int(ADMIN_TG)), 0
    )

    text = edit.await_args.args[0]
    assert "Всего: <b>7</b>" in text
    assert "Новых: <b>7</b>" in text
    callbacks = _callbacks(edit.await_args.kwargs["reply_markup"])
    assert f"{ADMIN_FEEDBACK_PREFIX}_1" in callbacks
    assert "admin_feedback_item_1" in callbacks


async def test_admin_feedback_empty_state_has_back_button(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.FeedbackRepository, "list_recent", AsyncMock(return_value=[])
    )

    await admin_module._render_admin_feedback(
        _callback("admin_feedback", tg_id=int(ADMIN_TG)), 0
    )

    assert "Предложений пока нет" in edit.await_args.args[0]
    assert "admin_panel" in _callbacks(edit.await_args.kwargs["reply_markup"])


async def test_admin_feedback_card_shows_text_and_done_button(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.FeedbackRepository,
        "get_by_id_with_user",
        AsyncMock(return_value=_feedback(5, message="Добавьте тёмную тему")),
    )

    assert await admin_module._render_admin_feedback_card(
        _callback("admin_feedback_item_5", tg_id=int(ADMIN_TG)), 5
    )

    text = edit.await_args.args[0]
    assert "Добавьте тёмную тему" in text
    assert "@owner" in text
    assert "admin_feedback_done_5" in _callbacks(edit.await_args.kwargs["reply_markup"])


async def test_admin_feedback_card_missing_item_alerts(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mocker.patch.object(
        admin_module.FeedbackRepository,
        "get_by_id_with_user",
        AsyncMock(return_value=None),
    )
    callback = _callback("admin_feedback_item_9", tg_id=int(ADMIN_TG))

    assert await admin_module._render_admin_feedback_card(callback, 9) is False

    edit.assert_not_awaited()
    assert callback.answer.await_args.kwargs["show_alert"] is True


async def test_admin_feedback_done_marks_processed(mocker):
    mocker.patch("core.config.ADMIN_TG", ADMIN_TG)
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    mocker.patch.object(
        admin_module, "get_db_session", return_value=_async_ctx(AsyncMock())
    )
    mark = mocker.patch.object(
        admin_module.FeedbackRepository,
        "mark_processed",
        AsyncMock(return_value=_feedback(5, status="processed")),
    )
    mocker.patch.object(
        admin_module.FeedbackRepository,
        "get_by_id_with_user",
        AsyncMock(return_value=_feedback(5, status="processed")),
    )
    callback = _callback("admin_feedback_done_5", tg_id=int(ADMIN_TG))

    await admin_module.admin_feedback_done(callback)

    mark.assert_awaited_once()
    assert mark.await_args.args[1] == 5
    assert "Обработано" in edit.await_args.args[0]
    # У обработанной идеи кнопки повтора нет
    assert "admin_feedback_done_5" not in _callbacks(
        edit.await_args.kwargs["reply_markup"]
    )
    callback.answer.assert_awaited_once_with("✅ Отмечено обработанным")
