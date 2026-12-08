#!/usr/bin/env python3
"""
Runs on the cloud server (Lightsail) all the time, as a systemd service.

Every weekday:
  08:50  status -> "waiting for Kite login"
         You open dropouttraders.in/kite-login.html on your phone and log in to Kite.
         That page drops the short-lived request_token into Firebase (/kite/request).
  ...    This daemon picks it up, exchanges it for an access token with the API secret
         (which never leaves this server), and starts the live engine.
  15:35  engine stops by itself; status -> "closed". Sleeps till the next morning.

If no login arrives by 15:15 (holiday / day off) the day is skipped.
Logs:  journalctl -u orderblock -f
"""
import os
import sys
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import orderblock_engine as ob  # noqa: E402
import run_kite as rk           # noqa: E402

IST = ob.IST
OUT = ROOT / "data" / "orderblock.live.json"
WAKE = (8, 50)          # start waiting for login
GIVE_UP = (15, 15)      # no login by then -> skip the day


def log(*a):
    print(datetime.now(IST).strftime("%H:%M:%S"), *a, flush=True)


def minutes(now):
    return now.hour * 60 + now.minute


class Daemon:
    def __init__(self):
        self.env = rk.env_values()
        for k, v in self.env.items():
            if v:
                os.environ[k] = v
        self.api_key = self.env.get("KITE_API_KEY")
        self.secret = self.env.get("KITE_API_SECRET")
        if not self.api_key or not self.secret:
            sys.exit("KITE_API_KEY / KITE_API_SECRET missing in .env.kite")
        self.fb = ob.FirebasePush.from_env()
        if not self.fb:
            sys.exit("Firebase settings missing in .env.kite - the phone login needs them")
        self.last_status = None

    def status(self, state, msg=""):
        if (state, msg) == self.last_status:
            return
        self.last_status = (state, msg)
        log(f"[{state}] {msg}")
        try:
            self.fb.put("kite/status", {"state": state, "msg": msg,
                                        "updated": datetime.now(IST).isoformat()})
        except Exception as e:
            log("status push failed:", e)

    def wait_for_login(self, day_start):
        """Poll /kite/request until a fresh, unused token for today shows up."""
        self.status("waiting", "Phone se Kite login karo - dropouttraders.in/kite-login.html")
        while True:
            now = datetime.now(IST)
            if minutes(now) >= GIVE_UP[0] * 60 + GIVE_UP[1]:
                return None
            try:
                req = self.fb.get("kite/request") or {}
            except Exception as e:
                log("read failed:", e)
                req = {}
            ts = req.get("ts") or 0
            if req.get("token") and not req.get("used") and ts / 1000 >= day_start.timestamp():
                self.fb.put("kite/request/used", True)
                return req["token"]
            time.sleep(5)

    def run_day(self, now):
        day_start = now.replace(hour=6, minute=0, second=0, microsecond=0)
        tok = rk.cached_token(self.api_key)
        while not tok:
            req = self.wait_for_login(day_start)
            if not req:
                self.status("skipped", "Aaj login nahi hua - kal subah phir try karenge")
                return
            try:
                tok = rk.exchange(self.api_key, self.secret, req)
            except Exception as e:
                self.status("error", f"Kite login fail: {e}. Phone se dobara login karo.")
                time.sleep(3)
        if ob.refresh_nifty500():                 # pick up NSE's latest Nifty 500 list
            ob.NIFTY500 = ob.load_nifty500(); ob.SECTOR_OF.update(ob.NIFTY500)
        os.environ["KITE_ACCESS_TOKEN"] = tok
        self.status("starting", "Login ho gaya - saare F&O stocks load ho rahe hain (2-3 min)")
        try:
            ob.run_live(str(OUT), every=int(self.env.get("LIVE_EVERY") or 30))
            self.status("closed", "Market band - aaj ka board save ho gaya")
        except Exception as e:
            log(traceback.format_exc())
            msg = str(e)
            if "403" in msg or "TokenException" in msg or "Incorrect `api_key` or `access_token`" in msg:
                rk.TOKEN.unlink(missing_ok=True)
                self.status("error", "Kite session expire / permission issue - phone se dobara login karo")
            else:
                self.status("error", f"Engine ruk gaya: {msg[:200]} - 30 sec mein retry")
            time.sleep(30)

    def loop(self):
        log("orderblock daemon started")
        while True:
            now = datetime.now(IST)
            m = minutes(now)
            if now.weekday() < 5 and WAKE[0] * 60 + WAKE[1] <= m < 15 * 60 + 30:
                self.run_day(now)
                if self.last_status and self.last_status[0] == "error":
                    continue                      # retry within market hours
                nxt = (now + timedelta(days=1)).replace(hour=WAKE[0], minute=WAKE[1], second=0)
            else:
                nxt = now.replace(hour=WAKE[0], minute=WAKE[1], second=0, microsecond=0)
                if m >= WAKE[0] * 60 + WAKE[1]:
                    nxt += timedelta(days=1)
                if now.weekday() >= 5 or self.last_status is None:
                    self.status("sleeping", f"Next: {nxt:%a %d %b, %H:%M}")
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
            time.sleep(max(30, min(600, (nxt - datetime.now(IST)).total_seconds())))


if __name__ == "__main__":
    Daemon().loop()
