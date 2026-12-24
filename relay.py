#!/usr/bin/env python3
"""AradCRM «پل تلگرام» — runs on GitHub Actions (outside Iran).
Reads the messages waiting in the CRM, sends them with the bot, reads the bot's new updates and reports back.
Secrets of the repository: TG_TOKEN (bot token from @BotFather), CRM_URL (e.g. https://aradcrm.com/api/tg_relay.php?t=49), CRM_SECRET."""
import json, os, sys, time, uuid, urllib.request, urllib.error

VERSION = "3"  # 2: attachments (photos and files), 3: other keyboards (share my number)

TG = "https://api.telegram.org/bot" + os.environ["TG_TOKEN"] + "/"
CRM, SECRET = os.environ["CRM_URL"], os.environ["CRM_SECRET"]
HOST = os.environ.get("RELAY_HOST", "")  # "server" on our own server
IDLE = float(os.environ.get("IDLE_SECONDS", "20"))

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
    for n in range(4 if HOST else 1):  # a moment without the CRM must not lose the report of what was sent
        out = call(CRM, data, {"X-Relay-Secret": SECRET, "X-Relay-Version": VERSION, "X-Relay-Host": HOST})
        if out.get("ok") or out.get("error") == "forbidden": break
        time.sleep(3 + 4 * n)
    return out

def crm_file(mid):
    """the bytes of an attachment of message mid (None when it can't be read)"""
    url = CRM + ("&" if "?" in CRM else "?") + "f=%d" % mid
    req = urllib.request.Request(url, headers={"X-Relay-Secret": SECRET, "X-Relay-Version": VERSION, "User-Agent": "AradCRM-relay"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()
    except Exception as e:
        print("file %d: %s" % (mid, e)); return None

def upload(method, fields, field, name, data):
    """multipart/form-data POST to Telegram (a new file)"""
    b = uuid.uuid4().hex
    body = b""
    for k, v in fields.items():
        body += ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (b, k, v)).encode()
    body += ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n' % (b, field, name.replace('"', ""))).encode()
    body += data + ("\r\n--%s--\r\n" % b).encode()
    req = urllib.request.Request(TG + method, data=body, headers={"Content-Type": "multipart/form-data; boundary=" + b, "User-Agent": "AradCRM-relay"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try: return json.loads(e.read().decode())
        except Exception: return {"ok": False, "description": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "description": str(e)}

FILE_IDS = {}  # the same attachment to many people: uploaded once, then sent by its file_id

def send_file(m):
    f = m["file"]; photo = bool(f.get("photo")); method = "sendPhoto" if photo else "sendDocument"; field = "photo" if photo else "document"
    p = {"chat_id": m["chat_id"]}
    if m.get("text"): p["caption"] = m["text"][:1000]
    if f["key"] in FILE_IDS:
        p[field] = FILE_IDS[f["key"]]; return call(TG + method, p)
    data = crm_file(m["id"])
    if data is None: return {"ok": False, "description": "could not read the file from the CRM"}
    r = upload(method, p, field, f.get("name") or "file", data)
    if r.get("ok"):
        x = r["result"].get(field)
        fid = (x[-1] if isinstance(x, list) and x else x or {}).get("file_id")
        if fid: FILE_IDS[f["key"]] = fid
    return r

def run_once():
    me = call(TG + "getMe").get("result") or {}
    out = crm()
    if not out.get("ok"):
        print("CRM:", out); sys.exit(1)
    results = []
    for m in out.get("messages", []):
        if m.get("file"):
            r = send_file(m)
            if not r.get("ok") and r.get("parameters", {}).get("retry_after"):
                time.sleep(min(30, int(r["parameters"]["retry_after"]) + 1)); r = send_file(m)
        else:
            p = {"chat_id": m["chat_id"], "text": m["text"], "disable_web_page_preview": True}
            if m.get("buttons"): p["reply_markup"] = {"inline_keyboard": m["buttons"]}
            if m.get("markup"): p["reply_markup"] = m["markup"]
            r = call(TG + "sendMessage", p)
            if not r.get("ok") and r.get("parameters", {}).get("retry_after"):
                time.sleep(min(30, int(r["parameters"]["retry_after"]) + 1)); r = call(TG + "sendMessage", p)
        results.append({"id": m["id"], "ok": bool(r.get("ok")), "error": r.get("description", "")})
        time.sleep(0.05)  # Telegram allows about 30 messages a second
    off = int(out.get("offset") or 0)
    up = call(TG + "getUpdates", {"offset": off, "timeout": 0, "limit": 100, "allowed_updates": ["message"]})
    back = crm({"me": me, "results": results, "updates": up.get("result", []) if up.get("ok") else []})
    if results or up.get("result") or not HOST:  # on our own server only what happened is logged
        print("sent %d, updates %d, CRM: %s" % (len(results), len(up.get("result", []) or []), back))
    return back

if __name__ == "__main__":
    # a few rounds: replies to new links and big lists go out in the same run
    end = time.time() + int(os.environ.get("RUN_SECONDS", "240"))
    while True:
        b = run_once()
        if time.time() > end: break
        time.sleep(2 if b.get("more") else IDLE)
