from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.inline import back_to_menu_kb
from app.db.repositories import awards as repo
from app.models.awards import Month
from app.services.access import AccessPolicy
from app.i18n import group_language, personal, tr
from app.utils.helpers import accessible_message, now_kyiv, safe_edit_text

from .service import AwardsService
from .views import from_rows, render

router = Router()


async def can_preview(message: Message, bot: Bot, access: AccessPolicy) -> bool:
    user = message.from_user
    if not user or message.sender_chat or message.chat.type not in ("group", "supergroup"):
        return False
    if await access.can_manage_chat(user.id, message.chat.id):
        return True
    try:
        member = await bot.get_chat_member(message.chat.id, user.id)
    except TelegramAPIError:
        return False
    return member.status in (ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR)


@router.message(Command("awards_preview"), flags={"read_only": True})
async def cmd_preview(message: Message, bot: Bot, access: AccessPolicy):
    user = message.from_user
    if not user or not await can_preview(message, bot, access):
        await message.answer(tr("awards.cmd_preview"))
        return
    now = now_kyiv()
    month = Month(now.year, now.month)
    awards = await AwardsService().preview(message.chat.id, month)
    try:
        await bot.send_message(user.id, render(month, awards, preview=True), parse_mode="HTML")
    except (TelegramForbiddenError, TelegramBadRequest):
        await message.answer(tr("awards.cmd_preview_2"))


async def last_results(chat_id: int) -> str:
    now = now_kyiv()
    month = Month(now.year, now.month).previous
    rows = await repo.get_awards(chat_id, month.year, month.month)
    return render(month, from_rows(rows))


@router.message(Command("awards"))
@group_language()
async def cmd_awards(message: Message):
    await message.answer(await last_results(message.chat.id), parse_mode="HTML")


@router.message(Command("awards_all"))
@group_language()
async def cmd_awards_all(message: Message):
    rows = await repo.get_all_awards(message.chat.id)
    if not rows:
        await message.answer(tr("awards.cmd_awards_all"))
        return
    pages: list[str] = []
    for month in dict.fromkeys(Month(r["year"], r["month"]) for r in rows):
        group = [r for r in rows if (r["year"], r["month"]) == (month.year, month.month)]
        block = render(month, from_rows(group))
        if not pages or len(pages[-1]) + len(block) > 4000:
            pages.append(block)
        else:
            pages[-1] += "\n\n" + block
    for page in pages:
        await message.answer(page, parse_mode="HTML")


@router.callback_query(F.data == "stats:awards")
@group_language()
async def cb_stats_awards(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message, await last_results(callback.message.chat.id),
                         reply_markup=back_to_menu_kb(), parse_mode="HTML")
    await callback.answer()
