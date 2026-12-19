import re
import secrets
import string

ALPHABET = string.ascii_letters + string.digits  # 62 characters
CODE_LENGTH = 7  # 62^7 is about 3.5 trillion possible codes

# Custom codes: letters, digits, - and _, 3 to 32 characters.
CUSTOM_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")

# Paths the app already uses, so nobody can claim them as a short code.
RESERVED = {
    "api", "static", "docs", "redoc", "openapi.json", "health", "favicon.ico",
    "signin", "signup", "profile", "logout",
}


def random_code(length: int = CODE_LENGTH) -> str:
    """Random code using a cryptographically secure generator, so codes can't be guessed in order."""
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def is_valid_custom_code(code: str) -> bool:
    return bool(CUSTOM_CODE_RE.fullmatch(code)) and code.lower() not in RESERVED
