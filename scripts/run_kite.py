#!/usr/bin/env python3
"""
One command for LIVE real data:  python3 scripts/run_kite.py
(add --once to fetch a single snapshot and exit)

1. Reads your Kite key + secret from the file .env.kite (in the repo folder):
       KITE_API_KEY=xxxxxxxx
       KITE_API_SECRET=xxxxxxxx
   This file is in .gitignore - it never goes to GitHub. Never paste it in chat.
2. Once a day it opens the Kite login. After you log in, Kite sends you to your
   redirect URL; copy that whole URL from the browser and paste it here.
   The access token is saved in .kite_token.json (also git-ignored) and reused
   until it expires (Kite tokens expire every morning).
3. Loads every F&O stock once (~2-3 min), then updates price, volume and OI
   every 20 seconds until 15:35, writing data/orderblock.live.json
   (git-ignored). It also serves the site at http://localhost:8000 so you can
   open http://localhost:8000/orderblock.html - keep this window open.

Needs:  pip install requests
"""
import hashlib
import json
import os
import subprocess
import sys
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
ENV_TEMPLATE = """# Kite Connect app (developers.kite.trade)
KITE_API_KEY=
KITE_API_SECRET=

# Optional: show live data on the website, family only (Firebase - see README in PR)
FIREBASE_API_KEY=
FIREBASE_DB_URL=
FIREBASE_WRITER_EMAIL=
FIREBASE_WRITER_PASSWORD=
# your Google e-mail(s): see the Requests panel and approve people
ADMIN_EMAILS=
# comma separated Google e-mails approved automatically every morning (family)
FAMILY_EMAILS=
"""
ENV = ROOT / ".env.kite"
TOKEN = ROOT / ".kite_token.json"
OUT = ROOT / "data" / "orderblock.live.json"
IST = timezone(timedelta(hours=5, minutes=30))

try:
    import requests
except ImportError:
    sys.exit("requests missing - run:  pip install requests")


def env_values():
    vals = {}
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def print_rules():
    """
    Realtime Database rules:
      ob/        live board  - read: approved members (allowed/<email>) ; write: the laptop writer
      scorecard/ A+ scorecard (live + backtest) - read: admin only ; write: the server writer
      allowed/   approvals   - read own entry (or admin) ; write: admin or writer
      requests/  access asks - each signed-in user writes only their own ; admin reads all
      journal/   trading journal - each user reads/writes only their own
      profiles/  avatar, name, preferences - each user reads/writes only their own
    """
    vals = env_values()
    admins = [e.strip().lower() for e in vals.get("ADMIN_EMAILS", "").split(",") if e.strip()]
    writer = vals.get("FIREBASE_WRITER_EMAIL", "").strip().lower()
    if not admins or not writer:
        sys.exit("Fill ADMIN_EMAILS and FIREBASE_WRITER_EMAIL in .env.kite first.")
    admin = "(" + " || ".join(f"auth.token.email === '{e}'" for e in admins) + ")"
    me = "auth.token.email.toLowerCase().replace('.', ',')"
    verified = "auth != null && auth.token.email_verified === true"
    rules = {"rules": {
        ".read": False, ".write": False,
        "kite": {
            "request": {".read": f"auth != null && auth.token.email === '{writer}'",
                        ".write": f"({verified} && {admin}) || (auth != null && auth.token.email === '{writer}')"},
            "status": {".read": f"{verified} && {admin}",
                       ".write": f"auth != null && auth.token.email === '{writer}'"}},
        "preview_ticks": {".read": True, ".write": f"auth != null && auth.token.email === '{writer}'"},
        "preview": {".read": True, ".write": f"auth != null && auth.token.email === '{writer}'"},
        "ob": {
            ".read": f"{verified} && root.child('allowed').child({me}).val() === true",
            ".write": f"auth != null && auth.token.email === '{writer}'"},
        # A+ scorecard: only the admin can read it (live results written by the server, backtest by the server too)
        "scorecard": {
            ".read": f"{verified} && {admin}",
            ".write": f"auth != null && auth.token.email === '{writer}'"},
        "allowed": {
            ".read": f"{verified} && {admin}",
            ".write": f"({verified} && {admin}) || (auth != null && auth.token.email === '{writer}')",
            "$e": {".read": f"{verified} && {me} === $e"}},
        "requests": {
            ".read": f"{verified} && {admin}",
            "$uid": {
                ".write": f"({verified} && auth.uid === $uid && (!data.exists() || newData.child('status').val() === data.child('status').val())) || ({verified} && {admin})",
                ".validate": "newData.hasChildren(['name', 'phone', 'email', 'ts', 'status'])",
                "name": {".validate": "newData.isString() && newData.val().length <= 60"},
                "phone": {".validate": "newData.isString() && newData.val().length <= 15"},
                "email": {".validate": "newData.isString() && newData.val() === auth.token.email || " + admin},
                "status": {".validate": "newData.val() === 'pending' || " + admin},
                "ts": {".validate": "newData.isNumber()"},
                "$other": {".validate": False}}},
        # each signed-in member keeps their own trading journal and profile; nobody else can read them
        "journal": {
            "$uid": {".read": f"{verified} && auth.uid === $uid",
                     ".write": f"{verified} && auth.uid === $uid"}},
        "profiles": {
            "$uid": {".read": f"{verified} && auth.uid === $uid",
                     ".write": f"{verified} && auth.uid === $uid"}}}}
    print("\nCopy everything below into Firebase console > Realtime Database > Rules, then Publish:\n")
    print(json.dumps(rules, indent=2))


