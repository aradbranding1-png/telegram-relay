#!/usr/bin/env python3
"""AradCRM «ربات تلگرام شخصی مدیران» — runs on GitHub Actions (outside Iran), in the same repository as relay.py.
Every repository secret named TG_ADMIN_<admin id> is the token of that admin's own bot (from @BotFather). For each bot it sends
the «گفتگو» messages waiting in the CRM and reports the bot's new updates (the admin's replies) back to the CRM.
Other secrets: ATG_URL (https://aradcrm.com/api/tg_admin_relay.php) and ATG_SECRET (shown on «پروفایل من» of the super admin).
Nothing of the messages is printed: the run log of a public repository shows only counts."""
import json, os, re, sys, time, urllib.request, urllib.error

SECRETS = json.loads(os.environ.get("ALL_SECRETS") or "{}")
BOTS = {k[len("TG_ADMIN_"):]: v for k, v in SECRETS.items() if re.fullmatch(r"TG_ADMIN_\d+", k) and v}
CRM, SECRET = os.environ["ATG_URL"], os.environ["ATG_SECRET"]

def call(url, data=None, headers=None, timeout=30):
    body = json.dumps(data).encode() if data is not None else None
    h = {"Content-Type": "application/json", "User-Agent": "AradCRM-admin-relay"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try: return json.loads(e.read().decode())
        except Exception: return {"ok": False, "description": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "description": type(e).__name__}

def tg(aid, method, data):
    return call("https://api.telegram.org/bot" + BOTS[aid] + "/" + method, data)

def main():
    if not BOTS:
        print("no TG_ADMIN_* secrets"); return
    me = {aid: (tg(aid, "getMe", {}).get("result") or {}) for aid in BOTS}
    report = {aid: {"me": me[aid], "results": [], "updates": []} for aid in BOTS}
    end = time.time() + int(os.environ.get("RUN_SECONDS", "290"))
    sent = got = 0
    while True:
        final = time.time() > end  # the last call only reports: nothing is handed out that this run would not send
        out = call(CRM, {"bots": report, "final": final}, {"X-Relay-Secret": SECRET})
        if not out.get("ok"):
            print("CRM error"); sys.exit(1)
        report = {aid: {"me": me[aid], "results": [], "updates": []} for aid in BOTS}
        if final:
            break
        for aid, b in (out.get("bots") or {}).items():
            if aid not in BOTS: continue
            for m in b.get("messages", []):
                p = {"chat_id": m["chat_id"], "text": m["text"], "disable_web_page_preview": True}
                r = tg(aid, "sendMessage", p)
                if not r.get("ok") and (r.get("parameters") or {}).get("retry_after"):
                    time.sleep(min(30, int(r["parameters"]["retry_after"]) + 1)); r = tg(aid, "sendMessage", p)
                report[aid]["results"].append({"id": m["id"], "ok": bool(r.get("ok")), "error": "" if r.get("ok") else str(r.get("description", ""))[:200],
                                               "tg_mid": ((r.get("result") or {}).get("message_id") or 0)})
                sent += 1
            up = tg(aid, "getUpdates", {"offset": int(b.get("offset") or 0), "timeout": 0, "limit": 100, "allowed_updates": ["message"]})
            if up.get("ok"):
                report[aid]["updates"] = up.get("result", [])
                got += len(report[aid]["updates"])
        busy = out.get("more") or any(r["results"] or r["updates"] for r in report.values())
        time.sleep(1 if busy else 4)
    print("bots %d, sent %d, updates %d" % (len(BOTS), sent, got))

if __name__ == "__main__":
    main()
