"""Sign up, sign in, log out, and the "who is this request from?" helpers.

Passwords are hashed with scrypt from Python's standard library, so there's
no extra dependency. Sign-in state lives in a random token stored in an
HttpOnly cookie; the database keeps only a SHA-256 of that token.
"""

import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from .database import get_db
from .models import Session, User, as_utc, utcnow
from .schemas import SignIn, SignUp, UserOut

COOKIE_NAME = "shorty_session"
SESSION_DAYS = 30
MIN_PASSWORD = 8
# Set COOKIE_SECURE=1 once the site runs on https, so the cookie is never sent over plain http.
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# scrypt settings: 2^14 iterations of the memory-hard function, about 16 MB of RAM per hash.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1

router = APIRouter(prefix="/api/auth", tags=["auth"])


# ---------- passwords ----------

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p)
        )
    except (ValueError, TypeError):
        return False
    # compare_digest takes the same time whether the first or last byte differs.
    return hmac.compare_digest(digest.hex(), digest_hex)


# Used when the email doesn't exist, so a wrong email takes as long as a wrong
# password and nobody can tell which emails have accounts by timing replies.
_DUMMY_HASH = hash_password(secrets.token_hex(8))


# ---------- sessions ----------

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def safe_next(next_path: str | None, default: str = "/profile") -> str:
    """Only allow redirects to paths on this site, never to another website."""
    if next_path and next_path.startswith("/") and not next_path.startswith("//") and "\\" not in next_path:
        return next_path
    return default


def start_session(db: DbSession, user: User, response: Response) -> None:
    token = secrets.token_urlsafe(32)
    db.add(Session(
        token_hash=_token_hash(token),
        user_id=user.id,
        expires_at=utcnow() + timedelta(days=SESSION_DAYS),
    ))
    db.commit()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,      # JavaScript can't read it, so an XSS bug can't steal it
        samesite="lax",     # other sites can't make your browser POST with it
        secure=COOKIE_SECURE,
        path="/",
    )


def current_user(request: Request, db: DbSession = Depends(get_db)) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    session = db.scalar(select(Session).where(Session.token_hash == _token_hash(token)))
    if session is None:
        return None
    if as_utc(session.expires_at) <= utcnow():
        db.delete(session)
        db.commit()
        return None
    return session.user


def require_user(user: User | None = Depends(current_user)) -> User:
    if user is None:
        raise HTTPException(401, "Sign in to see this.")
    return user


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        name=user.name,
        email=user.email,
        created_at=as_utc(user.created_at),
        google_linked=user.google_sub is not None,
        has_password=user.password_hash is not None,
    )


# ---------- routes ----------

@router.post("/signup", response_model=UserOut, status_code=201)
def sign_up(body: SignUp, response: Response, db: DbSession = Depends(get_db)):
    name = body.name.strip()
    email = body.email.strip().lower()

    if not name:
        raise HTTPException(400, "Enter your name.")
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(400, "Enter a valid email, like you@example.com.")
    if len(body.password) < MIN_PASSWORD:
        raise HTTPException(400, f"Use at least {MIN_PASSWORD} characters for your password.")

    user = User(name=name, email=email, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "There's already an account with that email. Try signing in.")

    start_session(db, user, response)
    return user_out(user)


@router.post("/signin", response_model=UserOut)
def sign_in(body: SignIn, response: Response, db: DbSession = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))

    if user is None:
        verify_password(body.password, _DUMMY_HASH)
        raise HTTPException(401, "That email and password don't match.")
    if user.password_hash is None:
        # Google-only account. Still burn the same time, then give the same message.
        verify_password(body.password, _DUMMY_HASH)
        raise HTTPException(401, "That email and password don't match.")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "That email and password don't match.")

    start_session(db, user, response)
    return user_out(user)


@router.post("/logout", status_code=204)
def log_out(request: Request, response: Response, db: DbSession = Depends(get_db)):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        db.execute(delete(Session).where(Session.token_hash == _token_hash(token)))
        db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=UserOut | None)
def me(user: User | None = Depends(current_user)):
    """The signed-in user, or null. Returns 200 either way, since "not signed in" isn't an error."""
    return user_out(user) if user else None
