import os

from dotenv import load_dotenv

load_dotenv()

_bot_token = os.getenv("BOT_TOKEN")
if not _bot_token:
    raise ValueError("BOT_TOKEN not set in .env")
BOT_TOKEN: str = _bot_token