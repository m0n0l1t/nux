from . import (
    admin,
    balance,
    cancel,
    chat_member,
    donations,
    feedback,
    instructions,
    invites,
    menu,
    remnawave,
    services,
    start,
)


def register_all_handlers(dp):
    dp.include_router(start.router)
    dp.include_router(menu.router)
    dp.include_router(balance.router)
    dp.include_router(donations.router)
    dp.include_router(services.router)
    dp.include_router(remnawave.router)
    dp.include_router(instructions.router)
    dp.include_router(invites.router)
    dp.include_router(cancel.router)
    dp.include_router(feedback.router)
    dp.include_router(admin.router)
    dp.include_router(chat_member.router)