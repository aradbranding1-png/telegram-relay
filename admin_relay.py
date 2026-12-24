#!/usr/bin/env python3
"""AradCRM «ربات تلگرام شخصی مدیران» — runs on GitHub Actions (outside Iran), in the same repository as relay.py.
Every repository secret named TG_ADMIN_<admin id> is the token of that admin's own bot (from @BotFather). For each bot it sends
the «گفتگو» messages waiting in the CRM and reports the bot's new updates (the admin's replies) back to the CRM.
Other secrets: ATG_URL (https://aradcrm.com/api/tg_admin_relay.php) and ATG_SECRET (shown on «پروفایل من» of the super admin).
Nothing of the messages is printed: the run log of a public repository shows only counts."""
import json, os, re, sys, time, uuid, urllib.request, urllib.error

SECRETS = json.loads(os.environ.get("ALL_SECRETS") or "{}") or dict(os.environ)  # GitHub: one JSON; our own server: plain variables
HOST = os.environ.get("RELAY_HOST", "")  # "server" on our own server
IDLE = float(os.environ.get("IDLE_SECONDS", "4"))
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
    # the nicely formatted form (HTML and buttons) first; if Telegram refuses it, the plain text goes
    NOTE.clear()
    x = m.get("rich") or {}
    if x.get("html"):
        r = send_as(aid, m, x["html"], {"parse_mode": "HTML"}, x.get("kb"), int(x.get("edit") or 0))
        if r.get("ok") or (r.get("parameters") or {}).get("retry_after"):
            return r
        if "not modified" in str(r.get("description", "")):
            return {"ok": True, "result": {"message_id": int(x.get("edit") or 0)}}
        if x.get("edit") and x.get("kb"):  # a photo / voice / file has no text to change: only its buttons
            r = tg(aid, "editMessageReplyMarkup", {"chat_id": m["chat_id"], "message_id": int(x["edit"]), "reply_markup": {"inline_keyboard": x["kb"]}})
            if r.get("ok") or "not modified" in str(r.get("description", "")):
                return {"ok": True, "result": {"message_id": int(x["edit"])}}
        if not m.get("text"):
            return r
        why = "rich: " + str(r.get("description", ""))[:150]
        r = send_as(aid, m, m["text"], {}, None, 0)
        NOTE["why"] = why
        return r
    return send_as(aid, m, m["text"], {}, None, 0)

def send_as(aid, m, text, extra, kb, edit):
    extra = dict(extra)
    if kb:
        extra["reply_markup"] = {"inline_keyboard": kb}
    if edit:  # another page of the same list: in place
        return tg(aid, "editMessageText", dict(extra, chat_id=m["chat_id"], message_id=edit, text=text, disable_web_page_preview=True))
    form = {k: (json.dumps(v) if isinstance(v, dict) else v) for k, v in extra.items()}
    caption = text if extra.get("parse_mode") else text[:1000]
    # a message with a picture / voice / file goes as that file, the text as its caption (the reply is on the file message)
    NOTE.clear()
    if m.get("file"):
        blob = fetch_file(m["id"])
        if blob:
            method, field = {"photo": ("sendPhoto", "photo"), "audio": ("sendDocument", "document")}.get(m.get("kind"), ("sendDocument", "document"))
            r = tg_upload(aid, method, field, dict(form, chat_id=m["chat_id"], caption=caption), m.get("name") or "file", blob)
            if not r.get("ok") and method == "sendPhoto":  # too big / odd picture: as a file
                r = tg_upload(aid, "sendDocument", "document", dict(form, chat_id=m["chat_id"], caption=caption), m.get("name") or "file", blob)
            if r.get("ok"):
                return r
            NOTE["why"] = "upload: " + str(r.get("description", ""))[:150]
    return tg(aid, "sendMessage", dict(extra, chat_id=m["chat_id"], text=text, disable_web_page_preview=True))

def button(aid, up):
    """a button under a message was pressed: «close» is done here, the rest is answered by the CRM"""
    c = up.get("callback_query")
    if not c:
        return
    x = c.get("data") == "x"
    say = {"d": "خوانده شد", "n": ""}.get(str(c.get("data") or "")[:1], "در حال آوردن پیام‌ها…")
    tg(aid, "answerCallbackQuery", {"callback_query_id": c["id"]} if x or not say else {"callback_query_id": c["id"], "text": say})
    m = c.get("message") or {}
    if x and m.get("message_id"):
        tg(aid, "deleteMessage", {"chat_id": m["chat"]["id"], "message_id": m["message_id"]})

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
        for n in range(4):  # a moment without the CRM must not lose the report of what was sent
            out = call(CRM, {"v": 2, "host": HOST, "bots": report, "final": final}, {"X-Relay-Secret": SECRET})
            if out.get("ok") or out.get("error") == "forbidden": break
            time.sleep(3 + 4 * n)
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
            up = tg(aid, "getUpdates", {"offset": int(b.get("offset") or 0), "timeout": 0, "limit": 100, "allowed_updates": ["message", "edited_message", "message_reaction", "callback_query"]})
            if up.get("ok"):
                report[aid]["updates"] = up.get("result", [])
                for u in report[aid]["updates"]:
                    forward_file(aid, u)
                    button(aid, u)
                got += len(report[aid]["updates"])
        busy = out.get("more") or any(r["results"] or r["updates"] for r in report.values())
        time.sleep(1 if busy else IDLE)
    print("bots %d, sent %d, updates %d" % (len(BOTS), sent, got))

if __name__ == "__main__":
    main()
