"""Локальный запуск Nux на SQLite.

Данные пишутся в `data/nux_local.db` (путь можно задать через `LOCAL_DB_PATH`).
Внешние сервисы — Amnesia и Remnawave — остаются боевыми: ключи берутся из
`.env.local` (серверное окружение — `.env.server`), поэтому локально можно
проверять реальные сценарии выдачи и удаления.

Telegram-бот в локальном режиме запускается на отдельном тестовом боте:
задайте `BOT_TOKEN_LOCAL` (и `BOT_USERNAME_LOCAL` — username для deep-link).
Без тестового токена бот отключён; боевой `BOT_TOKEN` локально не
используется, чтобы второй polling не конфликтовал с продакшеном.

Запуск:

    python run_local.py

Порт и хост по умолчанию — 127.0.0.1:8000, переопределяются `LOCAL_PORT`
и `LOCAL_HOST`.
"""

import os

import uvicorn

# Должно быть выставлено до импорта приложения: core.config читает env при импорте.
os.environ.setdefault("LOCAL_MODE", "1")


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=os.getenv("LOCAL_HOST", "127.0.0.1"),
        port=int(os.getenv("LOCAL_PORT", "8000")),
        reload=True,
    )
