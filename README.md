# URL Shortener

Shorty is a small URL shortener: paste a long link, get a short one, and see how many times it's been clicked. You can use it without an account, or sign up to keep all your links on a profile page. FastAPI backend, plain HTML/CSS/JS frontend, SQLite database.

## Run it (Windows)

```powershell
cd url-shortener
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000 in your browser.

If you ran an older version, delete `shortener.db` first. The tables changed, and the app only creates tables that don't exist yet (it doesn't alter old ones).

On macOS or Linux, activate the venv with `source .venv/bin/activate` instead.

## Run the tests

```powershell
pytest -q
```

Tests use their own in-memory database, so they never touch `shortener.db`.

To run them against Postgres instead (closer to production), point `TEST_DATABASE_URL` at an empty database. Every table in it is dropped and recreated for each test:

```powershell
$env:TEST_DATABASE_URL="postgresql://user:pass@localhost:5432/shorty_test"
pytest -q
```

## How it works

Each short link is one row in the `links` table: the code, the long URL, a click count and timestamps. `code` has a unique index, so looking up a code is fast even with millions of rows.

Creating a link (`POST /api/links`) checks the URL, then picks a random 7-character code from letters and digits. If that code already exists, the database's unique constraint rejects the insert and the app tries a new code (up to 5 times). You can also pass your own `custom_code`.

Opening a short link (`GET /{code}`) looks up the code, adds 1 to its click count inside the SQL update (so two clicks at once can't overwrite each other), and returns a 302 redirect to the long URL. It uses 302 and not 301 because browsers cache 301 redirects and stop asking the server, which would stop clicks being counted.

## Accounts

Sign up with a name, email and password. Links you make while signed in are saved to your account, and `/profile` lists all of them with click counts, a copy button and a delete button. Without an account, the homepage keeps your links in the browser's localStorage instead.

How sign-in works:

- Passwords are hashed with scrypt (Python's `hashlib.scrypt`) and a random salt per user. The plain password is never stored.
- Signing in creates a random token. The browser gets it in an HttpOnly cookie (JavaScript can't read it) with SameSite=Lax (other sites can't send requests with it). The database stores only a SHA-256 of the token, so a leaked database can't be used to log in.
- Logging out deletes the session row, so the old cookie stops working even if someone copied it.
- A wrong email and a wrong password return the same message and take the same time, so nobody can find out which emails have accounts.
- You can only delete your own links. Trying to delete someone else's gives the same 404 as a link that doesn't exist.

Not done yet: password reset, email verification, and rate limiting on sign-in attempts.

## Sign in with Google

The Google button only shows up once you add your own Google OAuth client. Without it, everything else works and the button stays hidden.

### Set up the Google client (about 5 minutes)

1. Go to the Clients page of the Google Auth Platform in Google Cloud Console (console.cloud.google.com, then search "Google Auth Platform"). Create a project if it asks.
2. If it asks you to set up the app first (branding, audience), fill in the app name ("Shorty") and your email. For audience, pick External and add your own Gmail as a test user. While the app is in testing, only test users can sign in.
3. Create a client. Application type: Web application.
4. Under Authorized redirect URIs, add exactly:
   `http://localhost:8000/api/auth/google/callback`
5. Copy the client ID and client secret. Google only shows the secret once.

### Add them to the app

Copy `.env.example` to `.env` in the project folder and fill in:

```
GOOGLE_CLIENT_ID=your-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-secret
```

Restart uvicorn, then open the site at http://localhost:8000. Use `localhost`, not `127.0.0.1`: the redirect URI has to match what you registered character for character. Google says changes to a client can take anywhere from 5 minutes to a few hours to apply.

`.env` is in `.gitignore`. Never commit the client secret.

### How it works

`app/google.py` uses the OpenID Connect server flow:

1. `/api/auth/google/start` sends you to Google with a random `state` and a PKCE challenge, and saves the state, the PKCE verifier and where to go next in a 10-minute HttpOnly cookie.
2. After you choose an account, Google redirects to `/api/auth/google/callback?code=...&state=...`.
3. The server checks `state` matches the cookie (this stops someone pushing their own Google login into your browser), exchanges the code for a token directly with Google, and asks Google's userinfo endpoint who you are.
4. It matches you by Google's `sub` ID, which never changes even if the Gmail address does. A first-time Google user with an email that's already registered gets linked to that account. A brand new email gets a new account.

When Google links to an existing password account, the old password is removed and every other session on that account is signed out. Shorty doesn't verify emails at sign-up, so that password could have been set by someone who signed up with your email first. Google has just proved you own the address, so the Google sign-in wins.

Google accounts whose email isn't verified are refused.

### Branding

The button is a plain text "Continue with Google" button. If you publish this, Google's sign-in branding guidelines ask you to use their official button styles and logo, which you can download from Google's developer site.

## Deploy for free (Render + Neon)

Render runs the app and Neon holds the database. Both have free plans.

