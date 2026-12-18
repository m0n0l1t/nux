"""Тесты FSM-состояний бота."""

from services.bot.states import AuthState, ConnectState, CreateWGState


def test_auth_state_fields():
    assert AuthState.waiting_for_invite_code.state
    assert AuthState.waiting_for_username.state
    assert AuthState.waiting_for_password.state


def test_create_wg_state_fields():
    assert CreateWGState.waiting_for_name.state


def test_connect_state_fields():
    assert ConnectState.waiting_for_code.state


def test_state_names_are_prefixed_with_group():
    auth_name = AuthState.waiting_for_invite_code.state
    wg_name = CreateWGState.waiting_for_name.state

    assert auth_name is not None and auth_name.startswith("AuthState:")
    assert wg_name is not None and wg_name.startswith("CreateWGState:")
