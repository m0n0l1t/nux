from aiogram.fsm.state import State, StatesGroup


class AuthState(StatesGroup):
    waiting_for_invite_code = State()
    waiting_for_username = State()
    waiting_for_password = State()

class ConnectState(StatesGroup):
    waiting_for_code = State()

class FeedbackState(StatesGroup):
    # Ввод текста предложения по улучшению сервиса
    waiting_text = State()

class AdminState(StatesGroup):
    # Ввод пользователя, к которому привязывают бесхозный конфиг
    waiting_user = State()