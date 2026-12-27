"""Permissions shared by commands, callbacks and multi-step forms."""
from dataclasses import dataclass
from typing import Protocol


class RoleReader(Protocol):
    async def get_user_role(self, user_id: int, chat_id: int) -> str: ...


class ChatRef(Protocol):
    @property
    def id(self) -> int: ...

    @property
    def type(self) -> str: ...


@dataclass(frozen=True)
class AccessPolicy:
    superadmin_id: int
    roles: RoleReader

    def is_superadmin(self, user_id: int) -> bool:
        return self.superadmin_id > 0 and user_id == self.superadmin_id

    async def owns_group(self, user_id: int, chat_id: int) -> bool:
        return chat_id < 0 and await self.roles.get_user_role(user_id, chat_id) == "owner"

    async def can_manage_chat(self, user_id: int, chat_id: int) -> bool:
        # Never cache ownership across updates: it may change during a form.
        if self.is_superadmin(user_id):
            return True
        return await self.roles.get_user_role(user_id, chat_id) == "owner"

    def can_review_feedback(self, user_id: int, chat: ChatRef | None) -> bool:
        return self.is_private_superadmin(user_id, chat)

    def is_private_superadmin(self, user_id: int, chat: ChatRef | None) -> bool:
        return (
            self.is_superadmin(user_id)
            and chat is not None
            and chat.type == "private"
            and chat.id == user_id
        )
