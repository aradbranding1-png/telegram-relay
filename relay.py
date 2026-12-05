#!/usr/bin/env python3
"""AradCRM «پل تلگرام» — runs on GitHub Actions (outside Iran).
Reads the messages waiting in the CRM, sends them with the bot, reads the bot's new updates and reports back.
Secrets of the repository: TG_TOKEN (bot token from @BotFather), CRM_URL (e.g. https://aradcrm.com/api/tg_relay.php?t=49), CRM_SECRET."""
import json, os, sys, time, urllib.request, urllib.error

TG = "https://api.telegram.org/bot" + os.environ["TG_TOKEN"] + "/"
CRM, SECRET = os.environ["CRM_URL"], os.environ["CRM_SECRET"]

def call(url, data=None, headers=None, timeout=30):
    body = json.dumps(data).encode() if data is not None else None
    h = {"Content-Type": "application/json", "User-Agent": "AradCRM-relay"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try: return json.loads(e.read().decode())
        except Exception: return {"ok": False, "description": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "description": str(e)}

def crm(data=None):
    return call(CRM, data, {"X-Relay-Secret": SECRET})

def run_once():
    me = call(TG + "getMe").get("result") or {}
    out = crm()
    if not out.get("ok"):
        print("CRM:", out); sys.exit(1)
    results = []
    for m in out.get("messages", []):
        p = {"chat_id": m["chat_id"], "text": m["text"], "disable_web_page_preview": True}
        if m.get("buttons"): p["reply_markup"] = {"inline_keyboard": m["buttons"]}
        r = call(TG + "sendMessage", p)
        if not r.get("ok") and r.get("parameters", {}).get("retry_after"):
            time.sleep(min(30, int(r["parameters"]["retry_after"]) + 1)); r = call(TG + "sendMessage", p)
        results.append({"id": m["id"], "ok": bool(r.get("ok")), "error": r.get("description", "")})
        time.sleep(0.05)  # Telegram allows about 30 messages a second
    off = int(out.get("offset") or 0)
    up = call(TG + "getUpdates", {"offset": off, "timeout": 0, "limit": 100, "allowed_updates": ["message"]})
    back = crm({"me": me, "results": results, "updates": up.get("result", []) if up.get("ok") else []})
    print("sent %d, updates %d, CRM: %s" % (len(results), len(up.get("result", []) or []), back))
    return back

if __name__ == "__main__":
    # a few rounds: replies to new links and big lists go out in the same run
    end = time.time() + int(os.environ.get("RUN_SECONDS", "240"))
    while True:
        b = run_once()
        if time.time() > end: break
        time.sleep(2 if b.get("more") else 20)
