"""Тесты навигации бота: одно сообщение-экран и пагинация списков."""

from unittest.mock import AsyncMock, MagicMock

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, Message

from services.bot.utils import navigation


def _callback(message) -> MagicMock:
    callback = MagicMock()
    callback.message = message
    callback.data = "some_action"
    callback.from_user = MagicMock(id=1)
    callback.answer = AsyncMock()
    return callback


def _message() -> Message:
    """Реальный Message без похода в Telegram (поля не валидируются)."""
    return Message.model_construct(message_id=10)


# ---- paginate ----

def test_paginate_returns_first_page():
    items, page, total = navigation.paginate(list(range(12)), 0, per_page=5)

    assert items == [0, 1, 2, 3, 4]
    assert page == 0
    assert total == 3


def test_paginate_last_page_is_partial():
    items, page, total = navigation.paginate(list(range(12)), 2, per_page=5)

    assert items == [10, 11]
    assert page == 2
    assert total == 3


def test_paginate_clamps_out_of_range_page():
    items, page, total = navigation.paginate(list(range(5)), 9, per_page=5)

    assert items == [0, 1, 2, 3, 4]
    assert page == 0
    assert total == 1


def test_paginate_empty_list_has_single_page():
    items, page, total = navigation.paginate([], 3)

    assert items == []
    assert page == 0
    assert total == 1


# ---- page_from_callback ----

def test_page_from_callback_extracts_number():
    assert navigation.page_from_callback("my_services_page_2") == 2


def test_page_from_callback_defaults_to_zero():
    assert navigation.page_from_callback("my_services") == 0
    assert navigation.page_from_callback("") == 0


# ---- pagination_row ----

def _callbacks(markup_rows) -> list[str]:
    return [button.callback_data for button in markup_rows if button.callback_data]


def test_pagination_row_hidden_for_single_page():
    assert navigation.pagination_row("list", 0, 1) == []


def test_pagination_row_middle_page_has_both_arrows():
    row = navigation.pagination_row("list", 1, 3)

    assert _callbacks(row) == ["list_0", "noop", "list_2"]


def test_pagination_row_first_page_has_no_prev():
    row = navigation.pagination_row("list", 0, 3)

    assert _callbacks(row) == ["noop", "list_1"]


def test_pagination_row_last_page_has_no_next():
    row = navigation.pagination_row("list", 2, 3)

    assert _callbacks(row) == ["list_1", "noop"]


# ---- show_screen ----

async def test_show_screen_edits_existing_message(mocker):
    edit = mocker.patch.object(Message, "edit_text", AsyncMock())
    answer = mocker.patch.object(Message, "answer", AsyncMock())
    message = _message()
    markup = InlineKeyboardMarkup(inline_keyboard=[])

    result = await navigation.show_screen(_callback(message), "Текст", markup)

    assert result is True
    edit.assert_awaited_once()
    answer.assert_not_awaited()


async def test_show_screen_ignores_not_modified_error(mocker):
    mocker.patch.object(
        Message,
        "edit_text",
        AsyncMock(
            side_effect=TelegramBadRequest(
                method=MagicMock(), message="Bad Request: message is not modified"
            )
        ),
    )
    answer = mocker.patch.object(Message, "answer", AsyncMock())

    result = await navigation.show_screen(_callback(_message()), "Текст")

    assert result is True
    answer.assert_not_awaited()


async def test_show_screen_falls_back_to_new_message(mocker):
    mocker.patch.object(
        Message,
        "edit_text",
        AsyncMock(
            side_effect=TelegramBadRequest(
                method=MagicMock(), message="Bad Request: message can't be edited"
            )
        ),
    )
    answer = mocker.patch.object(Message, "answer", AsyncMock())

    result = await navigation.show_screen(_callback(_message()), "Текст")

    assert result is False
    answer.assert_awaited_once()


async def test_show_screen_answers_when_message_is_inaccessible():
    callback = _callback(MagicMock(spec=[]))

    result = await navigation.show_screen(callback, "Текст")

    assert result is False
    callback.answer.assert_awaited_once()


# ---- remember_screen / show_saved_screen ----

async def test_remember_screen_stores_message_ids():
    state = MagicMock()
    state.update_data = AsyncMock()
    message = MagicMock()
    message.chat.id = 555
    message.message_id = 777

    await navigation.remember_screen(state, message)

    state.update_data.assert_awaited_once_with(
        {
            navigation.SCREEN_CHAT_ID_KEY: 555,
            navigation.SCREEN_MESSAGE_ID_KEY: 777,
        }
    )


async def test_show_saved_screen_edits_stored_message():
    state = MagicMock()
    state.get_data = AsyncMock(
        return_value={
            navigation.SCREEN_CHAT_ID_KEY: 555,
            navigation.SCREEN_MESSAGE_ID_KEY: 777,
        }
    )
    bot = MagicMock()
    bot.edit_message_text = AsyncMock()

    result = await navigation.show_saved_screen(state, bot, "Готово ✅")

    assert result is True
    bot.edit_message_text.assert_awaited_once()
    assert bot.edit_message_text.await_args.kwargs["message_id"] == 777


async def test_show_saved_screen_uses_fallback_without_stored_message():
    state = MagicMock()
    state.get_data = AsyncMock(return_value={})
    fallback = MagicMock()
    fallback.answer = AsyncMock()

    result = await navigation.show_saved_screen(
        state, MagicMock(), "Готово ✅", fallback=fallback
    )

    assert result is False
    fallback.answer.assert_awaited_once()
