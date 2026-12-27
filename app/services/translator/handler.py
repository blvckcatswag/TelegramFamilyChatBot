from app.i18n import group_language, tr
import random
import re
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message

from app.db.repositories import settings as settings_repo
from app.db.repositories import translator as translator_repo
from app.config import settings as cfg
from app.texts.translator import TRANSLATOR_RESPONSES

router = Router()

TRIGGERS = [
    r"\bзрозуміло\b", r"\bзрозумів\b", r"\bзрозуміла\b", r"\bгаразд\b",
    r"\bясно\b", r"\bну понятно\b", r"\bок\b", r"\bугу\b",
    r"\bпонял\b", r"\bпонятно\b", r"\bладно\b",
    r"\bокей\b", r"\bну ок\b",
]


@router.message(F.text)
@group_language()
async def check_translator_trigger(message: Message):
    if message.from_user is None:
        return
    if not message.text or message.text.startswith("/"):
        return

    chat_id = message.chat.id
    s = await settings_repo.get_settings(chat_id)
    if not s.get("translator_enabled"):
        return

    text_lower = message.text.lower().strip()
    triggered_word = None

    for trigger in TRIGGERS:
        if match := re.search(trigger, text_lower):
            triggered_word = match.group()
            break

    if not triggered_word:
        return

    # Probability check
    if random.random() > cfg.TRANSLATOR_TRIGGER_CHANCE:
        return

    await translator_repo.log_translator(chat_id, message.from_user.id, triggered_word)
    response = tr(random.choice(TRANSLATOR_RESPONSES))
    await message.reply(response)


@router.message(Command("ясно_топ"))
@group_language()
async def cmd_yasno_top(message: Message):
    top = await translator_repo.get_translator_top(message.chat.id)
    if not top:
        await message.answer(tr("translator.cmd_yasno_top"))
        return

    lines = [tr("translator.cmd_yasno_top_2")]
    for i, t in enumerate(top, 1):
        name = t.get("first_name") or t.get("username") or "?"
        lines.append(tr("translator.cmd_yasno_top_3", i=i, name=name, count=t['cnt']))

    await message.answer("\n".join(lines), parse_mode="HTML")
