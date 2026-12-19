#!/usr/bin/env python3
"""AradCRM «ربات تلگرام شخصی مدیران» — runs on GitHub Actions (outside Iran), in the same repository as relay.py.
Every repository secret named TG_ADMIN_<admin id> is the token of that admin's own bot (from @BotFather). For each bot it sends
the «گفتگو» messages waiting in the CRM and reports the bot's new updates (the admin's replies) back to the CRM.
Other secrets: ATG_URL (https://aradcrm.com/api/tg_admin_relay.php) and ATG_SECRET (shown on «پروفایل من» of the super admin).
Nothing of the messages is printed: the run log of a public repository shows only counts."""
import json, os, re, sys, time, uuid, urllib.request, urllib.error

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

def fetch_file(oid):
    req = urllib.request.Request(CRM, data=json.dumps({"file": oid}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "AradCRM-admin-relay", "X-Relay-Secret": SECRET})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()
    except Exception as e:
        NOTE["why"] = "fetch: %s %s" % (type(e).__name__, getattr(e, "code", ""))
        return None

NOTE = {}

def tg_upload(aid, method, field, fields, name, blob):
    b = uuid.uuid4().hex; parts = []
    for k, v in fields.items():
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (b, k, v)).encode())
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n" % (b, field, name)).encode() + blob + b"\r\n")
    parts.append(("--%s--\r\n" % b).encode())
    req = urllib.request.Request("https://api.telegram.org/bot" + BOTS[aid] + "/" + method, data=b"".join(parts), method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=" + b, "User-Agent": "AradCRM-admin-relay"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try: return json.loads(e.read().decode())
        except Exception: return {"ok": False, "description": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "description": type(e).__name__}

def send(aid, m):
    # a message with a picture / voice / file goes as that file, the text as its caption (the reply is on the file message)
    NOTE.clear()
    if m.get("file"):
        blob = fetch_file(m["id"])
        if blob:
            method, field = {"photo": ("sendPhoto", "photo"), "audio": ("sendDocument", "document")}.get(m.get("kind"), ("sendDocument", "document"))
            r = tg_upload(aid, method, field, {"chat_id": m["chat_id"], "caption": m["text"][:1000]}, m.get("name") or "file", blob)
            if not r.get("ok") and method == "sendPhoto":  # too big / odd picture: as a file
                r = tg_upload(aid, "sendDocument", "document", {"chat_id": m["chat_id"], "caption": m["text"][:1000]}, m.get("name") or "file", blob)
            if r.get("ok"):
                return r
            NOTE["why"] = "upload: " + str(r.get("description", ""))[:150]
    return tg(aid, "sendMessage", {"chat_id": m["chat_id"], "text": m["text"], "disable_web_page_preview": True})

def forward_file(aid, up):
    """a voice / picture / file the admin sent as a reply: its bytes go to the CRM before the message is reported"""
    m = up.get("message") or {}
    if not m.get("reply_to_message"):
        return
    f = next((m[k] for k in ("voice", "audio", "video", "video_note", "animation", "document") if m.get(k)), None)
    if not f and m.get("photo"):
        f = m["photo"][-1]
    if not f or int(f.get("file_size") or 0) > 20 * 1024 * 1024:
        return
    try:
        path = tg(aid, "getFile", {"file_id": f["file_id"]})["result"]["file_path"]
        with urllib.request.urlopen("https://api.telegram.org/file/bot" + BOTS[aid] + "/" + path, timeout=90) as r:
            blob = r.read()
        req = urllib.request.Request(CRM, data=blob, method="POST",
                                     headers={"Content-Type": "application/octet-stream", "User-Agent": "AradCRM-admin-relay",
                                              "X-Relay-Secret": SECRET, "X-Atg-Upload": aid + ":" + f["file_unique_id"]})
        urllib.request.urlopen(req, timeout=120).read()
    except Exception as e:
        print("file not forwarded:", type(e).__name__)  # never the address: it holds the bot token

def main():
    if not BOTS:
        print("no TG_ADMIN_* secrets"); return
    me = {aid: (tg(aid, "getMe", {}).get("result") or {}) for aid in BOTS}
    # the «menu» button beside the message box: the commands the bot understands (set again every run, harmless)
    for aid in BOTS:
        tg(aid, "setMyCommands", {"commands": [
            {"command": "pending", "description": "پیام‌های بی‌پاسخ (آخرین پیام هر نفر)"},
            {"command": "list", "description": "فهرست کوتاه بی‌پاسخ‌ها"},
            {"command": "reports", "description": "گزارش‌های اجرایی امروز"},
            {"command": "stats", "description": "آمار امروز"},
            {"command": "approve", "description": "درخواست‌های در انتظار تأیید"},
            {"command": "find", "description": "جست‌وجوی شخص (نام یا موبایل)"},
            {"command": "send", "description": "پیام سریع به یک نفر"},
            {"command": "channel", "description": "پیام به کانال"},
            {"command": "stop", "description": "قطع اتصال این ربات"},
        ]})
        tg(aid, "setChatMenuButton", {"menu_button": {"type": "commands"}})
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
                r = send(aid, m)
                if not r.get("ok") and (r.get("parameters") or {}).get("retry_after"):
                    time.sleep(min(30, int(r["parameters"]["retry_after"]) + 1)); r = send(aid, m)
                report[aid]["results"].append({"id": m["id"], "ok": bool(r.get("ok")), "error": "" if r.get("ok") else str(r.get("description", ""))[:200],
                                               "tg_mid": ((r.get("result") or {}).get("message_id") or 0), "note": NOTE.get("why", "")})
                sent += 1
            up = tg(aid, "getUpdates", {"offset": int(b.get("offset") or 0), "timeout": 0, "limit": 100, "allowed_updates": ["message", "edited_message", "message_reaction"]})
            if up.get("ok"):
                report[aid]["updates"] = up.get("result", [])
                for u in report[aid]["updates"]:
                    forward_file(aid, u)
                got += len(report[aid]["updates"])
        busy = out.get("more") or any(r["results"] or r["updates"] for r in report.values())
        time.sleep(1 if busy else 4)
    print("bots %d, sent %d, updates %d" % (len(BOTS), sent, got))

if __name__ == "__main__":
    main()
