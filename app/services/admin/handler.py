from aiogram import Router, Bot
from aiogram.exceptions import TelegramAPIError
from html import escape
from aiogram.filters import Command
from aiogram.types import Message, ChatMemberUpdated
from aiogram.filters import ChatMemberUpdatedFilter, IS_NOT_MEMBER, IS_MEMBER

from app.services.access import AccessPolicy
from app.db.repositories import chats as chats_repo
from app.db.repositories import settings as settings_repo
from app.db.repositories import users as users_repo
from app.bot.keyboards.reply import kb_start

router = Router()

WELCOME_MESSAGE = (
    "🤖 <b>Family Chat Bot добавлен!</b>\n\n"
    "Привет! Я семейный бот с играми, напоминаниями и многим другим.\n\n"
    "<b>Что я умею:</b>\n"
    "🎮 Мини-игры: кактус, кот, дуэли, рулетка\n"
    "📅 Напоминания\n"
    "⛅ Утренняя погода\n"
    "💬 Цитаты и шутки\n"
    "🎂 Дни рождения\n"
    "🏆 Ежемесячные награды\n\n"
    "❗ <b>Важно:</b> для мута в играх выдайте боту права администратора.\n\n"
    "👉 Нажми <b>Открыть меню</b> или /help для полного списка."
)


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
        await users_repo.get_or_create_user(creator.id, chat_id, creator.username, creator.first_name)
        await users_repo.assign_owner(chat_id, creator.id)

    try:
        await bot.send_message(chat_id, WELCOME_MESSAGE, reply_markup=kb_start(), parse_mode="HTML")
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
        await message.answer("⛔ Только для OWNER!")
        return

    if not message.reply_to_message or not message.reply_to_message.from_user:
        await message.answer("Ответь на сообщение нового OWNER")
        return

    new_owner = message.reply_to_message.from_user
    if new_owner.is_bot or message.reply_to_message.sender_chat:
        await message.answer("Выберите пользователя, а не бота или канал.")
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
        await message.answer("Не удалось передать права. Проверьте текущего владельца.")
        return
    await message.answer(f"✅ OWNER передан {escape(new_owner.first_name)}!")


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
        f"📊 <b>SUPERADMIN Статистика</b>\n\n"
        f"💬 Чатов всего: {chat_count['total']}\n"
        f"✅ Активных: {chat_count['active']}\n"
        f"👥 Пользователей: {user_count}",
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
        await message.answer("Использование: /admin_broadcast текст")
        return

    text = args[1]
    chats = await chats_repo.get_all_active_chats()
    sent = 0
    failed = 0

    for chat in chats:
        try:
            await bot.send_message(chat["chat_id"], f"📢 <b>Объявление</b>\n\n{text}", parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1

    await message.answer(f"✅ Отправлено: {sent}, Ошибок: {failed}")


@router.message(Command("admin_ban"))
async def cmd_admin_ban(message: Message, access: AccessPolicy):
    if message.from_user is None or message.text is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: /admin_ban chat_id")
        return

    try:
        target_chat_id = int(args[1])
    except ValueError:
        await message.answer("❌ Неверный chat_id")
        return

    await chats_repo.set_chat_banned(target_chat_id, True)
    await message.answer(f"⛔ Чат {target_chat_id} заблокирован.")


@router.message(Command("admin_unban"))
async def cmd_admin_unban(message: Message, access: AccessPolicy):
    if message.from_user is None or message.text is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: /admin_unban chat_id")
        return

    try:
        target_chat_id = int(args[1])
    except ValueError:
        await message.answer("❌ Неверный chat_id")
        return

    await chats_repo.set_chat_banned(target_chat_id, False)
    await message.answer(f"✅ Чат {target_chat_id} разблокирован.")


@router.message(Command("admin_chat"))
async def cmd_admin_chat(message: Message, access: AccessPolicy):
    if message.from_user is None or message.text is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: /admin_chat chat_id")
        return

    try:
        target_chat_id = int(args[1])
    except ValueError:
        await message.answer("❌ Неверный chat_id")
        return

    chat = await chats_repo.get_chat_summary(target_chat_id)
    if not chat:
        await message.answer("❌ Чат не найден.")
        return

    settings = await settings_repo.get_settings(target_chat_id)

    text = (
        f"💬 <b>Чат: {escape(chat.get('title') or 'N/A')}</b>\n"
        f"ID: {target_chat_id}\n"
        f"Активен: {'Yes' if chat.get('is_active') else 'No'}\n"
        f"Забанен: {'Yes' if chat.get('is_banned') else 'No'}\n"
        f"Пользователей: {chat['user_count']}\n"
        f"Погода: {'On' if settings.get('weather_enabled') else 'Off'}\n"
        f"Игры: {'On' if settings.get('games_enabled') else 'Off'}"
    )
    await message.answer(text, parse_mode="HTML")
