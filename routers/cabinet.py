"""Скрытый кабинет.

Разметка и скрипт кабинета лежат в `webapp/` — вне публичного `/static`.
Их отдаёт только авторизованный пользователь: анонимный запрос получает 404,
поэтому из лендинга (и его исходников) нельзя узнать, что за ним скрыто.
"""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from core.auth import get_current_user, is_site_admin
from core.schemas import CabinetBundleResponse
from db.models import User

router = APIRouter(tags=["Cabinet"])

# Файлы кабинета: сервер читает их на каждый запрос, чтобы правка не требовала
# перезапуска (и чтобы кабинет нельзя было получить по прямому URL).
_WEBAPP_DIR = Path(__file__).resolve().parent.parent / "webapp"


@router.get("/app", response_model=CabinetBundleResponse, include_in_schema=False)
async def get_cabinet(
    current_user: Annotated[User, Depends(get_current_user)],
    response: Response,
):
    """Кабинет одним ответом: разметка и скрипт для текущего пользователя."""
    html = (_WEBAPP_DIR / "app.html").read_text(encoding="utf-8")
    js = (_WEBAPP_DIR / "app.js").read_text(encoding="utf-8")

    # Содержимое кабинета не должно оседать в кешах и истории
    response.headers["Cache-Control"] = "no-store"

    is_admin = is_site_admin(current_user)

    # Кнопку «⚙️ Админка» раскрываем на сервере: так её вид не зависит от
    # того, какая версия `landing.js` (там тоже есть переключение) осела
    # в кеше браузера.
    if is_admin:
        html = html.replace(
            'id="adminPanelBtn" class="btn-small hidden"',
            'id="adminPanelBtn" class="btn-small"',
        )

    return CabinetBundleResponse(
        html=html,
        js=js,
        username=current_user.username or "",
        is_admin=is_admin,
    )
