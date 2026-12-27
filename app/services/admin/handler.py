from html import escape

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import IS_MEMBER, IS_NOT_MEMBER, ChatMemberUpdatedFilter, Command
from aiogram.types import ChatMemberUpdated, Message

from app.db.repositories import chats as chats_repo
from app.db.repositories import settings as settings_repo
from app.db.repositories import users as users_repo
from app.db.repositories.locales import delivery_locale, user_locale
from app.i18n import tr
from app.services.access import AccessPolicy

router = Router()



# ──────────────────── Auto-registration on bot added to chat ────────────────────

@router.my_chat_member(ChatMemberUpdatedFilter(IS_NOT_MEMBER >> IS_MEMBER))
async def on_bot_added(event: ChatMemberUpdated, bot: Bot):
    chat_id = event.chat.id
    adder_id = event.from_user.id

    if event.chat.type not in ("group", "supergroup"):
        return
    await chats_repo.get_or_create_chat(chat_id, event.chat.title)
    await chats_repo.set_chat_active(chat_id, True)
    await users_repo.get_or_create_user(
        adder_id, chat_id, event.from_user.username, event.from_user.first_name,
        last_name=event.from_user.last_name,
        language_code=event.from_user.language_code,
        is_premium=bool(event.from_user.is_premium),
    )
    try:
        admins = await bot.get_chat_administrators(chat_id)
    except TelegramAPIError:
        admins = []
    creator = next((member.user for member in admins if member.status == "creator"), None)
    if creator:
        await users_repo.get_or_create_user(creator.id, chat_id, creator.username, creator.first_name,
                                            language_code=getattr(creator, "language_code", None))
        code = getattr(creator, "language_code", None)
        if creator.id == adder_id:
            code = event.from_user.language_code or code
        if code:
            await user_locale(creator.id, code, remember=True)
        await users_repo.assign_owner(chat_id, creator.id)

    try:
        await bot.send_message(chat_id, tr(
            "admin.welcome_message",
            locale=await delivery_locale(chat_id),
        ), parse_mode="HTML")
    except Exception:
        pass


@router.my_chat_member(ChatMemberUpdatedFilter(IS_MEMBER >> IS_NOT_MEMBER))
async def on_bot_removed(event: ChatMemberUpdated):
    await chats_repo.set_chat_active(event.chat.id, False)


# ──────────────────── Transfer ownership ────────────────────

@router.message(Command("transfer_owner"))
async def cmd_transfer_owner(message: Message, access: AccessPolicy):
    if message.from_user is None:
        return
    chat_id = message.chat.id
    user_id = message.from_user.id

    if not await access.can_manage_chat(user_id, chat_id):
        await message.answer(tr("admin.cmd_transfer_owner"))
        return

    if not message.reply_to_message or not message.reply_to_message.from_user:
        await message.answer(tr("admin.cmd_transfer_owner_2"))
        return

    new_owner = message.reply_to_message.from_user
    if new_owner.is_bot or message.reply_to_message.sender_chat:
        await message.answer(tr("admin.cmd_transfer_owner_3"))
        return
    await users_repo.get_or_create_user(
        new_owner.id, chat_id, new_owner.username, new_owner.first_name,
        last_name=new_owner.last_name,
        language_code=new_owner.language_code,
        is_premium=bool(new_owner.is_premium),
    )
    if not await users_repo.assign_owner(
        chat_id, new_owner.id, actor_id=user_id, override=access.is_superadmin(user_id),
    ):
        await message.answer(tr("admin.cmd_transfer_owner_4"))
        return
    await message.answer(tr("admin.cmd_transfer_owner_5", new_owner=escape(new_owner.first_name)))


# ──────────────────── SUPERADMIN commands ────────────────────

@router.message(Command("admin_stats"))
async def cmd_admin_stats(message: Message, access: AccessPolicy):
    if message.from_user is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return

    chat_count = await chats_repo.get_chat_count()
    user_count = await users_repo.get_user_count()

    await message.answer(
        tr(
            "admin.cmd_admin_stats",
            total_chats=chat_count['total'],
            active_chats=chat_count['active'],
            user_count=user_count,
        ),
        parse_mode="HTML",
    )


@router.message(Command("admin_broadcast"))
async def cmd_admin_broadcast(message: Message, bot: Bot, access: AccessPolicy):
    if message.from_user is None or message.text is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return

    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(tr("admin.cmd_admin_broadcast"))
        return

    text = args[1]
    chats = await chats_repo.get_all_active_chats()
    sent = 0
    failed = 0

    for chat in chats:
        try:
            await bot.send_message(chat["chat_id"], tr(
                "admin.cmd_admin_broadcast_2",
                text=text,
                locale=await delivery_locale(chat["chat_id"]),
            ), parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1

    await message.answer(tr("admin.cmd_admin_broadcast_3", sent=sent, failed=failed))


@router.message(Command("admin_ban"))
async def cmd_admin_ban(message: Message, access: AccessPolicy):
    if message.from_user is None or message.text is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2:
        await message.answer(tr("admin.cmd_admin_ban"))
        return

    try:
        target_chat_id = int(args[1])
    except ValueError:
        await message.answer(tr("admin.cmd_admin_ban_2"))
        return

    await chats_repo.set_chat_banned(target_chat_id, True)
    await message.answer(tr("admin.cmd_admin_ban_3", target_chat_id=target_chat_id))


@router.message(Command("admin_unban"))
async def cmd_admin_unban(message: Message, access: AccessPolicy):
    if message.from_user is None or message.text is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2:
        await message.answer(tr("admin.cmd_admin_unban"))
        return

    try:
        target_chat_id = int(args[1])
    except ValueError:
        await message.answer(tr("admin.cmd_admin_ban_2"))
        return

    await chats_repo.set_chat_banned(target_chat_id, False)
    await message.answer(tr("admin.cmd_admin_unban_2", target_chat_id=target_chat_id))


@router.message(Command("admin_chat"))
async def cmd_admin_chat(message: Message, access: AccessPolicy):
    if message.from_user is None or message.text is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2:
        await message.answer(tr("admin.cmd_admin_chat"))
        return

    try:
        target_chat_id = int(args[1])
    except ValueError:
        await message.answer(tr("admin.cmd_admin_ban_2"))
        return

    chat = await chats_repo.get_chat_summary(target_chat_id)
    if not chat:
        await message.answer(tr("admin.cmd_admin_chat_2"))
        return

    settings = await settings_repo.get_settings(target_chat_id)

    text = (
        tr(
            "admin.cmd_admin_chat_3",
            title=escape(chat.get('title') or 'N/A'),
            target_chat_id=target_chat_id,
            active=tr("core.yes") if chat.get('is_active') else tr("core.no"),
            banned=tr("core.yes") if chat.get('is_banned') else tr("core.no"),
            user_count=chat['user_count'],
            weather=tr("core.yes") if settings.get('weather_enabled') else tr("core.no"),
            games=tr("core.yes") if settings.get('games_enabled') else tr("core.no"),
        )
    )
    await message.answer(text, parse_mode="HTML")
