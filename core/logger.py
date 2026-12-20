import io
import logging
import os
import sys
from typing import cast

# Файл лога: по умолчанию `bot.log` рядом с рабочим каталогом. Отдельный путь
# нужен тестам и локальным прогонам, чтобы не засорять боевой лог.
LOG_FILE = os.getenv("LOG_FILE", "bot.log")


def setup_logging():
    # Принудительно устанавливаем UTF-8 для вывода
    if sys.platform == 'win32':
        # Для Windows используем UTF-8
        cast(io.TextIOWrapper, sys.stdout).reconfigure(encoding='utf-8')
        cast(io.TextIOWrapper, sys.stderr).reconfigure(encoding='utf-8')

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(LOG_FILE, encoding='utf-8'),  # Явно указываем UTF-8
            logging.StreamHandler(sys.stdout)  # Используем stdout с UTF-8
        ]
    )
    return logging.getLogger("nux_bot")
# ОДИН ГЛОБАЛЬНЫЙ ЛОГГЕР
logger = setup_logging()