def load_env():
    if not ENV.exists():
        ENV.write_text(ENV_TEMPLATE)
        sys.exit(f"Created {ENV.name}. Put your Kite API key and secret in it, then run again.")
    vals = env_values()
    if not vals.get("KITE_API_KEY") or not vals.get("KITE_API_SECRET"):
        sys.exit(f"Fill KITE_API_KEY and KITE_API_SECRET in {ENV.name}, then run again.")
    return vals["KITE_API_KEY"], vals["KITE_API_SECRET"]


def token_valid(api_key, tok):
    r = requests.get("https://api.kite.trade/user/profile",
                     headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{tok}"}, timeout=15)
    return r.status_code == 200


def cached_token(api_key):
    if not TOKEN.exists():
        return None
    try:
        data = json.loads(TOKEN.read_text())
    except ValueError:
        return None
    if data.get("api_key") != api_key or not data.get("access_token"):
        return None
    return data["access_token"] if token_valid(api_key, data["access_token"]) else None


def login(api_key, api_secret):
    url = f"https://kite.zerodha.com/connect/login?v=3&api_key={api_key}"
    print("\nOpening Kite login. If the browser doesn't open, visit:\n  " + url)
    try:
        webbrowser.open(url)
    except Exception:
        pass
    raw = input("\nAfter logging in, paste the FULL URL you were redirected to (or just the request_token):\n> ").strip()
    req = parse_qs(urlparse(raw).query).get("request_token", [raw])[0]
    try:
        tok = exchange(api_key, api_secret, req)
    except RuntimeError as e:
        sys.exit(str(e))
    print("Logged in. Token saved for today.")
    return tok


def exchange(api_key, api_secret, request_token):
    """request_token (from the Kite login redirect) -> access_token, cached in .kite_token.json"""
    checksum = hashlib.sha256((api_key + request_token + api_secret).encode()).hexdigest()
    r = requests.post("https://api.kite.trade/session/token",
                      data={"api_key": api_key, "request_token": request_token, "checksum": checksum},
                      headers={"X-Kite-Version": "3"}, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Kite login failed ({r.status_code}): {r.text[:300]}")
    tok = r.json()["data"]["access_token"]
    TOKEN.write_text(json.dumps({"api_key": api_key, "access_token": tok,
                                 "created": datetime.now(IST).isoformat()}))
    return tok


def serve():
    """Serve the repo folder on http://localhost:8000 in the background."""
    import functools
    import http.server
    import threading
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    handler.log_message = lambda *a, **k: None
    try:
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 8000), handler)
    except OSError:
        print("(port 8000 busy - assuming the site is already being served)")
        return
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = "http://localhost:8000/orderblock.html"
    print("Terminal: " + url)
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main():
    if "--rules" in sys.argv:
        print_rules()
        return
    once = "--once" in sys.argv
    api_key, api_secret = load_env()
    tok = cached_token(api_key) or login(api_key, api_secret)
    env = dict(os.environ)
    env.update({k: v for k, v in env_values().items() if v})
    env.update(KITE_API_KEY=api_key, KITE_ACCESS_TOKEN=tok)
    cmd = [sys.executable, str(ROOT / "scripts" / "orderblock_engine.py"),
           "--source", "kite", "--out", str(OUT), "--debug"]
    if once:
        print("\nFetching one snapshot from Kite (about 2-3 minutes)...")
        code = subprocess.call(cmd, env=env)
        if code:
            sys.exit(code)
        print(f"\nDone -> {OUT.relative_to(ROOT)}")
        serve()
        input("Press Enter to stop the local site...")
        return
    serve()
    print("\nGoing LIVE. First load takes ~2-3 minutes, then updates every 20s.\n")
    try:
        sys.exit(subprocess.call(cmd + ["--live"], env=env))
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
