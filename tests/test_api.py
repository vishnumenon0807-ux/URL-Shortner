from unittest.mock import patch

from app import main
from app.codes import CODE_LENGTH, is_valid_custom_code, random_code

AMAZON = "https://www.amazon.in/some-product/dp/B0CX123456?ref=abc"


def shorten(client, url=AMAZON, **extra):
    return client.post("/api/links", json={"url": url, **extra})


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_home_page_loads(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "make it short" in res.text


def test_shorten_returns_code_and_short_url(client):
    res = shorten(client)
    assert res.status_code == 201
    data = res.json()
    assert len(data["code"]) == CODE_LENGTH
    assert data["short_url"] == f"http://testserver/{data['code']}"
    assert data["long_url"] == AMAZON
    assert data["clicks"] == 0


def test_short_link_redirects_to_original(client):
    code = shorten(client).json()["code"]
    res = client.get(f"/{code}")
    assert res.status_code == 302
    assert res.headers["location"] == AMAZON


def test_clicks_are_counted(client):
    code = shorten(client).json()["code"]
    for _ in range(3):
        client.get(f"/{code}")
    stats = client.get(f"/api/links/{code}").json()
    assert stats["clicks"] == 3
    assert stats["last_clicked_at"] is not None


def test_unknown_code_gives_404_page(client):
    res = client.get("/doesnotexist")
    assert res.status_code == 404
    assert "doesn't exist" in res.text


def test_stats_for_unknown_code_is_404(client):
    assert client.get("/api/links/nope123").status_code == 404


def test_url_without_scheme_gets_https(client):
    data = shorten(client, url="amazon.in/deals").json()
    assert data["long_url"] == "https://amazon.in/deals"


def test_rejects_non_http_schemes(client):
    assert shorten(client, url="javascript:alert(1)").status_code == 400
    assert shorten(client, url="ftp://example.com/file").status_code == 400


def test_rejects_garbage(client):
    assert shorten(client, url="   ").status_code == 400
    assert shorten(client, url="notaurl").status_code == 400


def test_rejects_links_to_itself(client):
    assert shorten(client, url="http://testserver/abc1234").status_code == 400


def test_custom_code(client):
    res = shorten(client, custom_code="my-sale")
    assert res.status_code == 201
    assert res.json()["code"] == "my-sale"
    assert client.get("/my-sale").headers["location"] == AMAZON


def test_custom_code_already_taken(client):
    shorten(client, custom_code="taken")
    res = shorten(client, url="https://example.com", custom_code="taken")
    assert res.status_code == 409


def test_custom_code_rules(client):
    assert shorten(client, custom_code="ab").status_code == 400          # too short
    assert shorten(client, custom_code="has space").status_code == 400
    assert shorten(client, custom_code="api").status_code == 400         # reserved
    assert shorten(client, custom_code="Static").status_code == 400      # reserved, any case


def test_random_code_collision_retries(client):
    shorten(client, custom_code="AAAAAAA")
    # First generated code collides with the existing one, second is free.
    with patch.object(main, "random_code", side_effect=["AAAAAAA", "BBBBBBB"]):
        res = shorten(client)
    assert res.status_code == 201
    assert res.json()["code"] == "BBBBBBB"


def test_random_code_gives_up_after_max_attempts(client):
    shorten(client, custom_code="AAAAAAA")
    with patch.object(main, "random_code", return_value="AAAAAAA"):
        res = shorten(client)
    assert res.status_code == 500


def test_random_code_shape():
    code = random_code()
    assert len(code) == CODE_LENGTH
    assert code.isalnum()


def test_is_valid_custom_code():
    assert is_valid_custom_code("my_link-1")
    assert not is_valid_custom_code("x" * 33)
    assert not is_valid_custom_code("health")


def test_database_url_normalising():
    from app.database import normalise_db_url
    neon = "postgresql://user:pw@ep-cool-name.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
    assert normalise_db_url(neon).startswith("postgresql+psycopg://user:pw@ep-cool-name")
    assert normalise_db_url(neon).endswith("?sslmode=require")
    assert normalise_db_url("postgres://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert normalise_db_url("sqlite:///./shortener.db") == "sqlite:///./shortener.db"
