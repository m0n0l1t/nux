import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Invite


class InviteRepository:
    @staticmethod
    async def create(
        db: AsyncSession,
        creator_id: int,
        expires_at: datetime | None = None
    ) -> Invite:
        code = str(uuid.uuid4())
        invite = Invite(code=code, creator_user_id=creator_id, expires_at=expires_at)
        db.add(invite)
        await db.commit()
        await db.refresh(invite)
        return invite

    @staticmethod
    async def get_by_code(db: AsyncSession, code: str) -> Invite | None:
        result = await db.execute(select(Invite).where(Invite.code == code))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_creator(db: AsyncSession, creator_id: int) -> list[Invite]:
        """Инвайты пользователя, свежие — первыми (общий порядок для бота и сайта)."""
        result = await db.execute(
            select(Invite)
            .where(Invite.creator_user_id == creator_id)
            .order_by(Invite.created_at.desc())
        )
        return list(result.scalars().all())

    @staticmethod
    def is_available(invite: Invite) -> bool:
        """Инвайт ещё можно отдать другу: он не использован и не истёк.

        Использованная ссылка мертва (один инвайт = один пользователь), а
        просроченная даст другу ошибку при регистрации — обе не показываем
        и не занимают лимит.
        """
        if invite.used_by_user_id is not None:
            return False
        return invite.expires_at is None or invite.expires_at > datetime.now()

    @staticmethod
    async def use_invite(db: AsyncSession, code: str, user_id: int) -> bool:
        invite = await InviteRepository.get_by_code(db, code)
        if not invite or invite.used_by_user_id or (invite.expires_at and invite.expires_at < datetime.now()):
            return False
        invite.used_by_user_id = user_id
        invite.used_at = datetime.now()
        await db.commit()
        return True
