"""Общие фикстуры для тестов.

Тесты полностью изолированы от внешнего мира:
* все обращения к Amnesia (WireGuard API) замоканы;
* Telegram-бот при импорте приложения не запускается;
* БД заменяется мок-сессией через dependency override;
* текущий пользователь подменяется фейковым объектом.
"""

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Переменные окружения выставляем ДО импорта приложения: часть модулей
# падает на импорте, если они не заданы (services/bot/config.py, routers/admin.py).
os.environ["BOT_TOKEN"] = "test-bot-token"
os.environ["ADMIN_UUID"] = "test-admin-uuid"
os.environ["LOCAL_MODE"] = "0"  # тесты не должны зависеть от локального SQLite
os.environ.setdefault("POSTGRES_USER", "test")
os.environ.setdefault("POSTGRES_PASSWORD", "test")
os.environ.setdefault("POSTGRES_DB", "test")
# Подмена хоста в конфигах по умолчанию выключена — тесты не зависят от .env
os.environ.setdefault("WG_CONFIG_ENDPOINT_HOST", "")
# Свой файл лога: прогон тестов не должен засорять боевой bot.log
os.environ.setdefault(
    "LOG_FILE", os.path.join(tempfile.gettempdir(), "nux-tests.log")
)

from httpx import ASGITransport, AsyncClient

from core.auth import get_current_user
from db.database import get_db
from main import app


@pytest.fixture(autouse=True, scope="session")
def project_cwd():
    """Приложение использует относительные пути (static/, templates/)."""
    old_cwd = os.getcwd()
    os.chdir(PROJECT_ROOT)
    yield
    os.chdir(old_cwd)


def _async_context_mock(**methods) -> MagicMock:
    """Мок клиента, который можно использовать в `async with`."""
    client = MagicMock()
    for name, value in methods.items():
        setattr(client, name, AsyncMock(return_value=value))
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


@pytest.fixture(autouse=True)
def mock_external_clients(mocker):
    """Страховка: ни один тест не должен ходить в реальные API."""
    amnesia = _async_context_mock(create_client=None, delete_client=None)

    mocker.patch("db.repositories.wg.AmnesiaAdminClient", return_value=amnesia)
    return {"amnesia": amnesia}


@pytest.fixture
def fake_user():
    return SimpleNamespace(
        id=1,
        username="tester",
        is_active=True,
        balance_stars=10.0,
        telegram_id=None,
        invite_code_used="SOME-CODE",
        invite_quota=5,
    )


@pytest.fixture
def telegram_admin(fake_user, mocker):
    """Делает текущего пользователя админом сайта.

    Админ на сайте — это тот, чей Telegram привязан к `ADMIN_TG`.
    """
    fake_user.telegram_id = 500500
    mocker.patch("core.config.ADMIN_TG", "500500")
    return fake_user


@pytest.fixture
def db_session():
    """Мок AsyncSession: commit/execute и т.п. — awaitable."""
    session = AsyncMock()
    # `execute` в реальном коде возвращает Result, а не ещё одну корутину.
    session.execute.return_value = MagicMock()
    return session


@pytest.fixture
async def client(fake_user, db_session):
    """HTTP-клиент к приложению с подменёнными БД и текущим пользователем.

    Заголовок `Authorization` обязателен: анонимные запросы к API приложение
    маскирует под 404 (см. `AnonymousMaskMiddleware` в main.py), а тесты
    проверяют именно обработчики, а не маску.
    """

    async def _override_get_db():
        yield db_session

    async def _override_get_current_user():
        return fake_user

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_get_current_user

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": "Bearer test-token"},
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
async def guest_client(db_session):
    """Клиент без авторизации — как случайный посетитель сайта."""

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
def admin_headers():
    return {"X-Admin-UUID": os.environ["ADMIN_UUID"]}
