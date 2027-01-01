"""Подпись Telegram для третьих сторон. Секрет бота не требуется."""
import base64
import json
from dataclasses import dataclass
from urllib.parse import parse_qsl

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# https://core.telegram.org/bots/webapps#validating-data-for-third-party-use
TELEGRAM_KEY = Ed25519PublicKey.from_public_bytes(
    bytes.fromhex("e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d")
)


@dataclass(frozen=True)
class Launch:
    uid: int
    name: str
    invitation: str
    locale: str


def verified_launch(raw: str, bot_id: int, now: int) -> Launch | None:
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=32, errors="strict")
        fields = dict(pairs)
        if len(fields) != len(pairs) or any(
            not key.isidentifier() or "\n" in value or "\r" in value for key, value in pairs
        ):
            return None
        encoded = fields.pop("signature")
        fields.pop("hash", None)
        signed = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        signature = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
        TELEGRAM_KEY.verify(signature, f"{bot_id}:WebAppData\n{signed}".encode())
        if not -30 <= now - int(fields["auth_date"]) <= 300:
            return None
        user = json.loads(fields["user"])
        uid = user["id"]
        if type(uid) is not int or uid <= 0:
            return None
        return Launch(uid, str(user.get("first_name", ""))[:24], fields.get("start_param", ""),
                      str(user.get("language_code", "")))
    except (InvalidSignature, ValueError, KeyError, TypeError, RecursionError):
        return None
