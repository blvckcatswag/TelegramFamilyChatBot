from app.i18n import group_language, tr
from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message, MessageReactionUpdated, ReactionTypeEmoji, ReactionTypePaid

from app.db.repositories import messages as messages_repo
from app.db.repositories import reactions as reactions_repo


router = Router()


@router.message_reaction()
async def on_reaction(event: MessageReactionUpdated):
    if not event.new_reaction:
        return

    chat_id = event.chat.id
    message_id = event.message_id
    from_user_id = event.user.id if event.user else None

    if not from_user_id:
        return

    to_user_id = await messages_repo.get_message_author(chat_id, message_id)

    for reaction in event.new_reaction:
        if isinstance(reaction, ReactionTypeEmoji):
            emoji = reaction.emoji
        elif isinstance(reaction, ReactionTypePaid):
            emoji = "⭐"
        else:
            emoji = str(reaction)

        await reactions_repo.save_reaction(
            chat_id=chat_id,
            message_id=message_id,
            from_user_id=from_user_id,
            emoji=emoji,
            to_user_id=to_user_id,
        )


@router.message(Command("top_reactions"))
@group_language()
async def cmd_top_reactions(message: Message):
    top = await reactions_repo.get_top_reactions(message.chat.id, 5)
    if not top:
        await message.answer(tr("reactions.cmd_top_reactions"))
        return

    lines = [tr("reactions.cmd_top_reactions_2")]
    for i, r in enumerate(top, 1):
        lines.append(tr("reactions.cmd_top_reactions_3", i=i, emoji=r['emoji'], count=r['cnt']))

    received = await reactions_repo.get_reactions_received_top(message.chat.id)
    if received:
        lines.append(tr("reactions.cmd_top_reactions_4"))
        for i, r in enumerate(received[:5], 1):
            name = r.get("first_name") or r.get("username") or "?"
            lines.append(tr("reactions.cmd_top_reactions_5", i=i, name=name, count=r['cnt']))

    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("my_reactions"))
async def cmd_my_reactions(message: Message):
    if message.from_user is None:
        return
    count = await reactions_repo.get_my_reactions_count(message.chat.id, message.from_user.id)
    await message.answer(
        tr("reactions.cmd_my_reactions", count=count),
        parse_mode="HTML",
    )
