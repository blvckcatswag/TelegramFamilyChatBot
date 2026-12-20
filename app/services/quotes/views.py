from html import escape

from app.models.content import Quote

_MEDIA_LABELS = {
    "photo": "[Фото]",
    "voice": "[Голосовое]",
    "video_note": "[Кружочек]",
    "video": "[Видео]",
    "sticker": "[Стикер]",
    "audio": "[Аудио]",
    "document": "[Документ]",
}


def render_quote(quote: Quote, *, preview: bool = False) -> str:
    media = quote["media_type"]
    text = quote["text"] or (_MEDIA_LABELS.get(media, "[Медиа]") if media else "...")
    author = quote["first_name"] or quote["username"] or ("?" if preview else "Неизвестный")
    if preview and len(text) > 80:
        text = text[:80] + "..."
    separator = " " if preview else "\n"
    return f"💬 <i>«{escape(text)}»</i>{separator}— {escape(author)}"
