"""Google sign-in tests. Google itself is faked: exchange_code and fetch_profile
are swapped out, so these never touch the network."""

from urllib.parse import parse_qs, urlparse

import pytest

from app import google
from app.auth import COOKIE_NAME

GOOGLE_PROFILE = {
    "sub": "google-123",
    "email": "Vishnu@Gmail.com",
    "email_verified": True,
    "name": "Vishnu Menon",
}


@pytest.fixture
def google_on(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")
    monkeypatch.delenv("GOOGLE_REDIRECT_URI", raising=False)
    calls = {}

    def fake_exchange(code, verifier, redirect):
        calls["exchange"] = (code, verifier, redirect)
        if code != "good-code":
            raise google.GoogleError("bad code")
        return "fake-access-token"

    def fake_profile(token):
        assert token == "fake-access-token"
        return calls.get("profile", GOOGLE_PROFILE)

    monkeypatch.setattr(google, "exchange_code", fake_exchange)
    monkeypatch.setattr(google, "fetch_profile", fake_profile)
    return calls


@pytest.fixture
def google_off(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)


def start(client, next_path="/profile"):
    """Hit /start and return the state Google would send back."""
    res = client.get("/api/auth/google/start", params={"next": next_path})
    assert res.status_code == 303
    query = parse_qs(urlparse(res.headers["location"]).query)
    return res, query


def finish(client, state, code="good-code"):
    return client.get("/api/auth/google/callback", params={"code": code, "state": state})


# ---------- turned off ----------

def test_google_hidden_without_settings(client, google_off):
    assert client.get("/api/auth/providers").json() == {"google": False}
    assert client.get("/api/auth/google/start").status_code == 404


# ---------- the redirect to Google ----------

def test_start_sends_you_to_google(client, google_on):
    assert client.get("/api/auth/providers").json() == {"google": True}
    res, query = start(client)

    assert res.headers["location"].startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert query["client_id"] == ["test-client-id"]
    assert query["redirect_uri"] == ["http://testserver/api/auth/google/callback"]
    assert query["scope"] == ["openid email profile"]
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["state"][0]) > 20

    saved = google._unpack(client.cookies.get(google.STATE_COOKIE))
    assert saved["state"] == query["state"][0]
    # The verifier stays with us; only its hash goes to Google.
    assert saved["verifier"] not in res.headers["location"]


def test_start_ignores_next_pointing_to_another_site(client, google_on):
    start(client, next_path="//evil.example.com")
    assert google._unpack(client.cookies.get(google.STATE_COOKIE))["next"] == "/profile"


# ---------- coming back from Google ----------

def test_new_google_user_gets_an_account(client, google_on):
    _, query = start(client)
    res = finish(client, query["state"][0])

    assert res.status_code == 303
    assert res.headers["location"] == "/profile"
    assert COOKIE_NAME in res.cookies

    me = client.get("/api/auth/me").json()
    assert me["email"] == "vishnu@gmail.com"
    assert me["name"] == "Vishnu Menon"
    assert me["google_linked"] is True
    assert me["has_password"] is False


def test_pkce_verifier_is_sent_to_google(client, google_on):
    _, query = start(client)
    verifier = google._unpack(client.cookies.get(google.STATE_COOKIE))["verifier"]
    finish(client, query["state"][0])
    assert google_on["exchange"] == ("good-code", verifier, "http://testserver/api/auth/google/callback")


def test_returning_google_user_gets_same_account(client, google_on):
    _, q = start(client)
    finish(client, q["state"][0])
    first_id = client.get("/api/auth/me").json()["id"]
    client.post("/api/auth/logout")

    # Same Google account, but they changed their Gmail address since.
    google_on["profile"] = {**GOOGLE_PROFILE, "email": "new.address@gmail.com"}
    _, q = start(client)
    finish(client, q["state"][0])
    assert client.get("/api/auth/me").json()["id"] == first_id


def test_google_links_to_existing_email_account(client, google_on):
    client.post("/api/auth/signup", json={
        "name": "Vishnu", "email": "vishnu@gmail.com", "password": "correct-horse",
    })
    client.post("/api/links", json={"url": "https://example.com", "custom_code": "before"})
    client.post("/api/auth/logout")

    _, q = start(client)
    finish(client, q["state"][0])
    me = client.get("/api/auth/me").json()
    assert me["google_linked"] is True
    assert [l["code"] for l in client.get("/api/me/links").json()] == ["before"]


def test_linking_removes_old_password_and_other_sessions(client, google_on):
    # Someone signs up with your email before you ever use Google...
    client.post("/api/auth/signup", json={
        "name": "Not Vishnu", "email": "vishnu@gmail.com", "password": "attacker-pass",
    })
    attacker_cookie = client.cookies.get(COOKIE_NAME)
    client.cookies.clear()

    # ...then you sign in with Google.
    _, q = start(client)
    finish(client, q["state"][0])

    # Their password no longer works and their session is gone.
    client.cookies.clear()
    res = client.post("/api/auth/signin", json={"email": "vishnu@gmail.com", "password": "attacker-pass"})
    assert res.status_code == 401
    client.cookies.set(COOKIE_NAME, attacker_cookie)
    assert client.get("/api/auth/me").json() is None


def test_unverified_google_email_is_refused(client, google_on):
    google_on["profile"] = {**GOOGLE_PROFILE, "email_verified": False}
    _, q = start(client)
    res = finish(client, q["state"][0])
    assert res.headers["location"] == "/signin?error=google_unverified"
    assert client.get("/api/auth/me").json() is None


def test_wrong_state_is_refused(client, google_on):
    start(client)
    res = finish(client, "someone-elses-state")
    assert res.headers["location"] == "/signin?error=google_failed"
    assert client.get("/api/auth/me").json() is None


def test_callback_without_start_cookie_is_refused(client, google_on):
    res = finish(client, "any-state")
    assert res.headers["location"] == "/signin?error=google_expired"


def test_cancel_on_google_page(client, google_on):
    start(client)
    res = client.get("/api/auth/google/callback", params={"error": "access_denied"})
    assert res.headers["location"] == "/signin?error=google_cancelled"


def test_bad_code_from_google(client, google_on):
    _, q = start(client)
    res = finish(client, q["state"][0], code="bad-code")
    assert res.headers["location"] == "/signin?error=google_failed"


def test_google_only_user_cannot_use_password_sign_in(client, google_on):
    _, q = start(client)
    finish(client, q["state"][0])
    client.post("/api/auth/logout")
    res = client.post("/api/auth/signin", json={"email": "vishnu@gmail.com", "password": "anything-at-all"})
    assert res.status_code == 401


def test_explicit_redirect_uri_setting(client, google_on, monkeypatch):
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/auth/google/callback")
    _, q = start(client)
    assert q["redirect_uri"] == ["http://localhost:8000/api/auth/google/callback"]
