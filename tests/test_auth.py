from fastapi.testclient import TestClient

from app.auth import COOKIE_NAME, hash_password, verify_password
from app.main import app

AMAZON = "https://www.amazon.in/some-product/dp/B0CX123456"


def sign_up(client, name="Vishnu Menon", email="vishnu@example.com", password="correct-horse"):
    return client.post("/api/auth/signup", json={"name": name, "email": email, "password": password})


def sign_in(client, email="vishnu@example.com", password="correct-horse"):
    return client.post("/api/auth/signin", json={"email": email, "password": password})


# ---------- passwords ----------

def test_password_hash_round_trip():
    stored = hash_password("hunter2hunter2")
    assert stored.startswith("scrypt$")
    assert "hunter2" not in stored
    assert verify_password("hunter2hunter2", stored)
    assert not verify_password("wrong-password", stored)


def test_same_password_gives_different_hashes():
    # Random salt per user, so two people with the same password look different.
    assert hash_password("same-password") != hash_password("same-password")


def test_verify_handles_garbage():
    assert not verify_password("x", "not-a-real-hash")


# ---------- sign up ----------

def test_sign_up_signs_you_in(client):
    res = sign_up(client)
    assert res.status_code == 201
    assert res.json()["email"] == "vishnu@example.com"
    assert COOKIE_NAME in res.cookies
    assert client.get("/api/auth/me").json()["name"] == "Vishnu Menon"


def test_sign_up_cookie_is_httponly(client):
    res = sign_up(client)
    cookie_header = res.headers["set-cookie"].lower()
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header


def test_email_is_case_insensitive(client):
    sign_up(client, email="Vishnu@Example.COM")
    client.post("/api/auth/logout")
    assert sign_in(client, email="vishnu@example.com").status_code == 200


def test_duplicate_email(client):
    sign_up(client)
    client.post("/api/auth/logout")
    assert sign_up(client, name="Someone else").status_code == 409


def test_sign_up_validation(client):
    assert sign_up(client, name="  ").status_code == 400
    assert sign_up(client, email="not-an-email").status_code == 400
    assert sign_up(client, password="short").status_code == 400


# ---------- sign in / out ----------

def test_sign_in(client):
    sign_up(client)
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").json() is None

    res = sign_in(client)
    assert res.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_wrong_password_and_unknown_email_look_the_same(client):
    sign_up(client)
    client.post("/api/auth/logout")
    wrong_pw = sign_in(client, password="nope-nope-nope")
    no_user = sign_in(client, email="nobody@example.com")
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()


def test_log_out_kills_the_session_on_the_server(client):
    sign_up(client)
    stolen_token = client.cookies.get(COOKIE_NAME)
    client.post("/api/auth/logout")

    # Even if someone kept a copy of the cookie, it no longer works.
    other = TestClient(app)
    other.cookies.set(COOKIE_NAME, stolen_token)
    assert other.get("/api/auth/me").json() is None


def test_made_up_cookie_is_rejected(client):
    client.cookies.set(COOKIE_NAME, "made-up-token")
    assert client.get("/api/auth/me").json() is None


# ---------- links and accounts ----------

def test_links_made_while_signed_in_belong_to_you(client):
    sign_up(client)
    client.post("/api/links", json={"url": AMAZON})
    client.post("/api/links", json={"url": "https://example.com", "custom_code": "mine"})

    links = client.get("/api/me/links").json()
    assert [l["code"] for l in links][0] == "mine"  # newest first
    assert len(links) == 2

    client.get("/mine")
    client.get("/mine")
    assert client.get("/api/me/stats").json() == {"links": 2, "clicks": 2}


def test_you_only_see_your_own_links(client):
    sign_up(client, email="a@example.com")
    client.post("/api/links", json={"url": AMAZON, "custom_code": "alices"})
    client.post("/api/auth/logout")

    sign_up(client, name="Bob", email="b@example.com")
    assert client.get("/api/me/links").json() == []


def test_anonymous_links_still_work(client):
    res = client.post("/api/links", json={"url": AMAZON})
    assert res.status_code == 201
    assert client.get(f"/{res.json()['code']}").status_code == 302


def test_my_links_needs_sign_in(client):
    assert client.get("/api/me/links").status_code == 401
    assert client.get("/api/me/stats").status_code == 401


def test_delete_own_link(client):
    sign_up(client)
    client.post("/api/links", json={"url": AMAZON, "custom_code": "bye-bye"})
    assert client.delete("/api/links/bye-bye").status_code == 204
    assert client.get("/bye-bye").status_code == 404
    assert client.get("/api/me/links").json() == []


def test_cannot_delete_someone_elses_link(client):
    sign_up(client, email="a@example.com")
    client.post("/api/links", json={"url": AMAZON, "custom_code": "alices"})
    client.post("/api/auth/logout")

    sign_up(client, name="Bob", email="b@example.com")
    assert client.delete("/api/links/alices").status_code == 404
    assert client.get("/alices").status_code == 302  # still works


def test_cannot_delete_anonymous_link(client):
    client.post("/api/links", json={"url": AMAZON, "custom_code": "anon-link"})
    sign_up(client)
    assert client.delete("/api/links/anon-link").status_code == 404


def test_delete_needs_sign_in(client):
    assert client.delete("/api/links/whatever").status_code == 401


# ---------- pages ----------

def test_profile_page_redirects_when_signed_out(client):
    res = client.get("/profile")
    assert res.status_code == 303
    assert res.headers["location"] == "/signin?next=/profile"


def test_profile_page_when_signed_in(client):
    sign_up(client)
    res = client.get("/profile")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-cache"


def test_me_is_null_when_signed_out(client):
    res = client.get("/api/auth/me")
    assert res.status_code == 200
    assert res.json() is None


def test_signin_page_redirects_when_already_signed_in(client):
    assert client.get("/signin").status_code == 200
    sign_up(client)
    assert client.get("/signin").headers["location"] == "/profile"


def test_page_names_are_reserved(client):
    for code in ("signin", "signup", "profile", "logout"):
        assert client.post("/api/links", json={"url": AMAZON, "custom_code": code}).status_code == 400
