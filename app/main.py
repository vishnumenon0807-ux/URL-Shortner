import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from . import auth, google
from .auth import current_user, require_user
from .codes import is_valid_custom_code, random_code
from .database import Base, engine, get_db
from .models import Link, User, as_utc
from .schemas import LinkCreate, LinkOut

STATIC_DIR = Path(__file__).parent / "static"
# Pages depend on whether you're signed in, so browsers must check with us every time.
NO_CACHE = {"Cache-Control": "no-cache"}
MAX_CODE_ATTEMPTS = 5

log = logging.getLogger("uvicorn.error")


def init_db(attempts: int = 15, wait_seconds: float = 2.0) -> None:
    """Create any missing tables, retrying for a while.

    In Kubernetes the backend can start before Postgres is ready, and two
    backend pods can try to create the same tables at the same moment (one
    of them then gets a duplicate-table error). Waiting and trying again
    handles both: the second try finds the tables already there.
    """
    for attempt in range(1, attempts + 1):
        try:
            Base.metadata.create_all(bind=engine)
            return
        except DBAPIError as exc:
            if attempt == attempts:
                raise
            log.warning("Could not set up tables yet (try %d of %d): %s. Retrying.", attempt, attempts, exc.__class__.__name__)
            time.sleep(wait_seconds)


init_db()

app = FastAPI(title="Shorty")
app.include_router(auth.router)
app.include_router(google.router)


def base_url(request: Request) -> str:
    # Set BASE_URL once you have a real domain, e.g. https://sho.rt
    return os.getenv("BASE_URL") or str(request.base_url).rstrip("/")


def to_out(link: Link, request: Request) -> LinkOut:
    return LinkOut(
        code=link.code,
        short_url=f"{base_url(request)}/{link.code}",
        long_url=link.long_url,
        clicks=link.clicks,
        created_at=as_utc(link.created_at),
        last_clicked_at=as_utc(link.last_clicked_at),
    )


def clean_url(raw: str, request: Request) -> str:
    url = raw.strip()
    if not url:
        raise HTTPException(400, "Paste a link first.")
    # Let people paste "amazon.in/..." without typing https://
    if "://" not in url:
        url = "https://" + url

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(400, "Only http and https links can be shortened.")
    if not parsed.hostname or ("." not in parsed.hostname and parsed.hostname != "localhost"):
        raise HTTPException(400, "That doesn't look like a link. Try something like amazon.in/deals.")

    # Shortening one of our own short links would just make a redirect chain.
    own_host = urlparse(base_url(request)).hostname
    if parsed.hostname == own_host:
        raise HTTPException(400, "That link is already on this shortener.")
    return url


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/auth/providers")
def providers():
    """Which sign-in buttons the pages should show."""
    return {"google": google.is_enabled()}


# ---------- links API ----------

@app.post("/api/links", response_model=LinkOut, status_code=201)
def create_link(
    body: LinkCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(current_user),
):
    long_url = clean_url(body.url, request)
    owner_id = user.id if user else None

    if body.custom_code:
        code = body.custom_code.strip()
        if not is_valid_custom_code(code):
            raise HTTPException(400, "Custom endings need 3 to 32 letters, numbers, - or _.")
        link = Link(code=code, long_url=long_url, owner_id=owner_id)
        db.add(link)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, f"'{code}' is already taken. Try another ending.")
        return to_out(link, request)

    # Random code: the unique index on `code` tells us if we hit a collision,
    # so we just try again with a new code.
    for _ in range(MAX_CODE_ATTEMPTS):
        link = Link(code=random_code(), long_url=long_url, owner_id=owner_id)
        db.add(link)
        try:
            db.commit()
            return to_out(link, request)
        except IntegrityError:
            db.rollback()
    raise HTTPException(500, "Couldn't make a unique code. Try again.")


@app.get("/api/links/{code}", response_model=LinkOut)
def link_stats(code: str, request: Request, db: Session = Depends(get_db)):
    link = db.scalar(select(Link).where(Link.code == code))
    if link is None:
        raise HTTPException(404, "Short link not found.")
    return to_out(link, request)


@app.delete("/api/links/{code}", status_code=204)
def delete_link(code: str, db: Session = Depends(get_db), user: User = Depends(require_user)):
    link = db.scalar(select(Link).where(Link.code == code))
    # Same 404 whether the link doesn't exist or belongs to someone else,
    # so you can't probe for other people's links.
    if link is None or link.owner_id != user.id:
        raise HTTPException(404, "Short link not found.")
    db.delete(link)
    db.commit()


@app.get("/api/me/links", response_model=list[LinkOut])
def my_links(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    links = db.scalars(
        select(Link).where(Link.owner_id == user.id).order_by(Link.created_at.desc(), Link.id.desc())
    ).all()
    return [to_out(link, request) for link in links]


@app.get("/api/me/stats")
def my_stats(db: Session = Depends(get_db), user: User = Depends(require_user)):
    links, clicks = db.execute(
        select(func.count(Link.id), func.coalesce(func.sum(Link.clicks), 0)).where(Link.owner_id == user.id)
    ).one()
    return {"links": links, "clicks": clicks}


# ---------- pages ----------

@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html", headers=NO_CACHE)


@app.get("/signin", include_in_schema=False)
def signin_page(user: User | None = Depends(current_user)):
    if user:
        return RedirectResponse("/profile", status_code=303)
    return FileResponse(STATIC_DIR / "signin.html", headers=NO_CACHE)


@app.get("/signup", include_in_schema=False)
def signup_page(user: User | None = Depends(current_user)):
    if user:
        return RedirectResponse("/profile", status_code=303)
    return FileResponse(STATIC_DIR / "signup.html", headers=NO_CACHE)


@app.get("/profile", include_in_schema=False)
def profile_page(user: User | None = Depends(current_user)):
    if user is None:
        return RedirectResponse("/signin?next=/profile", status_code=303)
    return FileResponse(STATIC_DIR / "profile.html", headers=NO_CACHE)


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


NOT_FOUND_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Link not found</title><link rel="stylesheet" href="/static/style.css"></head>
<body><main class="lost">
<h1>This short link doesn't exist.</h1>
<p class="lede">It might have a typo, or it was never made. Check the letters (they're case sensitive) or make a new one.</p>
<a class="button" href="/">Shorten a link</a>
</main></body></html>"""


# Keep this route last: it catches every single-segment path like /k3Xa9.
@app.get("/{code}", include_in_schema=False)
def follow(code: str, db: Session = Depends(get_db)):
    link = db.scalar(select(Link).where(Link.code == code))
    if link is None:
        return HTMLResponse(NOT_FOUND_PAGE, status_code=404)

    # Increment in SQL (clicks = clicks + 1) so two clicks at the same
    # moment can't overwrite each other's count.
    db.execute(
        update(Link)
        .where(Link.id == link.id)
        .values(clicks=Link.clicks + 1, last_clicked_at=datetime.now(timezone.utc))
    )
    db.commit()

    # 302 (temporary) instead of 301 (permanent): browsers cache 301s and
    # skip the server next time, so later clicks would never be counted.
    return RedirectResponse(link.long_url, status_code=302)
