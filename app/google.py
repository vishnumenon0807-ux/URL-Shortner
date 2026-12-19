"""Sign in with Google (OpenID Connect, server-side authorization code flow).

How it works:
1. /api/auth/google/start sends the browser to Google with a random `state`
   and a PKCE code challenge. We remember the state, the PKCE verifier and
   where to go afterwards in a short-lived HttpOnly cookie.
2. You pick your Google account and Google sends the browser back to
   /api/auth/google/callback with a one-time `code`.
3. We check `state` matches the cookie (so nobody can push their own code
   into your browser), then swap the code for tokens server-to-server,
   ask Google who you are, and sign you in.

Needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET. Without them the Google
button is hidden and these routes return 404.
"""

import base64
import hashlib
import json
import logging
import os
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from .auth import safe_next, start_session
from .database import get_db
from .models import Session, User

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

STATE_COOKIE = "shorty_google"
STATE_MAX_AGE = 600  # you have 10 minutes to finish on Google's page

router = APIRouter(prefix="/api/auth/google", tags=["auth"])
log = logging.getLogger("uvicorn.error")


class GoogleError(Exception):
    pass


def client_id() -> str | None:
    return os.getenv("GOOGLE_CLIENT_ID") or None


def client_secret() -> str | None:
    return os.getenv("GOOGLE_CLIENT_SECRET") or None


def is_enabled() -> bool:
    return bool(client_id() and client_secret())


def redirect_uri(request: Request) -> str:
    # Must match one of the "Authorized redirect URIs" on your Google client exactly.
    explicit = os.getenv("GOOGLE_REDIRECT_URI")
    if explicit:
        return explicit
    base = os.getenv("BASE_URL") or str(request.base_url).rstrip("/")
    return f"{base}/api/auth/google/callback"


def _cookie_secure() -> bool:
    return os.getenv("COOKIE_SECURE", "0") == "1"


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _pack(data: dict) -> str:
    """JSON then base64, so the cookie value has no quotes or commas to escape."""
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode()


def _unpack(value: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(value.encode()))


def _fail(reason: str) -> RedirectResponse:
    response = RedirectResponse(f"/signin?error={reason}", status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/api/auth/google")
    return response


# These two talk to Google. Tests replace them so they never hit the network.

def exchange_code(code: str, verifier: str, redirect: str) -> str:
    """Swap the one-time code for an access token."""
    try:
        res = httpx.post(TOKEN_URL, data={
            "code": code,
            "client_id": client_id(),
            "client_secret": client_secret(),
            "redirect_uri": redirect,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        }, timeout=10)
    except httpx.HTTPError as exc:
        raise GoogleError(f"token request failed: {exc}") from exc
    if res.status_code != 200:
        raise GoogleError(f"token endpoint said {res.status_code}: {res.text[:200]}")
    return res.json()["access_token"]


def fetch_profile(access_token: str) -> dict:
    """Ask Google who the token belongs to: sub, email, email_verified, name."""
    try:
        res = httpx.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}, timeout=10)
    except httpx.HTTPError as exc:
        raise GoogleError(f"userinfo request failed: {exc}") from exc
    if res.status_code != 200:
        raise GoogleError(f"userinfo endpoint said {res.status_code}")
    return res.json()


def find_or_create_user(db: DbSession, profile: dict) -> User:
    sub = profile.get("sub")
    email = (profile.get("email") or "").strip().lower()
    if not sub or not email:
        raise GoogleError("profile is missing sub or email")

    # 1. Seen this Google account before.
    user = db.scalar(select(User).where(User.google_sub == sub))
    if user:
        return user

    # Only trust the email for matching or creating accounts if Google has verified it.
    if not profile.get("email_verified"):
        raise GoogleError("unverified email")

    # 2. Someone already signed up with this email and a password: link Google to that account.
    # Shorty doesn't verify emails at sign-up, so that password could have been set by
    # someone else using your email. Google has just proved you own the address, so we
    # drop the old password and sign out every other session on the account.
    user = db.scalar(select(User).where(User.email == email))
    if user:
        user.google_sub = sub
        user.password_hash = None
        db.execute(delete(Session).where(Session.user_id == user.id))
        db.commit()
        return user

    # 3. Brand new person.
    name = (profile.get("name") or profile.get("given_name") or email.split("@")[0]).strip()[:80]
    user = User(name=name, email=email, google_sub=sub, password_hash=None)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # Two sign-ins racing each other; the other one won, so use its row.
        db.rollback()
        user = db.scalar(select(User).where(User.google_sub == sub))
        if user is None:
            raise
    return user


@router.get("/start")
def start(request: Request, next: str | None = None):
    if not is_enabled():
        raise HTTPException(404, "Google sign-in isn't set up on this server.")

    state = secrets.token_urlsafe(24)
    verifier, challenge = _pkce_pair()

    params = {
        "client_id": client_id(),
        "redirect_uri": redirect_uri(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    response = RedirectResponse(f"{AUTH_URL}?{urlencode(params)}", status_code=303)
    response.set_cookie(
        STATE_COOKIE,
        _pack({"state": state, "verifier": verifier, "next": safe_next(next)}),
        max_age=STATE_MAX_AGE,
        httponly=True,
        samesite="lax",  # Lax still sends it when Google redirects the browser back here
        secure=_cookie_secure(),
        path="/api/auth/google",
    )
    return response


@router.get("/callback")
def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: DbSession = Depends(get_db),
):
    if not is_enabled():
        raise HTTPException(404, "Google sign-in isn't set up on this server.")

    # You pressed Cancel on Google's page.
    if error:
        return _fail("google_cancelled")

    try:
        saved = _unpack(request.cookies.get(STATE_COOKIE, ""))
    except ValueError:  # missing, expired or tampered with
        return _fail("google_expired")

    if not code or not state or not secrets.compare_digest(state, saved.get("state", "")):
        return _fail("google_failed")

    try:
        token = exchange_code(code, saved["verifier"], redirect_uri(request))
        profile = fetch_profile(token)
        user = find_or_create_user(db, profile)
    except GoogleError as exc:
        reason = "google_unverified" if "unverified" in str(exc) else "google_failed"
        log.warning("Google sign-in failed: %s", exc)
        return _fail(reason)

    response = RedirectResponse(safe_next(saved.get("next")), status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/api/auth/google")
    start_session(db, user, response)
    return response
