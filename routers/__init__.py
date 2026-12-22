from .admin import router as admin_router
from .auth import router as auth_router
from .billing import router as billing_router
from .cabinet import router as cabinet_router
from .donations import router as donations_router
from .invites import router as invites_router
from .notifications import router as notifications_router
from .oauth import router as oauth_router
from .remnawave import router as remnawave_router
from .telegram import router as telegram_router
from .wireguard import router as wireguard_router

__all__ = [
    "admin_router",
    "auth_router",
    "billing_router",
    "cabinet_router",
    "donations_router",
    "invites_router",
    "notifications_router",
    "oauth_router",
    "remnawave_router",
    "telegram_router",
    "wireguard_router",
]