Why not SQLite or Render's own database? Render's free servers lose any files on disk every time they restart or go to sleep, so a SQLite file would be wiped. Render's free Postgres gets deleted 30 days after you create it. Neon's free Postgres has no expiry, 1 GB of storage, and doesn't ask for a card.

What free means here: the app goes to sleep after 15 minutes with no visitors, and the next visit takes about a minute to wake it. Your data is safe while it sleeps because it lives in Neon.

### 1. Put the code on GitHub

```powershell
cd url-shortener
git init
git add .
git commit -m "Shorty: URL shortener with accounts"
```

Create an empty repository on github.com (for example `shorty`), then:

```powershell
git branch -M main
git remote add origin https://github.com/<your-username>/shorty.git
git push -u origin main
```

`.env` is in `.gitignore`, so your Google secret stays on your laptop. Check that GitHub doesn't show a `.env` file.

### 2. Create the database on Neon

1. Sign up at neon.com (signing in with GitHub works).
2. Create a project. Pick the AWS Singapore region so it's close to the Render server.
3. Click Connect and copy the connection string. It looks like `postgresql://user:password@ep-something.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.

The app adds the `+psycopg` driver part itself, so paste the string exactly as Neon gives it.

### 3. Create the web service on Render

1. Sign up at render.com with your GitHub account.
2. Click New, then Blueprint, and pick your `shorty` repository. Render reads `render.yaml` and sets up a free web service in Singapore.
3. When it asks for `DATABASE_URL`, paste the Neon connection string.
4. Deploy. The first build takes a few minutes. Your site will be at something like `https://shorty-xxxx.onrender.com`.

The app creates its tables in Neon the first time it starts. From then on, every `git push` to `main` makes Render redeploy automatically.

### 4. Turn on Google sign-in (optional)

1. On your Google client, add your live callback to Authorized redirect URIs, next to the localhost one:
   `https://<your-app>.onrender.com/api/auth/google/callback`
2. In Render, open the service, go to Environment, and add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Saving redeploys the app.

While your Google app is in testing mode, only the test users you added can sign in. Publish the app on Google's Audience page to let anyone in.

### Settings Render uses

- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"`. Render handles https in front of the app; `--proxy-headers` lets the app know, so short links and the Google callback use `https://`.
- `COOKIE_SECURE=1`, so the sign-in cookie is only ever sent over https.
- `.python-version` pins Python 3.12.
- `healthCheckPath: /health`: Render checks this before sending visitors to a new deploy.

## API

| Method | Path | What it does |
|---|---|---|
| POST | `/api/links` | Body `{"url": "...", "custom_code": "optional"}`. Returns the new link. |
| GET | `/api/links/{code}` | Click count and details for one link. |
| GET | `/{code}` | Redirects to the long URL. |
| DELETE | `/api/links/{code}` | Deletes one of your links (signed in). |
| GET | `/api/me/links` | All your links, newest first (signed in). |
| GET | `/api/me/stats` | Your total links and clicks (signed in). |
| POST | `/api/auth/signup` | Body `{"name", "email", "password"}`. Creates an account and signs you in. |
| POST | `/api/auth/signin` | Body `{"email", "password"}`. |
| POST | `/api/auth/logout` | Signs you out. |
| GET | `/api/auth/me` | The signed-in user, or `null`. |
| GET | `/api/auth/providers` | Which sign-in options are set up, e.g. `{"google": true}`. |
| GET | `/api/auth/google/start` | Sends you to Google to sign in. |
| GET | `/api/auth/google/callback` | Where Google sends you back. |
| GET | `/health` | Returns `{"status": "ok"}` (for Kubernetes health checks later). |

Interactive API docs are at http://localhost:8000/docs.

## Settings

These are environment variables. You can also put them in a `.env` file in the project folder (see `.env.example`).

- `DATABASE_URL`: defaults to `sqlite:///./shortener.db`. For Postgres, use a normal connection string such as `postgresql://user:pass@host:5432/dbname`. The `psycopg` driver is already in `requirements.txt`.
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`: turn on Google sign-in (see above).
- `GOOGLE_REDIRECT_URI`: optional. Defaults to the address you opened the site on plus `/api/auth/google/callback`.
- `COOKIE_SECURE`: set to `1` once the site runs on https, so the sign-in cookie is never sent over plain http.
- `BASE_URL`: the address used to build short links. Defaults to whatever address the request came in on. Set it once you have a real domain, for example `https://sho.rt`.

## Project layout

```
app/
  main.py       routes: links API, pages, redirect
  auth.py       sign up, sign in, log out, sessions, password hashing
  google.py     sign in with Google
  models.py     users, sessions and links tables
  database.py   engine and session setup
  codes.py      code generation and custom code rules
  schemas.py    request and response shapes
  static/       pages (index, signin, signup, profile), their scripts, style.css, font
tests/
  test_api.py     shortening and redirects
  test_auth.py    accounts, sessions, link ownership
  test_google.py  Google sign-in, with Google faked
```
