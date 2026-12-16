# ApnaShopStore — v6 (lappywala-style UI + customer accounts + cart → COD + Email OTP order)
# Vercel serverless API. One file. Reuses MongoDB from the same env as v2.
import json
import base64
import os
import re
import time
import urllib.request
from urllib.parse import quote
import uuid
import secrets
import datetime as dt

from flask import (
    Flask, request, redirect, render_template_string, session, make_response,
)


class _SrvSession(dict):
    """Server-side session: cookie me SIRF opaque sid — koi data nahi.
    Saara data (uid/admin) MongoDB sessions collection me,30 din tak."""

    def __init__(self):
        super().__init__()
        self.sid = None
        self.dirty = False

    def __setitem__(self, k, v):
        super().__setitem__(k, v)
        self.dirty = True

    def pop(self, k, default=None):
        if k in self:
            self.dirty = True
        return super().pop(k, default)

    def clear(self):
        self.dirty = True
        super().clear()

    def load(self, data, sid):
        super().update(data)
        self.sid = sid
        self.dirty = False

    def reset(self):
        super().clear()
        self.sid = None
        self.dirty = False


session = _SrvSession()
from pymongo import MongoClient
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

SESSION_DAYS = 30
SESSION_COOKIE = "sid"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def to_ist(x):
    """Naive UTC datetime (storage) -> IST. Aware datetime -> convert."""
    if x is None:
        return None
    if not isinstance(x, dt.datetime):
        return x
    if x.tzinfo is None:
        x = x.replace(tzinfo=dt.timezone.utc)
    return x.astimezone(IST)


def fmt_ist(x, fmt):
    try:
        return to_ist(x).strftime(fmt)
    except Exception:
        return ""


@app.before_request
def _srv_session_load():
    session.reset()
    try:
        sid = request.cookies.get(SESSION_COOKIE) or ""
        if not sid or len(sid) > 100:
            return
        doc = db().sessions.find_one({"sid": sid})
        if not doc:
            return
        exp = doc.get("exp")
        if not exp or exp < dt.datetime.utcnow():
            db().sessions.delete_one({"sid": sid})
            return
        data = {}
        if doc.get("uid"):
            data["uid"] = doc["uid"]
        if doc.get("admin") is True:
            data["admin"] = True
        if doc.get("admin_email"):
            data["admin_email"] = doc["admin_email"]
        if doc.get("store"):
            data["store"] = doc["store"]
        session.load(data, sid)
    except Exception as e:
        print("sess-load:", repr(e))


@app.after_request
def _srv_session_save(resp):
    try:
        if not session.dirty:
            return resp
        if not dict(session):
            if session.sid:
                try:
                    db().sessions.delete_one({"sid": session.sid})
                except Exception:
                    pass
            resp.delete_cookie(SESSION_COOKIE, path="/")
            session.reset()
            return resp
        if not session.sid:
            import secrets as _secrets
            session.sid = _secrets.token_urlsafe(32)
        now = dt.datetime.utcnow()
        db().sessions.update_one(
            {"sid": session.sid},
            {"$set": {"sid": session.sid,
                      "uid": session.get("uid"),
                      "admin": bool(session.get("admin")),
                      "admin_email": session.get("admin_email") or "",
                      "store": session.get("store") or "",
                      "exp": now + dt.timedelta(days=SESSION_DAYS),
                      "updated": now}},
            upsert=True)
        https = (request.is_secure
                 or request.headers.get("X-Forwarded-Proto", "") == "https")
        resp.set_cookie(SESSION_COOKIE, session.sid,
                        max_age=SESSION_DAYS * 24 * 3600,
                        httponly=True, samesite="Lax", secure=bool(https),
                        path="/")
        session.dirty = False
    except Exception as e:
        print("sess-save:", repr(e))
    return resp
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret")

MONGO_URI = os.environ.get("MONGODB_URI", "")
MONGO_DB = os.environ.get("MONGODB_DB", "harsh_electric")
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@harsh.in")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "harsh@123")
ADMIN_EMAIL2 = (os.environ.get("ADMIN_EMAIL2") or "").strip()
ADMIN_PASSWORD2 = (os.environ.get("ADMIN_PASSWORD2") or "").strip()

SHOP = "ApnaShopStore"
SHOP_H = "ApnaShopStore"
SHOP_NAME = "ApnaShopStore"
TAGLINE = "Watch & Appliances ka ghar"
ADDR = "Harsh Electric & Watch House, Kako, Bibipur, Bihar — 804418"
MAPS = "https://maps.google.com/?q=63H7%2B9GF%2C+Kako%2C+Bibipur%2C+Bihar+804418"
WA_NUMBER = "919135025744"        # buy orders yahin aayenge
WA_PRETTY = "+91 91350 25744"
SUP_EMAIL = "admin@harsh.in"
SUP_HOURS = "11:00 AM - 7:00 PM"

def get_cats():
    """Saari categories: KNOWN (skip jo delete hui) + custom DB (skip hidden) + legacy product cats."""
    out, seen = [], set()
    hid = set()
    try:
        hid = {str(c.get("name") or "").lower()
               for c in db().categories.find({"hidden": True}, {"name": 1})}
    except Exception:
        pass
    for c in KNOWN_CATS:
        if c.lower() in hid:
            continue
        out.append({"name": c, "emoji": CAT_EMOJI.get(c.lower(), "\U0001f4e6")})
        seen.add(c.lower())
    try:
        for c in db().categories.find({"hidden": {"$ne": True}}).sort("created_at", 1):
            nm = re.sub(r"\s+", " ", str(c.get("name") or "")).strip()
            if not nm or nm.lower() in seen:
                continue
            out.append({"name": nm, "emoji": str(c.get("emoji") or "\U0001f4e6")[:8]})
            seen.add(nm.lower())
    except Exception:
        pass
    try:
        for p in db().products.find({}, {"category": 1}):
            nm = re.sub(r"\s+", " ", str(p.get("category") or "")).strip()
            if nm and nm.lower() not in seen:
                out.append({"name": nm, "emoji": CAT_EMOJI.get(nm.lower(), "\U0001f4e6")})
                seen.add(nm.lower())
    except Exception:
        pass
    return out


KNOWN_CATS = ["Watches", "LED Lights", "Fans", "Clocks"]
CAT_EMOJI = {"watches": "\u231a", "led lights": "\U0001f4a1", "fans": "\U0001f300",
             "clocks": "\u23f0", "general": "\U0001f4e6"}

_client = None
_db = None


def db():
    global _client, _db
    if _db is None:
        if not MONGO_URI:
            raise RuntimeError("MONGODB_URI set nahi hai")
        _client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=6000)
        _db = _client[MONGO_DB]
    return _db


def ok(s):
    return bool(re.fullmatch(r"[0-9A-Za-z._%+-]+@[0-9A-Za-z.-]+\.[A-Za-z]{2,}", s or ""))


def seed_once():
    try:
        d = db()
        if d.meta.find_one({"_id": "seeded"}) is None:
            now = dt.datetime.utcnow()
            d.products.insert_many([
                {"id": uuid.uuid4().hex, "name": "LED Strip Light (5m)",
                 "price": 399, "mrp": 599, "image": "",
                 "images": ["data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='600' height='400'%3E%3Crect width='100%25' height='100%25' fill='%232196f3'/%3E%3Ctext x='50%25' y='54%25' font-family='Arial' font-size='46' fill='white' text-anchor='middle'%3ELED%3C/text%3E%3C/svg%3E"],
                 "category": "LED Lights", "rating": 4, "status": "available",
                 "desc": "5 meter RGB remote wala strip — TV, shelf, room ke liye perfect",
                 "created_at": now},
                {"id": uuid.uuid4().hex, "name": "Standing Fan (1200 mm)",
                 "price": 1299, "mrp": 1799, "image": "",
                 "images": ["data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='600' height='400'%3E%3Crect width='100%25' height='100%25' fill='%2300b894'/%3E%3Ctext x='50%25' y='54%25' font-family='Arial' font-size='42' fill='white' text-anchor='middle'%3EFAN%3C/text%3E%3C/svg%3E"],
                 "category": "Fans", "rating": 5, "status": "available",
                 "desc": "High-speed motor,3-speed control, ISI marked,2-year warranty",
                 "created_at": now},
                {"id": uuid.uuid4().hex, "name": "Designer Wall Clock",
                 "price": 249, "mrp": 399, "image": "",
                 "images": ["data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='600' height='400'%3E%3Crect width='100%25' height='100%25' fill='%236c5ce7'/%3E%3Ctext x='50%25' y='54%25' font-family='Arial' font-size='42' fill='white' text-anchor='middle'%3ECLOCK%3C/text%3E%3C/svg%3E"],
                 "category": "Clocks", "rating": 4, "status": "oos",
                 "desc": "Silent sweep movement, premium finish — abhi stock mein nahi",
                 "created_at": now},
            ])
            d.meta.insert_one({"_id": "seeded", "at": now})
        # one-time-ish migration: legacy docs without category -> guess from name
        try:
            for p in d.products.find({"category": {"$exists": False}}):
                n = (p.get("name") or "").lower()
                if "led" in n or "bulb" in n or "strip" in n:
                    cat = "LED Lights"
                elif "fan" in n:
                    cat = "Fans"
                elif "clock" in n:
                    cat = "Clocks"
                elif "watch" in n:
                    cat = "Watches"
                else:
                    cat = "General"
                d.products.update_one({"_id": p["_id"]}, {"$set": {"category": cat}})
        except Exception as e:
            print("cat-migration:", repr(e))
        try:
            for p in d.products.find({"images": {"$exists": True, "$ne": []}}):
                old_imgs = p.get("images") or []
                up = [u for u in old_imgs
                      if isinstance(u, str) and u.startswith("data:image/") and "base64" in u]
                if not up:
                    continue
                have = p.get("tg") or []
                if len(have) >= len(up[:5]):
                    d.products.update_one({"_id": p["_id"]},
                                          {"$unset": {"images": "", "image": ""}})
                    continue
                nm = p.get("name", "product")
                safe = re.sub(r"[^A-Za-z0-9]+", "_", nm)[:24] or "photo"
                newtg = list(have)
                okc = 0
                dl = time.time() +25
                for i, u in enumerate(up[:5]):
                    if time.time() > dl:
                        break
                    ok, info = tg_upload_to_channel(
                        u, f"📦 {nm} — photo backup ({i+1}/{len(up[:5])})",
                        f"{safe}_{i+1}.jpg")
                    if ok:
                        newtg.append(info)
                        okc += 1
                if okc == len(up[:5]):
                    d.products.update_one({"_id": p["_id"]},
                                          {"$set": {"tg": newtg},
                                           "$unset": {"images": "", "image": ""}})
        except Exception as e:
            print("tg-migration:", repr(e))
        try:
            for p in d.products.find({"id": {"$exists": False}}):
                oid = p["_id"]
                nid = oid if isinstance(oid, str) else getattr(oid, "hex", str(oid))
                d.products.update_one({"_id": oid}, {"$set": {"id": nid}})
        except Exception as e:
            print("id-migration:", repr(e))
        try:
            d.users.create_index("email", unique=True)
            d.sessions.create_index("sid", unique=True)
            d.sessions.create_index("exp", expireAfterSeconds=0)
            d.categories.create_index("name", unique=True)
            d.otps.create_index("id", unique=True)
            d.otps.create_index("exp", expireAfterSeconds=0)
        except Exception:
            pass
    except Exception as e:
        print("seed:", repr(e))


seeded_at = 0


def seed_if_needed():
    global seeded_at
    if time.time() - seeded_at > 120:
        seed_once()
        seeded_at = time.time()


def _int(v):
    try:
        return int(float(v or 0))
    except (TypeError, ValueError):
        return 0


def norm(p):
    imgs = []
    for t in (p.get("tg") or []):
        if isinstance(t, dict):
            ref = t.get("file_id") or t.get("path") or ""
        else:
            ref = str(t)
        if ref:
            imgs.append("/tgimg/" + ref)
    if not imgs:
        imgs = p.get("images") or []
        if not imgs and p.get("image"):
            imgs = [p["image"]]
    try:
        price = int(float(p.get("price") or 0))
    except (TypeError, ValueError):
        price = 0
    nm = p.get("name", "")
    wa = wa_link(f"{nm} — Rs.{price} se kharidna hai. {SHOP}, {ADDR}")
    pid = p.get("id") or str(p.get("_id", ""))
    return {"id": pid, "name": nm, "price": price,
            "mrp": _int(p.get("mrp")), "image": p.get("image", ""), "imgs": imgs,
            "status": p.get("status", "available"), "desc": p.get("desc", ""),
            "category": p.get("category") or "General",
            "rating": _int(p.get("rating")), "wa": wa,
            "store_id": str(p.get("store_id") or "")}


def get_products():
    try:
        seed_if_needed()
        return [norm(p) for p in db().products.find().sort("created_at", -1)]
    except Exception as e:
        print("get_products:", repr(e))
        return []


def current_user():
    try:
        uid = session.get("uid")
        if not uid:
            return None
        u = db().users.find_one({"id": uid})
        return u
    except Exception:
        return None


def current_store():
    try:
        sid = session.get("store")
        if not sid:
            return None
        return db().stores.find_one({"_id": sid})
    except Exception:
        return None


def attach_stores(ps):
    """Jo products kisi store se aaye unme 'store' dict attach karo."""
    try:
        sids = {p.get("store_id") for p in ps if p.get("store_id")}
        smap = {}
        if sids:
            smap = {s["_id"]: s for s in db().stores.find({"_id": {"$in": list(sids)}})}
        for p in ps:
            s = smap.get(p.get("store_id"))
            p["store"] = ({"name": s.get("name", ""), "phone": s.get("phone", ""),
                           "address": s.get("address", ""), "owner": s.get("owner", "")}
                          if s else None)
    except Exception:
        for p in ps:
            p.setdefault("store", None)
    return ps


def wa_link(msg):
    return "https://wa.me/" + get_settings()["wa"] + "?text=" + re.sub(r"\s+", " ", msg).strip().replace(" ", "%20")


_settings_cache = {"at": 0.0, "data": None}


def get_settings():
    c = _settings_cache
    if c["data"] is not None and (time.time() - c["at"]) < 5:
        return c["data"]
    try:
        s = db().settings.find_one({"_id": "site"}) or {}
        wa = re.sub(r"\D", "", str(s.get("wa") or ""))
        if len(wa) == 10:
            wa = "91" + wa
        elif len(wa) == 11 and wa.startswith("0"):
            wa = "91" + wa[1:]
        if not (10 <= len(wa) <= 15):
            wa = WA_NUMBER
        email = str(s.get("email") or "").strip()
        if not ok(email):
            email = SUP_EMAIL
        hours = str(s.get("hours") or "").strip()[:80] or SUP_HOURS
        c["data"] = {"wa": wa, "email": email, "hours": hours}
        c["at"] = time.time()
        return c["data"]
    except Exception:
        return {"wa": WA_NUMBER, "email": SUP_EMAIL, "hours": SUP_HOURS}


def pretty_wa(wa):
    if wa.startswith("91") and len(wa) == 12:
        return "+91 " + wa[2:7] + " " + wa[7:]
    return "+" + wa


TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHANNEL = os.environ.get("TELEGRAM_CHANNEL_ID", "")
TG_ADMIN = os.environ.get("TELEGRAM_ADMIN_ID", "")


def _tg_req(method, data=None, files=None, timeout=(4, 12)):
    import requests
    url = "https://api.telegram.org/bot" + TG_TOKEN + "/" + method
    r = requests.post(url, data=data or {}, files=files, timeout=timeout)
    j = r.json() if r.content else {}
    if not isinstance(j, dict):
        j = {}
    return bool(j.get("ok")), j


def _decode_img(u):
    import base64 as _b64
    if not u or not u.startswith("data:image/"):
        return None, None
    header, b64 = u.split(",", 1)
    if "base64" not in header:
        return None, None
    if "png" in header:
        ext, ct = "png", "image/png"
    else:
        ext, ct = "jpg", "image/jpeg"
    try:
        return _b64.b64decode(b64), ext, ct
    except Exception:
        return None, None, None


def _tg_send_photo(chat_id, data_uri, caption, fname="photo.jpg"):
    if not TG_TOKEN or not chat_id:
        return False, "skip"
    raw, ext, ct = _decode_img(data_uri)
    if not raw:
        return False, "image decode fail"
    try:
        ok, j = _tg_req("sendPhoto",
                        data={"chat_id": str(chat_id), "caption": caption[:1000]},
                        files={"photo": (fname, raw, ct)}, timeout=(4, 12))
        return ok, ("" if ok else str(j.get("description") or "fail")[:140])
    except Exception as e:
        return False, str(e)[:140]


def _tg_send_text(chat_id, text):
    if not TG_TOKEN or not chat_id:
        return False, "skip"
    try:
        ok, j = _tg_req("sendMessage",
                        data={"chat_id": str(chat_id), "text": text[:4000]},
                        timeout=(4, 10))
        return ok, ("" if ok else str(j.get("description") or "fail")[:140])
    except Exception as e:
        return False, str(e)[:140]


def tg_upload_to_channel(data_uri, caption, fname="photo.jpg"):
    """Telegram Channel par photo upload (PRIMARY STORAGE) -> {file_id, path, w, h}."""
    if not TG_TOKEN or not TG_CHANNEL:
        return False, "telegram not configured"
    raw, ext, ct = _decode_img(data_uri)
    if not raw:
        return False, "image decode fail (JPG/PNG hi chalega)"
    try:
        ok, j = _tg_req("sendPhoto",
                        data={"chat_id": str(TG_CHANNEL), "caption": caption[:1000]},
                        files={"photo": (fname, raw, ct)}, timeout=(4, 12))
        if not ok:
            return False, str(j.get("description") or "send fail")[:140]
        photos = (j.get("result") or {}).get("photo") or []
        if not photos:
            return False, "no photo in response"
        last = photos[-1]
        file_id = last.get("file_id")
        ok2, j2 = _tg_req("getFile", data={"file_id": file_id}, timeout=(4, 8))
        fpath = ((j2.get("result") or {}).get("file_path")) if ok2 else None
        if not fpath:
            return False, "getFile fail"
        return True, {"file_id": file_id, "path": fpath,
                      "w": last.get("width", 0), "h": last.get("height", 0)}
    except Exception as e:
        return False, str(e)[:140]


def tg_store_and_notify(name, price, mrp, category, status, data_imgs, event):
    """Photos -> Telegram Channel (storage, MongoDB mein nahi) + info -> sirf admin ID.
    Returns (tg_files, warn)."""
    tg_files, warns = [], []
    if not TG_TOKEN:
        return tg_files, "telegram not configured"
    try:
        stamp = fmt_ist(dt.datetime.now(dt.timezone.utc), "%d %b %Y, %I:%M %p")
        head = "✅ Product update" if event == "update" else "✅ Naya product add"
        base = (f"{head} — ApnaShopStore\n"
                f"📦 {name} — Rs.{price}" + (f" (MRP Rs.{mrp})" if mrp and mrp > price else "") +
                f"\n📂 {category} | {'✅ Available' if status == 'available' else '❌ Out of Stock'}"
                f"\n🕐 {stamp}")
        safe = re.sub(r"[^A-Za-z0-9]+", "_", name)[:24] or "photo"
        deadline = time.time() +40
        for i, u in enumerate(data_imgs[:5]):
            if time.time() > deadline:
                warns.append("time limit")
                break
            ok, info = tg_upload_to_channel(
                u, base + f"\n📸 Photo {i+1}/{len(data_imgs)} — Telegram Server (backup)",
                fname=f"{safe}_{i+1}.jpg")
            if ok:
                tg_files.append(info)
            else:
                warns.append(str(info))
        msg = base + (f"\n📸 {len(tg_files)}/{min(len(data_imgs),5)} photo(s) → Telegram Channel (unlimited — MongoDB mein nahi)"
                      if data_imgs else "\n(No photo)")
        if warns:
            msg += f"\n⚠️ {'; '.join(warns)[:120]}"
        if data_imgs:
            _tg_send_photo(TG_ADMIN, data_imgs[0], msg, fname=f"{safe}_info.jpg")
        else:
            _tg_send_text(TG_ADMIN, msg)
        return tg_files, ("; ".join(warns)[:140] if warns else "")
    except Exception as e:
        print("tg-store:", repr(e))
        return tg_files, str(e)[:140]


def add_item(p):
    qty = 1
    return {"id": p["id"], "name": p["name"], "price": p["price"], "qty": qty,
            "img": (p["imgs"][0] if p["imgs"] else ""),
            "url": "/", "cat": p["category"]}


# ============================================================ CSS / CHROME
HEAD = """<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#16213e">
<link rel="manifest" href="/manifest.json">
<link rel="apple-touch-icon" href="/icon-192.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="ApnaShopStore">
<title>__TITLE__ — __SHOP__</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:Arial,Helvetica,sans-serif;background:#f4f4f6;color:#222;line-height:1.5}
a{text-decoration:none;color:inherit}
img{max-width:100%}
.wrap{max-width:1150px;margin:0 auto;padding:0 12px}
:root{--pur:#6a1b9a;--pink:#c2185b;--grad:linear-gradient(90deg,#6a1b9a,#c2185b);
--red:#f44336;--grn:#2e9e4a;--gold:#ffc107}
/* ---- top contact bar ---- */
.topbar{background:linear-gradient(90deg,#4a148c,#880e4f);color:#fff;font-size:13px;padding:9px 0}
.topbar .wrap{display:flex;flex-wrap:wrap;gap:6px 18px;justify-content:space-between;align-items:center}
.topbar a{color:#fff;text-decoration:underline}
.topbar b{font-weight:bold}
/* ---- main header ---- */
.mainbar{background:var(--grad);color:#fff;padding:12px 0;position:sticky;top:0;z-index:50;box-shadow:0 2px 8px rgba(0,0,0,.25)}
.mainbar .wrap{display:flex;align-items:center;gap:12px}
.burger{background:none;border:none;color:#fff;font-size:26px;cursor:pointer;line-height:1}
.logo{flex:0 0 auto}
.logo .lg{font-size:24px;font-weight:bold;letter-spacing:1px}
.logo .lg sup{font-size:11px}
.logo small{display:block;font-size:11px;opacity:.9}
.searchform{flex:1;display:flex;max-width:420px;margin:0 auto}
.searchform input{flex:1;border:none;padding:10px 14px;border-radius:20px 0 0 20px;font-size:14px;outline:none}
.searchform button{border:none;background:#ffca28;color:#4a148c;font-weight:bold;padding:0 16px;border-radius:0 20px 20px 0;cursor:pointer;font-size:15px}
.hicons{display:flex;align-items:center;gap:14px;margin-left:auto}
.cartico{position:relative;font-size:24px}
.cartico #cbadge{position:absolute;top:-7px;right:-11px;background:var(--red);color:#fff;font-size:11px;font-weight:bold;min-width:18px;height:18px;border-radius:9px;display:flex;align-items:center;justify-content:center;padding:0 4px}
.acct{font-size:13px;background:rgba(255,255,255,.18);padding:7px 12px;border-radius:18px;white-space:nowrap}
.acct a{color:#fff;text-decoration:underline}
/* ---- drawer ---- */
.overlay{position:fixed;inset:0;background:rgba(0,0,0,.5);opacity:0;visibility:hidden;transition:.2s;z-index:90}
.overlay.open{opacity:1;visibility:visible}
.drawer{position:fixed;top:0;left:-280px;width:270px;height:100%;background:#fff;z-index:95;transition:.25s;box-shadow:2px 0 12px rgba(0,0,0,.3);overflow-y:auto}
.drawer.open{left:0}
.drawer .dhead{background:#e8462b;color:#fff;padding:22px 16px;display:flex;align-items:center;gap:14px;position:relative}
.drawer .davatar{width:54px;height:54px;border-radius:50%;background:#f0f0f0;display:flex;align-items:center;justify-content:center;font-size:30px;flex:none}
.drawer .dwho{font-size:20px;font-weight:bold;color:#fff;text-decoration:none;line-height:1.2}
.drawer .dclose{position:absolute;top:12px;right:12px;background:none;border:0;color:#fff;font-size:22px;cursor:pointer;padding:4px}
.drawer a{display:flex;align-items:center;gap:14px;padding:15px 18px;color:#444;border-bottom:none;font-size:16px;text-decoration:none}
.drawer a:active{background:#f5f5f5}
.drawer .dlabel{background:#fafafa;font-size:12px;color:#888;border:none}
.drawer .cbadge{margin-left:auto;background:#e53935;color:#fff;border-radius:12px;padding:1px 9px;font-size:13px;font-weight:bold;min-width:22px;text-align:center}
.wheart{position:absolute;top:8px;right:8px;background:rgba(255,255,255,.92);border:0;border-radius:50%;width:36px;height:36px;font-size:19px;color:#e53935;cursor:pointer;box-shadow:0 1px 4px rgba(0,0,0,.2);z-index:5;line-height:1}
.wheart.on{color:#e53935}
.pdpbar .wheart{position:static;width:46px;height:46px;font-size:23px;box-shadow:none;background:#fff;border:1.5px solid #eee;flex:none}
.drawer .davatar img{width:100%;height:100%;object-fit:cover;border-radius:50%;display:block}
.imgacts{position:absolute;top:46px;right:10px;display:flex;flex-direction:column;gap:8px;z-index:6}
.imgbtn{width:40px;height:40px;border-radius:10px;background:#fff;border:0;box-shadow:0 1px5px rgba(0,0,0,.25);font-size:19px;color:#444;cursor:pointer;display:flex;align-items:center;justify-content:center;padding:0}
.imgbtn.on{color:#e53935}
/* ---- hero ---- */
.hero{background:radial-gradient(1200px 500px at70% 20%,#7c4dff33,transparent),linear-gradient(120deg,#1a1a2e,#16213e);color:#fff;margin:16px 0;border-radius:16px;padding:44px 32px;display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap;overflow:hidden;position:relative}
.hero .tag{background:var(--red);padding:5px 12px;border-radius:14px;font-size:12px;font-weight:bold}
.hero h1{font-size:52px;line-height:1.05;margin:12px 04px}
.hero h1 span{color:#ffca28}
.hero p{opacity:.85;font-size:16px;margin-bottom:18px}
.hbtn{background:var(--red);color:#fff;padding:13px 28px;border-radius:30px;font-weight:bold;display:inline-block}
.hbtn:hover{background:#d32f2f}
.heroart{font-size:64px;letter-spacing:8px;filter:drop-shadow(0 8px 16px rgba(0,0,0,.4))}
/* ---- category tiles ---- */
.tiles{display:flex;gap:12px;overflow-x:auto;padding:6px 2px 14px;scrollbar-width:thin}
.tile{flex:0 0 auto;min-width:130px;background:#fff;border-radius:12px;padding:20px 14px;text-align:center;box-shadow:0 2px 6px rgba(0,0,0,.07);cursor:pointer;border:2px solid transparent;transition:.15s}
.tile:hover{border-color:var(--pink);transform:translateY(-3px)}
.tile .ic{font-size:30px}
.tile .nm{font-size:14px;font-weight:bold;margin-top:6px}
.tile .ct{font-size:12px;color:#888}
/* ---- section head ---- */
.sechead{display:flex;align-items:center;justify-content:space-between;margin:26px 0 14px}
.sechead h2{font-size:24px;position:relative;padding-bottom:8px}
.sechead h2:after{content:"";position:absolute;left:0;bottom:0;width:60px;height:4px;background:var(--red);border-radius:2px}
.viewall{background:var(--red);color:#fff;padding:9px 20px;border-radius:6px;font-size:14px;font-weight:bold}
.viewall:hover{background:#d32f2f}
/* ---- product grid + card ---- */
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:16px}
.pcard{background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,.08);transition:.15s;display:flex;flex-direction:column}
.pcard:hover{transform:translateY(-4px);box-shadow:0 8px 20px rgba(0,0,0,.14)}
.pimg{position:relative;background:#f0f0f0;min-height:170px;display:flex;align-items:center;justify-content:center;overflow:hidden}
.pimg img{width:100%;height:190px;object-fit:cover;cursor:pointer}
.chip{position:absolute;top:10px;right:10px;padding:5px 12px;border-radius:4px;font-size:12px;font-weight:bold;color:#fff;text-transform:uppercase}
.chip.ok{background:var(--grn)}.chip.no{background:#9e9e9e}
.thumbs{display:flex;gap:6px;padding:8px;background:#fafafa}
.thumbs img{width:46px;height:40px;object-fit:cover;border-radius:6px;cursor:pointer;border:2px solid transparent}
.thumbs img.act{border-color:var(--pink)}
/* ---- data box ---- */
.dbox{padding:14px;flex:1;display:flex;flex-direction:column;gap:8px}
.dbox .row1{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}
.dbox .nm{font-size:16px;font-weight:bold;line-height:1.3}
.stars{color:var(--gold);font-size:14px;letter-spacing:2px}
.off{background:#e8f5e9;color:#2e7d32;font-size:11px;font-weight:bold;padding:3px 8px;border-radius:10px;white-space:nowrap}
.prices{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.price{color:var(--pink);font-size:22px;font-weight:bold}
.mrp{color:#999;text-decoration:line-through;font-size:13px}
.dbox .desc{font-size:13px;color:#666;line-height:1.45}
.meta{font-size:12px;color:#555}
.meta b{color:#2e7d32}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px}
.dot.ok{background:var(--grn)}.dot.no{background:#e53935}
.dbox .addr{font-size:12px;color:#888}
.acts{display:flex;gap:8px;margin-top:auto;padding-top:6px}
.btn{flex:1;text-align:center;padding:11px 8px;border-radius:8px;font-size:14px;font-weight:bold;cursor:pointer;border:none;transition:.15s}
.btn.cart{background:#fff;border:2px solid var(--pink);color:var(--pink)}
.btn.cart:hover{background:var(--pink);color:#fff}
.btn.wa{background:#25d366;color:#fff}
.btn.wa:hover{background:#1eb857}
.btn[disabled]{opacity:.5;cursor:not-allowed}
.btn.full{width:100%}
/* ---- results bar ---- */
.resbar{background:#fff;border-radius:10px;padding:14px 18px;margin:16px 0;display:flex;justify-content:space-between;align-items:center;gap:10px;box-shadow:0 2px 6px rgba(0,0,0,.06);flex-wrap:wrap}
.resbar h3{font-size:17px}
.clearx{color:var(--red);font-weight:bold;font-size:14px}
/* ---- cart page ---- */
.cartbox{background:#fff;border-radius:12px;padding:18px;margin:18px 0;box-shadow:0 2px 8px rgba(0,0,0,.08)}
.citem{display:flex;gap:12px;align-items:center;padding:12px 0;border-bottom:1px solid #eee}
.citem img{width:56px;height:50px;object-fit:cover;border-radius:8px;background:#f0f0f0}
.citem .ci-n{flex:1;font-size:14px;font-weight:bold}
.citem .ci-p{color:var(--pink);font-weight:bold;font-size:15px;min-width:80px;text-align:right}
.qty{display:flex;align-items:center;gap:8px}
.qty button{width:28px;height:28px;border-radius:6px;border:1px solid #ddd;background:#fff;font-size:16px;cursor:pointer}
.qty span{min-width:20px;text-align:center;font-weight:bold}
.rmx{color:#e53935;cursor:pointer;font-size:18px;border:none;background:none}
.cfoot{display:flex;justify-content:space-between;align-items:center;padding-top:14px;flex-wrap:wrap;gap:12px}
.ctotal{font-size:20px;font-weight:bold}
.ctotal span{color:var(--pink)}
.btn.order{background:#25d366;color:#fff;padding:14px 30px;border-radius:10px;font-size:16px;display:inline-block}
.empty{text-align:center;padding:40px 10px;color:#888}
.empty .big{font-size:50px}
/* ---- auth ---- */
.authwrap{min-height:60vh;display:flex;align-items:center;justify-content:center;padding:30px 12px;background:linear-gradient(135deg,#6a1b9a22,#c2185b22)}
.authcard{background:#fff;border-radius:16px;padding:32px 26px;width:100%;max-width:400px;box-shadow:0 12px 32px rgba(0,0,0,.15)}
.authcard .ah{text-align:center;margin-bottom:18px}
.authcard .ah .lg{font-size:24px;font-weight:bold;color:var(--pur)}
.authcard .ah p{color:#888;font-size:13px}
.field{margin-bottom:14px}
.field label{display:block;font-size:13px;font-weight:bold;margin-bottom:5px;color:#444}
.field input{width:100%;padding:12px;border:1.5px solid #ddd;border-radius:9px;font-size:15px;outline:none}
.field input:focus{border-color:var(--pink)}
.subm{width:100%;background:var(--grad);color:#fff;border:none;padding:14px;border-radius:9px;font-size:16px;font-weight:bold;cursor:pointer}
.err{background:#fdecea;color:#c62828;padding:10px 14px;border-radius:8px;font-size:14px;margin-bottom:14px}
.sw{ text-align:center;font-size:14px;margin-top:16px;color:#666}
.sw a{color:var(--pink);font-weight:bold}
/* ---- ribbon ---- */
.ribbon{position:fixed;right:0;top:45%;background:linear-gradient(180deg,#e53935,#b71c1c);color:#fff;writing-mode:vertical-rl;padding:16px 8px;border-radius:8px 0 0 8px;font-weight:bold;font-size:13px;letter-spacing:2px;z-index:40;box-shadow:-2px 2px 8px rgba(0,0,0,.3)}
/* ---- float WA ---- */
.wafloat{position:fixed;right:16px;bottom:80px;width:56px;height:56px;background:#25d366;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:30px;box-shadow:0 4px 14px rgba(0,0,0,.3);z-index:60}
.wafloat:hover{transform:scale(1.08)}
/* ---- footer ---- */
.foot{background:#1a1a2e;color:#ccc;margin-top:44px;padding:32px 0 20px;font-size:13px}
.foot .cols{display:flex;gap:30px;flex-wrap:wrap}
.foot .col{flex:1;min-width:190px}
.foot h4{color:#fff;margin-bottom:10px;font-size:15px}
.foot p{margin-bottom:6px;line-height:1.6}
.foot a{color:#ccc}
.foot .bot{border-top:1px solid #333;margin-top:20px;padding-top:14px;text-align:center;color:#888;font-size:12px}
/* ---- flash ---- */
.flash{background:#e8f5e9;color:#2e7d32;padding:11px 16px;border-radius:9px;margin:14px 0;font-size:14px;box-shadow:0 2px 6px rgba(0,0,0,.08)}
.flash.bad{background:#fdecea;color:#c62828}
/* ---- address modal (flipkart style) ---- */
.amodal{position:fixed;inset:0;background:rgba(0,0,0,.55);display:none;align-items:flex-end;justify-content:center;z-index:120}
.amodal.open{display:flex}
.asheet{background:#fff;width:100%;max-width:520px;max-height:92vh;overflow-y:auto;border-radius:18px 18px 0 0;padding:24px 18px 30px;position:relative;animation:aup .25s}
@keyframes aup{from{transform:translateY(40px);opacity:.5}to{transform:none;opacity:1}}
@media(min-width:640px){.amodal{align-items:center}.asheet{border-radius:18px}}
.asheet h3{font-size:19px;margin-bottom:4px}
.hint{font-size:12.5px;color:#888;margin-bottom:10px}
.amodes{display:flex;gap:8px;margin-bottom:12px}
.amode{flex:1;padding:11px;border:2px solid #e0e0e0;border-radius:10px;background:#fff;font-size:13.5px;font-weight:bold;cursor:pointer;font-family:inherit}
.amode.act{border-color:#c2185b;background:#fce4ec;color:#ad1457}
.gpsbox{background:#f3e5f5;border-radius:10px;padding:12px;margin-bottom:12px}
.arow{display:flex;gap:10px}.arow .field{flex:1}
.asaved{background:#f1f8e9;border:1.5px dashed #9ccc65;border-radius:10px;padding:12px;font-size:14px;line-height:1.7;margin:10px 0 14px;white-space:pre-line;color:#33691e}
.chg{width:100%;margin-top:8px;background:#fff;border:2px solid #ddd;padding:12px;border-radius:10px;font-weight:bold;cursor:pointer;font-family:inherit}
.addrbox{background:#fff;border-left:4px solid #c2185b;border-radius:8px;padding:10px 12px;font-size:13px;margin-bottom:10px;box-shadow:0 2px 6px rgba(0,0,0,.06);line-height:1.6}
.chg2{background:none;border:none;color:#c21857;font-weight:bold;cursor:pointer;font-size:12px}
.closex{position:absolute;top:12px;right:14px;border:none;background:#f0f0f0;width:32px;height:32px;border-radius:50%;cursor:pointer;font-size:15px;z-index:2}
/* ---- product detail page ---- */
.pdp{padding-bottom:96px}
.backrow{padding:12px 0 2px}
.backrow a{color:#c21857;font-weight:bold;font-size:14px}
.gal{background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,.08);position:relative}
.gal .main{width:100%;height:300px;object-fit:contain;background:#fafafa;cursor:zoom-in;display:block}
.gal .thumbs2{display:flex;gap:8px;padding:10px;overflow-x:auto}
.gal .thumbs2 img{width:56px;height:50px;object-fit:cover;border-radius:8px;border:2px solid transparent;cursor:pointer;flex:0 0 auto}
.gal .thumbs2 img.act{border-color:#c2185b}
.lightbox{position:fixed;inset:0;background:rgba(0,0,0,.93);display:none;align-items:center;justify-content:center;z-index:200;cursor:zoom-out}
.lightbox.open{display:flex}
.lightbox img{max-width:96%;max-height:96%;object-fit:contain}
.pinfo{background:#fff;border-radius:12px;padding:16px;margin-top:12px;box-shadow:0 2px 8px rgba(0,0,0,.08)}
.pinfo h1{font-size:20px;line-height:1.35}
.addr3{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.deliver{background:#fff;border-radius:12px;padding:14px 16px;margin-top:12px;box-shadow:0 2px 8px rgba(0,0,0,.08)}
.deliver .drow{display:flex;gap:8px;margin-top:10px}
.deliver .dbtn{flex:1;text-align:center;padding:12px 8px;border-radius:9px;border:2px solid #e0e0e0;background:#fff;font-size:13.5px;font-weight:bold;cursor:pointer;font-family:inherit;color:#333;text-decoration:none;line-height:1.3}
.deliver .dbtn:hover{border-color:#c2185b;color:#c21857}
.pdpbar{position:fixed;left:0;right:0;bottom:0;background:#fff;box-shadow:0 -4px 14px rgba(0,0,0,.15);display:flex;gap:10px;padding:10px 12px calc(10px + env(safe-area-inset-bottom));z-index:70}
.pdpbar .btn{padding:14px 8px;font-size:15px}
/* ---- orders ---- */
.ocard{background:#fff;border-radius:12px;padding:14px 16px;margin-bottom:12px;box-shadow:0 2px 8px rgba(0,0,0,.08)}
.ocard .oh{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px;align-items:center}
.ochip{background:#e8f5e9;color:#2e7d32;font-size:12px;font-weight:bold;padding:4px 10px;border-radius:12px}
.ocard .oit{font-size:14px;color:#444;padding:3px 0}
.ocard .oaddr{font-size:12.5px;color:#888;border-top:1px dashed #eee;margin-top:8px;padding-top:8px}
.lprompt{text-align:center;padding:50px 20px}
.lprompt .big{font-size:60px}
@media(max-width:760px){
 .hero{padding:26px 16px;margin:10px 0}
 .hero h1{font-size:32px}.heroart{font-size:34px;letter-spacing:4px}
 .searchform{max-width:none;order:5;flex-basis:100%;margin-top:8px}
 .mainbar{padding:9px 0}
 .mainbar .wrap{flex-wrap:wrap;gap:8px}
 .logo .lg{font-size:19px}
 .acct{display:none}
 .topbar{font-size:11.5px;padding:7px 0}
 .grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
 .pimg img{height:128px}
 .thumbs img{width:36px;height:32px}
 .dbox{padding:10px;gap:6px}
 .dbox .nm{font-size:13.5px}
 .btn{font-size:13.5px;padding:11px 6px}
 .price{font-size:17px}
 .mrp{font-size:12px}
 .off{font-size:10px;padding:2px 6px}
 .stars{font-size:12px;letter-spacing:1px}
 .desc{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
 .meta{font-size:11px}
 .dbox .addr{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;font-size:11.5px}
 .acts{flex-direction:column;gap:7px}
 .sechead{margin:16px 0 9px}
 .sechead h2{font-size:17px}
 .viewall{padding:7px 13px;font-size:12.5px}
 .ribbon{display:none}
 .wafloat{width:48px;height:48px;font-size:24px;bottom:74px;right:12px}
 .tile{min-width:104px;padding:14px 10px}
 .tile .ic{font-size:24px}
 .gal .main{height:250px}
 .pinfo h1{font-size:17px}
 .pdp{padding-bottom:96px}
 .asheet{padding:20px 14px 26px}
 .arow{flex-direction:column;gap:0}
 .foot{padding:24px 016px}
}

/* ---- qty selector (PDP) ---- */
.qtybox{display:inline-flex;align-items:center;gap:2px;background:#fff;border:1.5px solid #e0e0e0;border-radius:24px;overflow:hidden;flex:0 0 auto}
.qtybox button{width:38px;height:44px;border:0;background:#f5f5f7;font-size:20px;font-weight:bold;cursor:pointer;color:#222}
.qtybox span{min-width:32px;text-align:center;font-weight:bold;font-size:16px}
/* ---- checkout / payment ---- */
.payrow{display:flex;justify-content:space-between;padding:7px 0;font-size:14.5px;color:#444}
.payrow.total{border-top:1.5px dashed #ddd;margin-top:4px;padding-top:10px;font-size:16.5px;color:#111}
.payeta{background:#e8f5e9;color:#2e7d32;border-radius:8px;padding:9px 12px;font-size:13.5px;margin:10px 0}
.payaddr{background:#f5f5f7;border-radius:8px;padding:10px 12px;font-size:13px;color:#555;line-height:1.55}
.payopt{display:flex;gap:10px;align-items:flex-start;background:#fff;border:1.5px solid #e0e0e0;border-radius:10px;padding:12px 14px;margin-bottom:10px;cursor:pointer}
.payopt.act{border-color:#2e7d32;background:#f1f8f1}
.payopt.disabled{opacity:.65;cursor:not-allowed}
.payopt span{font-weight:bold;font-size:14.5px;display:block}
.payopt em{font-style:normal;font-size:12.5px;color:#888}
/* ---- Flipkart-style order timeline ---- */
.tl{list-style:none;margin:12px 0 0;padding:0 0 0 18px;position:relative}
.tl li{position:relative;padding:0 0 14px 22px;border-left:2px solid #e0e0e0;margin-left:7px}
.tl li:last-child{border-left-color:transparent;padding-bottom:2px}
.tl li:before{content:"";position:absolute;left:-9px;top:0;width:16px;height:16px;border-radius:50%;background:#e0e0e0;border:3px solid #fff;box-sizing:border-box}
.tl li.done{border-left-color:#2e7d32}
.tl li.done:before{background:#2e7d32}
.tl .st{font-weight:bold;font-size:14.5px}
.tl li:not(.done) .st{color:#999}
.tl .sd{color:#888;font-size:12.5px;margin-left:8px}
.ostep{display:inline-block;padding:3px 10px;border-radius:12px;font-size:12.5px;font-weight:bold}
</style></head><body data-cust="__CUST__" data-uname="__UNAME__" data-uphone="__UPHONE__" data-uid="__UID__" data-aaddr="__AADDR__">"""

TOPBAR = """<div class="topbar"><div class="wrap">
 <span>📞 Call / WhatsApp: <b><a href="https://wa.me/{wa}" target="_blank">{wa_pretty}</a></b></span>
 <span>✉ <a href="mailto:{sup_email}">{sup_email}</a></span>
 <span>Technical Support: {hours}</span>
</div></div>"""

HEADER = """<header class="mainbar"><div class="wrap">
 <button class="burger" onclick="document.getElementById('dr').classList.add('open');document.getElementById('ov').classList.add('open')">&#9776;</button>
 <a class="logo" href="/"><div class="lg">{shop_h}<sup>&trade;</sup></div><small>{tagline}</small></a>
 <form class="searchform" action="/" method="get">
   <input type="text" name="q" value="{q}" placeholder="Search products...">
   <button type="submit">&#128269;</button>
 </form>
 <div class="hicons">
   <a class="cartico" href="/cart">&#128722;<span id="cbadge">0</span></a>
   <span class="acct">{acc}</span>
 </div>
</div></header>"""

DRAWER = """<div class="overlay" id="ov" onclick="this.classList.remove('open');document.getElementById('dr').classList.remove('open')"></div>
<nav class="drawer" id="dr">
 <div class="dhead">
  {davatar}
  <a class="dwho" href="{dlink}">{dname}</a>
  <button class="dclose" onclick="document.getElementById('dr').classList.remove('open');document.getElementById('ov').classList.remove('open')" aria-label="band karo">&#10005;</button>
 </div>
 <a href="/">&#127968; Home</a>
 <a href="/orders">&#128202; My Orders</a>
 <a href="/cart">&#128722; Cart <span class="cbadge">0</span></a>
 <a href="/wishlist">&#9825; Wishlist</a>
 <a href="/profile">&#128100; Manage Profile</a>
 {admin_row}
 {store_row}
 {logout_row}
</nav>"""

FOOT = """<footer class="foot"><div class="wrap">
 <div class="cols">
  <div class="col"><h4>&#9889; {shop}</h4>
   {addr_p}
   <p>Call/WhatsApp: <a href="https://wa.me/{wa}" target="_blank">{wa_pretty}</a></p>
   <p>Email: <a href="mailto:{sup_email}">{sup_email}</a></p></div>
  <div class="col"><h4>Shop</h4>
   <p><a href="/">Home</a></p>
   <p><a href="/?cat=">All Products</a></p>
   <p><a href="/cart">My Cart</a></p>
   {acctlinks}</div>
  <div class="col"><h4>Support</h4>
   <p>Timing: {hours}</p>
   <p><a href="https://wa.me/{wa}" target="_blank">WhatsApp Order</a></p>
   <p><a href="#" onclick="openAddr(null);return false;">&#128205; My Address</a></p></div>
 </div>
 <div class="bot">&copy; {shop} — All rights reserved</div>
</div></footer>"""


def chrome(body_html, title=None, user=None, q=""):
    seed_if_needed()
    st = get_settings()
    st_wa, st_pretty = st["wa"], pretty_wa(st["wa"])
    cust = (user or {}).get("name", "").split(" ")[0] if user else ""
    acc = (f'Hi, <b>{cust}</b> &middot; <a href="/logout">Logout</a>'
           if user else
           '<a href="/login">Login</a> | <a href="/register">Register</a>')
    acc2 = ('<a href="/logout">&#128682; Logout (' + cust + ')</a>' if user
            else '<a href="/login">&#128275; Login</a><a href="/register">&#128221; Create Account</a>')
    acctlinks = ('<p><a href="/orders">&#128230; My Orders</a></p>' if user else
                 '<p><a href="/login">Login</a></p><p><a href="/register">Create Account</a></p>')
    try:
        cats = []
        seen = set()
        for p in get_products():
            c = p["category"]
            if c and c not in seen:
                seen.add(c)
                cats.append(c)
        cats = (sorted([c for c in cats if c in KNOWN_CATS], key=KNOWN_CATS.index)
                + sorted([c for c in cats if c not in KNOWN_CATS]))
    except Exception:
        cats = []
    cat_links = "\n".join(
        f'<a href="/?cat={c}">{CAT_EMOJI.get(c.lower(), "\U0001f4e6")} {c}</a>' for c in cats) or '<a href="/?cat=">\U0001f4e6 All Products</a>'
    aaddr = ""
    if user and user.get("address"):
        aaddr = (json.dumps(user["address"]).replace("&", "&amp;").replace('"', "&quot;"))
    head = (HEAD.replace("__TITLE__", title or "Home").replace("__SHOP__", SHOP)
                .replace("__CUST__", cust)
                .replace("__UNAME__", (user or {}).get("name", "").replace('"', ""))
                .replace("__UPHONE__", (user or {}).get("phone", "").replace('"', ""))
                .replace("__UID__", "1" if user else "")
                .replace("__AADDR__", aaddr))
    top = TOPBAR.format(wa=st_wa, wa_pretty=st_pretty, sup_email=st["email"], hours=st["hours"])
    hdr = HEADER.format(shop_h=SHOP_H, tagline=(TAGLINE if request.path != "/" else ""), q=q, acc=acc)
    if user:
        dname, dlink = cust or (user.get("name") or "User"), "/profile"
    elif session.get("admin"):
        dname, dlink = "Admin", "/admin"
    elif session.get("store"):
        dname, dlink = "Store", "/store"
    else:
        dname, dlink = "Sign In", "/login"
    _ph = str((user or {}).get("photo") or "")
    if _ph and re.fullmatch(r"[A-Za-z0-9_-]{1,120}", _ph):
        davatar = '<img class="davatar" src="/tgimg/%s" alt="">' % _ph
    else:
        davatar = '<span class="davatar">&#128100;</span>'
    admin_row = '<a href="/admin">&#9881; Admin Panel</a>' if session.get("admin") else ""
    store_row = '<a href="/store">&#127978; Store Panel</a>' if session.get("store") else ""
    logout_row = ('<a href="/logout" style="color:#c62828">&#128682; Logout</a>'
                  if user else "")
    drw = DRAWER.format(dname=dname, dlink=dlink, admin_row=admin_row, store_row=store_row, davatar=davatar,
                        logout_row=logout_row, shop_name=SHOP_NAME,
                        cat_links=cat_links, acct2=acc2,
                        wa=st_wa, wa_pretty=st_pretty, sup_email=st["email"],
                        addr=ADDR, maps=MAPS)
    ftr = FOOT.format(shop=SHOP, addr_p=("<p>" + ADDR + "</p>" if request.path != "/" else ""), wa=st_wa, wa_pretty=st_pretty,
                      sup_email=st["email"], hours=st["hours"], acctlinks=acctlinks)
    return head + top + hdr + drw + body_html + ftr + MODAL + '<script src="/app.js"></script>'


# ============================================================ card macro (shared)
CARD = """{% macro card(p) %}
<div class="pcard">
 <div class="pimg">
  <button class="wheart" data-id="{{ p.id }}" data-name="{{ p.name }}" data-price="{{ p.price }}" data-img="{{ p.imgs[0] if p.imgs else '' }}" onclick="toggleWish(event,this)" title="Wishlist me daalo">&#9825;</button>
  {% if p.imgs %}<a href="/p/{{ p.id }}"><img id="img-{{ p.id }}" src="{{ p.imgs[0] }}" alt="{{ p.name }}"></a>
  {% else %}<a href="/p/{{ p.id }}" style="font-size:60px;padding:40px;display:block">&#128722;</a>{% endif %}
  <span class="chip {{ 'ok' if p.status=='available' else 'no' }}">{{ 'In Stock' if p.status=='available' else 'Out of Stock' }}</span>
 </div>
 {% if p.imgs|length>1 %}
 <div class="thumbs">
  {% for u in p.imgs %}<img class="{{ 'act' if loop.first }}" src="{{ u }}" onclick="pick('{{ p.id }}', this)">{% endfor %}
 </div>
 {% endif %}
 <div class="dbox">
  <div class="row1">
   <div class="nm"><a href="/p/{{ p.id }}">{{ p.name }}</a></div>
   {% if p.mrp and p.mrp>p.price %}<span class="off">{{ ((p.mrp-p.price)*100//p.mrp) }}% OFF</span>{% endif %}
  </div>
  {% if p.rating %}<div class="stars">{{ '★'*p.rating }}{{ '☆'*(5-p.rating) }}</div>{% endif %}
  <div class="prices"><span class="price">&#8377;{{ p.price }}</span>{% if p.mrp and p.mrp>p.price %}<span class="mrp">&#8377;{{ p.mrp }}</span>{% endif %}</div>
  {% if p.desc %}<div class="desc">{{ p.desc }}</div>{% endif %}
  <div class="meta"><b>&#10004; Verified Product</b> &middot; {{ p.category }}</div>
  <div class="meta"><span class="dot {{ 'ok' if p.status=='available' else 'no' }}"></span>{{ 'Available Now' if p.status=='available' else 'Out of Stock' }}</div>
  <div class="meta" style="color:#6a1b9a;font-weight:700">&#8617;&#65039; 3 Day (72h) Return or Replacement</div>
  {% if p.store %}<div class="addr">&#127978; {{ p.store.name }} &middot; &#128222; {{ p.store.phone }}</div>{% elif addr %}<div class="addr">&#128205; {{ addr }}</div>{% endif %}
  <div class="acts">
   {% if p.status=='available' %}
   <button class="btn cart" data-id="{{ p.id }}" data-name="{{ p.name }}" data-price="{{ p.price }}" data-img="{{ p.imgs[0] if p.imgs else '' }}" onclick="addToCart(this)">+ Add to Cart</button>
   <button class="btn wa" type="button" data-id="{{ p.id }}" data-name="{{ p.name }}" data-price="{{ p.price }}" onclick="startBuy(this)">Buy Now</button>
   {% else %}
   <button class="btn cart" disabled>Out of Stock</button>
   {% endif %}
  </div>
 </div>
</div>
{% endmacro %}"""


# ============================================================ HOME
HOME = CARD + """
{% if flash %}<div class="wrap"><div class="flash {{ 'bad' if ferr }}">{{ flash }}</div></div>{% endif %}
{% if mode=='results' %}
<div class="resbar">
 <h3>{{ heading }} <span style="color:#888;font-weight:normal">({{ results|length }} product{{ '' if results|length==1 else 's' }})</span></h3>
 <a class="clearx" href="/">&#10005; Clear</a>
</div>
{% if results %}
<div class="grid" id="products">
 {% for p in results %}{{ card(p) }}{% endfor %}
</div>
{% else %}
<div class="empty"><div class="big">&#128533;</div><h3>Kuch nahi mila</h3><p>Dusra keyword ya category try karo.</p></div>
{% endif %}
{% else %}
<section id="top" style="margin:16px 0"><img src="data:image/jpeg;base64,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" alt="ApnaShopStore — India's Favorite Everyday Store" style="display:block;width:100%;height:auto;border-radius:16px"></section>

<div class="tiles" id="cats">
 <a class="tile" href="/?cat="><div class="ic">&#128230;</div><div class="nm">All Products</div><div class="ct">{{ total }} items</div></a>
 {% for t in tiles %}
 <a class="tile" href="/?cat={{ t.name }}"><div class="ic">{{ t.emoji }}</div><div class="nm">{{ t.name }}</div><div class="ct">{{ t.count }} item{{ '' if t.count==1 else 's' }}</div></a>
 {% endfor %}
</div>

{% for sec in sections %}
<div class="sechead" id="products">
 <h2>{{ sec.emoji }} {{ sec.name }}</h2>
 <a class="viewall" href="/?cat={{ sec.name }}">View all</a>
</div>
<div class="grid">
 {% for p in sec.prods %}{{ card(p) }}{% endfor %}
</div>
{% endfor %}
{% if not sections %}
<div class="empty"><div class="big">&#128722;</div><h3>Abhi koi product nahi hai</h3><p>Admin panel se pehla product add karo.</p></div>
{% endif %}
{% endif %}
<a class="wafloat" href="https://wa.me/{{ wa_num }}" target="_blank" rel="noopener" title="WhatsApp">&#128172;</a>
<div class="ribbon">SALE &#9733;</div>
"""


def home():
    user = current_user()
    q = (request.args.get("q") or "").strip()
    cat = (request.args.get("cat") or "").strip()
    allp = attach_stores(get_products())
    flash = (request.args.get("ok") or "").strip()
    ferr = (request.args.get("err") or "").strip()
    if q or cat:
        if q:
            ql = q.lower()
            res = [p for p in allp
                   if ql in p["name"].lower() or ql in (p["desc"] or "").lower()
                   or ql in p["category"].lower()]
            heading = f'Search: "{q}"'
        else:
            res = [p for p in allp if p["category"].lower() == cat.lower()]
            heading = f'Category: {cat}'
        html = render_template_string(
            chrome(HOME, title=heading, user=user, q=q),
            mode="results", results=res, heading=heading, addr=ADDR,
            wa_num=get_settings()["wa"], flash=flash, ferr=ferr)
        return html
    # sections grouped by category
    groups = {}
    order = []
    for p in allp:
        c = p["category"] or "General"
        if c not in groups:
            groups[c] = []
            order.append(c)
        groups[c].append(p)
    order = (sorted([c for c in order if c in KNOWN_CATS], key=KNOWN_CATS.index)
             + sorted([c for c in order if c not in KNOWN_CATS]))
    sections = [{"name": c, "emoji": CAT_EMOJI.get(c.lower(), "\U0001f4e6"),
                 "prods": groups[c][:8]} for c in order]
    tiles = [{"name": c, "count": len(groups[c]),
              "emoji": CAT_EMOJI.get(c.lower(), "\U0001f4e6")} for c in order]
    html = render_template_string(
        chrome(HOME, title="Home", user=user, q=""),
        mode="home", sections=sections, tiles=tiles, total=len(allp),
        addr="", wa_num=get_settings()["wa"], flash=flash, ferr=ferr)
    return html


# ============================================================ AUTH
AUTH = """
<div class="authwrap"><div class="authcard">
 <div class="ah"><div class="lg">&#9889; {{ shop_name }}</div><p>{{ tagline }}</p></div>
 {% if err %}<div class="err">&#9888; {{ err }}</div>{% endif %}
 {% if mode=='register' %}
 <form method="post" action="/register">
  {% if next %}<input type="hidden" name="next" value="{{ next }}">{% endif %}
  <div class="field"><label>Full Name</label><input type="text" name="name" value="{{ v_name }}" placeholder="jaise: Harsh Kumar" required></div>
  <div class="field"><label>Email</label><input type="email" name="email" value="{{ v_email }}" placeholder="aapka@email.com" required></div>
  <div class="field"><label>Mobile Number</label><input type="tel" name="phone" value="{{ v_phone }}" placeholder="10-digit mobile number" required></div>
  <div class="field"><label>Password (min6 characters)</label><input type="password" name="password" placeholder="koi bhi password" required></div>
  <button class="subm" type="submit">Create Account &#10003;</button>
 </form>
 <div class="sw">Pehle se account hai? <a href="/login{% if next %}?next={{ next|urlencode }}{% endif %}">Login karo</a></div>
 {% else %}
 <form method="post" action="/login">
  {% if next %}<input type="hidden" name="next" value="{{ next }}">{% endif %}
  <div class="field"><label>Email</label><input type="email" name="email" value="{{ v_email }}" placeholder="aapka@email.com" required></div>
  <div class="field"><label>Password</label><input type="password" name="password" placeholder="password" required></div>
  <button class="subm" type="submit">Login &#10003;</button>
 </form>
 <div class="sw">Naya user? <a href="/register{% if next %}?next={{ next|urlencode }}{% endif %}">Account banao</a></div>
 <div class="sw">&#127978; Store hain? <a href="/store/login"><b>Store Panel me login karo</b></a></div>
 {% endif %}
</div></div>
"""


def auth_page(mode, err="", v_name="", v_email="", v_phone="", next=""):
    return render_template_string(
        chrome(AUTH, title="Register" if mode == "register" else "Login",
              user=current_user()),
        mode=mode, err=err, v_name=v_name, v_email=v_email, v_phone=v_phone,
        next=next, shop_name=SHOP_NAME, tagline=TAGLINE)


def safe_next(u):
    u = (u or "").strip()
    if u.startswith("/") and not u.startswith("//") and "\n" not in u and "\r" not in u:
        return u
    return ""


def _land(nxt, ok_msg):
    if nxt:
        sep = "&" if "?" in nxt else "?"
        return redirect(nxt + sep + "ok=" + re.sub(r"\s+", "+", ok_msg))
    return redirect("/?ok=" + re.sub(r"\s+", "+", ok_msg))


# ============================================================ CART PAGE
CARTPAGE = """
<div class="wrap">
 <div class="sechead"><h2>&#128722; My Cart</h2><a class="viewall" href="/">+ Shopping</a></div>
 <div class="cartbox" id="cartroot"></div>
 <div class="resbar" style="margin-bottom:40px">
  <span style="font-size:13px;color:#666">&#128274; Order <b>WhatsApp</b> par jayega — payment/cash details chat mein confirm honge.</span>
 </div>
</div>
"""


# ============================================================ PRODUCT PAGE
PRODUCT = CARD + """
<div class="wrap pdp">
 <div class="backrow"><a href="/">&#8592; Wapas Shopping par</a></div>
 <div class="gal">
  {% if p.imgs %}<img class="main" id="pmain" src="{{ p.imgs[0] }}" alt="{{ p.name }}" onclick="openLb(this.src)">
  {% else %}<div class="main" style="display:flex;align-items:center;justify-content:center;font-size:70px">&#128722;</div>{% endif %}
  <span class="chip {{ 'ok' if p.status=='available' else 'no' }}">{{ 'In Stock' if p.status=='available' else 'Out of Stock' }}</span>
  <div class="imgacts">
   <button class="imgbtn" data-id="{{ p.id }}" data-name="{{ p.name }}" data-price="{{ p.price }}" data-img="{{ p.imgs[0] if p.imgs else '' }}" onclick="toggleWish(event,this)" title="Wishlist"><span class="wg">&#9825;</span></button>
   <button class="imgbtn" data-name="{{ p.name }}" onclick="shareProduct(this)" title="Share">&#128228;</button>
  </div>
  {% if p.imgs|length>1 %}
  <div class="thumbs2">{% for u in p.imgs %}<img class="{{ 'act' if loop.first }}" src="{{ u }}" onclick="pickP(this)">{% endfor %}</div>
  {% endif %}
 </div>
 <div class="pinfo">
  <h1>{{ p.name }}</h1>
  {% if p.rating %}<div class="stars" style="margin-top:6px">{{ '★'*p.rating }}{{ '☆'*(5-p.rating) }}</div>{% endif %}
  <div class="prices" style="margin-top:8px">
   <span class="price">&#8377;{{ p.price }}</span>
   {% if p.mrp and p.mrp>p.price %}<span class="mrp">&#8377;{{ p.mrp }}</span><span class="off">{{ ((p.mrp-p.price)*100//p.mrp) }}% OFF</span>{% endif %}
  </div>
  <div class="meta" style="margin-top:10px"><b>&#10004; Verified Product</b> &middot; {{ p.category }}</div>
  <div class="meta"><span class="dot {{ 'ok' if p.status=='available' else 'no' }}"></span>{{ 'Available Now' if p.status=='available' else 'Out of Stock' }}</div>
  <div class="meta" style="color:#6a1b9a;font-weight:700">&#8617;&#65039; 3 Day (72h) Return or Replacement</div>
  {% if p.desc %}<p style="margin-top:10px;font-size:14px;color:#555;line-height:1.6">{{ p.desc }}</p>{% endif %}
  <div class="addr3" style="margin-top:12px;font-size:13px;color:#888">&#128205; {{ addr }}</div>
  {% if store %}
  <div style="margin-top:12px;border:1.5px solid #ffb300;background:#fff8e1;border-radius:12px;padding:12px 14px;font-size:13.5px;line-height:1.75;color:#4e342e">
   <div style="font-size:14.5px">&#127978; <b>{{ store.name }}</b> ka Product</div>
   <div>&#128100; Dukan Malik: <b>{{ store.owner }}</b></div>
   <div>&#128222; <a href="tel:{{ store.phone }}" style="color:#1565c0;font-weight:bold">{{ store.phone }}</a> &mdash; call karke direct order karo</div>
   <div>&#128205; {{ store.address }}</div>
   <a href="https://maps.google.com/?q={{ store.address | urlencode }}" target="_blank" rel="noopener" style="color:#1565c0;font-weight:bold;text-decoration:none">&#128205; Map par dekho &#8599;</a>
  </div>
  {% endif %}
 </div>
 <div class="deliver">
  <b>&#128205; Delivery Address</b>
  <div class="addr3" id="dline" style="font-size:13.5px;color:#555;margin-top:6px">...</div>
  <div class="drow">
   <button class="dbtn" type="button" onclick="openAddr(null)">&#128205; Address</button>
   <a class="dbtn" href="/orders">&#128230; My Orders</a>
  </div>
 </div>
 {% if rel %}
 <div class="sechead"><h2>&#128230; Aur dekho</h2></div>
 <div class="grid">{% for x in rel %}{{ card(x) }}{% endfor %}</div>
 {% endif %}
</div>
{% if p.status=='available' %}
<div class="pdpbar">
 <button class="btn cart" data-id="{{ p.id }}" data-name="{{ p.name }}" data-price="{{ p.price }}" data-img="{{ p.imgs[0] if p.imgs else '' }}" onclick="addToCart(this)">+ Add to Cart</button>
 <div class="qtybox"><button type="button" onclick="pqty(-1)" aria-label="kam karo">&minus;</button><span id="qval">1</span><button type="button" onclick="pqty(1)" aria-label="zyada karo">+</button></div>
 <button class="btn wa" data-id="{{ p.id }}" data-name="{{ p.name }}" data-price="{{ p.price }}" onclick="startBuy(this)">Buy Now</button>
</div>
{% else %}
<div class="pdpbar">
 <button class="btn cart" disabled>Out of Stock</button>
 <button class="btn wa" disabled>Buy Now</button>
</div>
{% endif %}
<div class="lightbox" id="lb" onclick="closeLb()"><img id="lbimg" src=""></div>
"""

# ============================================================ MY ORDERS
ORDERS = """
<style>
.ocard2{background:#fff;border-radius:14px;margin-bottom:12px;box-shadow:0 2px 8px rgba(0,0,0,.08);display:block;text-decoration:none;color:inherit}
.orow2{display:flex;gap:12px;align-items:center;padding:12px 14px}
.oimg2{width:64px;height:64px;border-radius:10px;object-fit:cover;background:#f1f3f8;flex:none}
.oimgph2{display:flex;align-items:center;justify-content:center;font-size:26px}
.onm2{font-weight:700;font-size:15px;color:#222;line-height:1.3}
.omore2{color:#888;font-weight:600;font-size:13px}
.oeta2{color:#555;font-size:13.5px;margin-top:4px}
.oarrow2{margin-left:auto;color:#bbb;font-size:26px;font-weight:bold;padding-left:6px}
</style>
<div class="wrap" style="padding-top:16px;padding-bottom:50px">
 <div class="sechead"><h2>&#128230; My Orders</h2></div>
 {% if flash_ok %}<div class="ok" style="background:#e8f5e9;color:#2e7d32;border:1px solid #a5d6a7">{{ flash_ok }}</div>{% endif %}
 {% if flash_err %}<div class="ok" style="background:#fdecea;color:#c62828;border:1px solid #ef9a9a">{{ flash_err }}</div>{% endif %}
 {% if not orders %}
 <div class="empty"><div class="big">&#128230;</div><h3>Koi order nahi hai</h3><p>Jo bhi order doge, wo yahan save hoga.</p><a class="btn order" style="display:inline-block;margin-top:14px" href="/">Shopping Shuru Karo</a></div>
 {% endif %}
 {% for o in orders %}
 <a class="ocard2" href="/order/{{ o.oid_full }}">
  <div class="orow2">
   {% set first = o.prods[0] if o.prods else None %}
   {% if first and first.img %}<img class="oimg2" src="{{ first.img }}" alt="">
   {% else %}<div class="oimg2 oimgph2">&#128230;</div>{% endif %}
   <div style="flex:1;min-width:0">
    <div class="onm2">{{ first.name if first else 'Order' }}{% if o.prods|length > 1 %} <span class="omore2">+{{ o.prods|length - 1 }} more</span>{% endif %}</div>
    <div class="oeta2">{% if o.status=='cancelled' %}<span style="color:#c62828;font-weight:700">&#10060; Order Cancelled</span>{% else %}Delivery by <b>{{ o.eta }}</b>{% endif %}</div>
   </div>
   <span class="oarrow2">&rsaquo;</span>
  </div>
 </a>
 {% endfor %}
</div>
"""

LPROMPT = """
<div class="wrap lprompt">
 <div class="big">&#128275;</div>
 <h2>Orders dekhne ke liye Login karo</h2>
 <p style="color:#888;margin-top:8px">Account banao ya login karo — uske baad yahan saare orders dikhenge.</p>
 <a class="btn order" style="display:inline-block;margin-top:18px;padding:13px30px" href="/login?next=%2Forders">Login / Register</a>
</div>
"""

# ============================================================ ADMIN
ADMIN_LOGIN = """
<div class="authwrap"><div class="authcard">
 <div class="ah"><div class="lg">&#128274; Admin Panel</div><p>{{ shop_name }}</p></div>
 {% if ok %}<div class="flash" style="margin-bottom:14px">&#9989; {{ ok }}</div>{% endif %}
 {% if err %}<div class="err">&#9888; {{ err }}</div>{% endif %}
 <form method="post" action="/admin/login">
  <div class="field"><label>Email</label><input type="email" name="email" value="{{ v_email }}" required></div>
  <div class="field"><label>Password</label><input type="password" name="password" required></div>
  <button class="subm" type="submit">Login</button>
 </form>
 <div class="sw"><a href="/">&#8592; Website par wapas</a> &nbsp;|&nbsp; <a href="/store/login">&#127978; Store Panel</a></div>
</div></div>
"""

ADMIN = """
<div class="wrap" style="padding-top:20px;padding-bottom:50px">
 <div class="flash">{% if aok %}&#9989; {{ aok }} &nbsp;|&nbsp; {% endif %}{% if aerr %}<span style="color:#c62828">&#9888; {{ aerr }}</span> &nbsp;|&nbsp; {% endif %}Logged in as <b>{{ aemail }}</b> &nbsp; <a href="/logout" style="color:#c62828;font-weight:bold">Logout</a> &nbsp; <a href="/" style="color:#1565c0">View Site</a></div>

 <div style="margin-top:16px">
  <a class="btn2" href="/admin/settings" style="text-decoration:none;display:inline-block;margin-top:0">&#9881;&#65039; Contact Settings — Number / Email / Timing Update Karo &#8594;</a>
 </div>
 <div style="margin-top:10px">
  <a class="btn2" href="/admin/users" style="text-decoration:none;display:inline-block;margin-top:0;background:#1565c0">&#128101; Users Manage — Name / Number / Address / Delete Karo &#8594;</a>
 </div>
 <div style="margin-top:10px">
  <a class="btn2" href="/admin/category" style="text-decoration:none;display:inline-block;margin-top:0;background:#2e7d32">&#10133; Add Category — Nayi Category Banayo &#8594;</a>
 </div>
 <div style="margin-top:10px">
  <a class="btn2" href="/admin/stores" style="text-decoration:none;display:inline-block;margin-top:0;background:#00838f">&#127978; Add Store — Naya Store Account Banao (Store Panel) &#8594;</a>
 </div>
 <div style="margin-top:10px">
  <a class="btn2" href="/admin/orders" style="text-decoration:none;display:inline-block;margin-top:0;background:#ef6c00">&#128230; User Orders — Status Update Karo &#8594;</a>
 </div>
 <div style="margin-top:10px">
  <a class="btn2" href="/admin/track" style="text-decoration:none;display:inline-block;margin-top:0;background:#37474f">&#128269; Order Tracking — Order ID se Pura Order Data Nikalo &#8594;</a>
 </div>

 <div class="stats">
   <div class="sc"><div class="n">{{ s_total }}</div><div class="l">TOTAL PRODUCTS</div></div>
   <div class="sc ok"><div class="n">{{ s_av }}</div><div class="l">AVAILABLE</div></div>
   <div class="sc no"><div class="n">{{ s_oos }}</div><div class="l">OUT OF STOCK</div></div>
 </div>

 <h2 style="font-size:20px;margin:24px 014px">{{ 'Edit Product' if p.id else 'Add New Product' }}</h2>
 <div class="form">
 <form method="post" action="/admin/add" id="pform">
  <input type="hidden" name="id" value="{{ p.id }}">
  <div class="grid2">
   <div class="f"><label>Product Name *</label><input type="text" name="name" id="pname" value="{{ p.name }}" placeholder="jaise: Apple imac Mini A1347" required></div>
   <div class="f"><label>Category *</label>
    <select name="category" required style="width:100%;padding:12px;border:1.5px solid #ddd;border-radius:9px;font-size:15px;background:#fff;font-family:inherit;color:#222">
      <option value="" disabled {{ 'selected' if not p.category else '' }}>&#8212; Category select karo &#8212;</option>
      {% for c in cats %}<option value="{{ c.name }}" {{ 'selected' if p.category == c.name else '' }}>{{ c.emoji }} {{ c.name }}</option>{% endfor %}
      {% if p.category and p.category not in (cats | map(attribute='name') | list) %}<option value="{{ p.category }}" selected>{{ p.category }}</option>{% endif %}
    </select>
   </div>
   <div class="f"><label>Selling Price (Rs) *</label><input type="number" name="price" id="pprice" value="{{ p.price or '' }}" min="1" required></div>
   <div class="f"><label>MRP (Rs) — optional</label><input type="number" name="mrp" value="{{ p.mrp or '' }}" min="0" placeholder="jaise999"></div>
   <div class="f"><label>Star Rating (customer ke liye)</label>
    <select name="rating">
     <option value="">— koi stars nahi —</option>
     {% for r in [5,4,3,2,1] %}<option value="{{ r }}" {{ 'selected' if p.rating==r }}>{{ '★'*r }}</option>{% endfor %}
    </select>
   </div>
   <div class="f"><label>Status *</label>
    <select name="status"><option value="available" {{ 'selected' if p.status=='available' }}>✅ Available</option><option value="oos" {{ 'selected' if p.status=='oos' }}>❌ Out of Stock</option></select>
   </div>
  </div>
  <div class="f" style="margin-top:10px"><label>Description</label><textarea name="desc" rows="2" placeholder="chhota sa detail">{{ p.desc }}</textarea></div>
  <div class="f"><label>&#128247; Product Photos — ek saath5 tak (angle dikhane ke liye)</label>
   <input type="file" id="pimgs" name="imgs" accept="image/*" multiple>
   <input type="hidden" name="images" id="images_json">
   <div id="prevs" class="prevs"></div>
  </div>
  <button class="btn2" type="submit">&#128193; {{ 'Update' if p.id else 'Publish' }} Product</button>
  {% if p.id %}<a class="btn2 ghost" href="/admin">&#10005; Cancel Edit</a>{% endif %}
 </form>
 </div>

 <h2 style="font-size:20px;margin:28px 012px">Products ({{ prods|length }})</h2>
 {% if prods %}
 <table class="ptable">
  <tr><th>Photo</th><th>Name</th><th>Store</th><th>Category</th><th>Price</th><th>Rating</th><th>Status</th><th style="text-align:center">Actions</th></tr>
  {% for x in prods %}
  <tr>
   <td class="thumbc">{% if x.imgs %}<img src="{{ x.imgs[0] }}">{% else %}&#128722;{% endif %}</td>
   <td><b>{{ x.name }}</b></td>
   <td>{{ x.store }}</td>
   <td>{{ x.category }}</td>
   <td><b>&#8377;{{ x.price }}</b>{% if x.mrp and x.mrp>x.price %} <s style="color:#999">&#8377;{{ x.mrp }}</s>{% endif %}</td>
   <td>{% if x.rating %}{{ '★'*x.rating }}{% else %}—{% endif %}</td>
   <td><span class="st {{ 'av' if x.status=='available' else 'oos' }}">{{ '✅ Available' if x.status=='available' else '❌ Out of Stock' }}</span></td>
   <td class="acts2">
    <form method="post" action="/admin/edit/{{ x.id }}"><button class="sm e" type="submit">&#9998; Edit</button></form>
    <form method="post" action="/admin/toggle"><input type="hidden" name="id" value="{{ x.id }}"><button class="sm {{ 'r' if x.status=='available' else 'g' }}" type="submit">{{ '&#10060; OOS' if x.status=='available' else '&#9989; Available' }}</button></form>
    <form method="post" action="/admin/delete" onsubmit="return confirm('Delete?')"><input type="hidden" name="id" value="{{ x.id }}"><button class="sm d" type="submit">&#128465; Delete</button></form>
   </td>
  </tr>
  {% endfor %}
 </table>
 {% else %}<p style="color:#888">Abhi koi product nahi.</p>{% endif %}
</div>

"""

ADMIN_CSS = """<style>
body{background:#f0f2f5}
.stats{display:flex;gap:14px;flex-wrap:wrap;margin-top:16px}
.sc{background:#fff;flex:1;min-width:140px;border-radius:12px;padding:18px;text-align:center;box-shadow:0 2px8px rgba(0,0,0,.08);border-top:4px solid #6a1b9a}
.sc.ok{border-top-color:#2e9e4a}.sc.no{border-top-color:#e53935}
.sc .n{font-size:32px;font-weight:bold}
.sc .l{font-size:12px;color:#888;margin-top:4px}
.form{background:#fff;border-radius:12px;padding:18px;box-shadow:0 2px8px rgba(0,0,0,.08)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.f label{display:block;font-size:13px;font-weight:bold;margin-bottom:5px;color:#444}
.f input,.f select,.f textarea{width:100%;padding:11px;border:1.5px solid #ddd;border-radius:8px;font-size:14px;outline:none;font-family:inherit}
.f input:focus,.f select:focus,.f textarea:focus{border-color:#6a1b9a}
.btn2{background:linear-gradient(90deg,#6a1b9a,#c2185b);color:#fff;border:none;padding:13px 26px;border-radius:8px;font-size:15px;font-weight:bold;cursor:pointer;margin-top:14px}
.btn2.ghost{background:#eee;color:#333;margin-left:8px}
.prevs{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.prevs img{height:56px;border-radius:8px;border:2px solid #e0e0e0}
.ptable{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px8px rgba(0,0,0,.08);font-size:14px}
.ptable th{background:linear-gradient(90deg,#6a1b9a,#c2185b);color:#fff;padding:11px 10px;text-align:left;font-size:13px}
.ptable td{padding:10px;border-bottom:1px solid #eee;vertical-align:middle}
.ptable tr:hover{background:#faf7fc}
.thumbc img{width:52px;height:42px;object-fit:cover;border-radius:6px;background:#f0f0f0}
.st{padding:4px 10px;border-radius:12px;font-size:12px;font-weight:bold;white-space:nowrap}
.st.av{background:#e8f5e9;color:#2e7d32}.st.oos{background:#fdecea;color:#c62828}
.acts2{display:flex;gap:6px;justify-content:center;flex-wrap:wrap}
.sm{border:none;padding:7px 12px;border-radius:6px;font-size:12px;font-weight:bold;cursor:pointer}
.sm.e{background:#e3f2fd;color:#1565c0}.sm.r{background:#fff3e0;color:#e65100}
.sm.g{background:#e8f5e9;color:#2e7d32}.sm.d{background:#fdecea;color:#c62828}
@media(max-width:700px){.grid2{grid-template-columns:1fr}.ptable{display:block;overflow-x:auto}}
</style>"""


# ============================================================ ADDR MODAL
MODAL = """
<div class="amodal" id="addrModal">
 <div class="asheet">
  <button class="closex" onclick="closeAddr()">&#10005;</button>
  <div id="addrForm">
   <h3>&#128205; Delivery Address</h3>
   <p class="hint">Buy Now / Order se pehle address daalo — WhatsApp order ke saath yahi delivery address jayega.</p>
   <div class="amodes">
    <button class="amode" id="mGps" type="button" onclick="modeGps()">&#128205; My Current Location</button>
    <button class="amode act" id="mMan" type="button" onclick="modeMan()">&#9998; Custom Location</button>
   </div>
   <div class="gpsbox" id="gpsBox" style="display:none">
    <button class="btn wa full" type="button" onclick="useGps()">&#128205; Use my current location</button>
    <div class="hint" id="gpsStat" style="margin-top:8px">GPS se Flat, Pincode, Post, District auto-bhar jayenge.</div>
   </div>
   <div class="field"><label>Full Name *</label><input id="a_name" type="text" placeholder="jaise: Rahul Kumar"></div>
   <div class="field"><label>Mobile Number *</label><input id="a_phone" type="tel" inputmode="numeric" placeholder="10-digit number"></div>
   <div class="field"><label>Flat / House / Building / Street *</label><input id="a_flat" type="text" placeholder="jaise: House No 12, Gandhi Nagar"></div>
   <div class="field"><label>Area / Sector / Locality *</label><input id="a_area" type="text" placeholder="jaise: Kako"></div>
   <div class="arow">
    <div class="field"><label>Pincode *</label><input id="a_pin" type="text" inputmode="numeric" maxlength="6" placeholder="6 digit" oninput="pinLookup()"><div class="hint" id="pinStat" style="margin-top:4px"></div></div>
    <div class="field"><label>Post Office</label><input id="a_post" type="text" list="postlist" placeholder="select ya khud likho"><datalist id="postlist"></datalist></div>
   </div>
   <div class="arow">
    <div class="field"><label>District *</label><input id="a_dist" type="text" placeholder="jaise: Jehanabad"></div>
    <div class="field"><label>State</label><input id="a_state" type="text" value="Bihar"></div>
   </div>
   <div class="err" id="aErr" style="display:none"></div>
   <button class="subm" type="button" onclick="saveAddr()">Save &amp; Continue &#8594;</button>
  </div>
  <div id="addrConfirm" style="display:none">
   <h3>&#128205; Delivery Address Confirm</h3>
   <p class="hint">Order bhejne se pehle address check kar lo.</p>
   <div class="asaved" id="savedTxt"></div>
   <button class="subm" type="button" onclick="doPending()">&#9989; Place Order — WhatsApp par bhejo</button>
   <button class="chg" type="button" onclick="showForm()">&#9998; Address Change Karo</button>
  </div>
 </div>
</div>

<div class="amodal" id="payModal">
 <div class="asheet">
  <button class="closex" onclick="closePay()">&#10005;</button>
  <div id="paySummary">
   <h3>&#128722; Order Review &amp; Payment</h3>
   <div id="payItems" style="background:#f7f7fb;border-radius:8px;padding:10px 12px;margin-bottom:8px"></div>
   <div class="payrow"><span>Items total</span><b id="paySub">&#8377;0</b></div>
   <div class="payrow"><span>Delivery Charge</span><b id="payDel">&#8377;40</b></div>
   <div class="payrow total"><span>Total Payable</span><b id="payTot">&#8377;0</b></div>
   <div class="payeta">&#128230; Delivery by <b id="payEta">&mdash;</b></div>
   <div class="payaddr" id="payAddr"></div>
   <h3 style="font-size:15.5px;margin:14px 0 8px">Payment Option choose karo</h3>
   <label class="payopt disabled"><input type="radio" name="pm" disabled> <span>&#128179; Online Payment (UPI / Card)</span> <em>Jald aa raha hai — abhi unavailable</em></label>
   <label class="payopt act"><input type="radio" name="pm" checked> <span>&#128176; Cash on Delivery</span> <em>Email OTP verify karke order confirm hoga</em></label>
   <button class="subm" type="button" onclick="startOtp()">&#128274; Place Order — Email OTP Verify</button>
   <p class="hint" style="margin-top:8px">Order par aapke <b>account email</b> par OTP jayega — wahi daal kar confirm karna hoga.</p>
  </div>
  <div id="payOtp" style="display:none">
   <h3>&#128233; Email OTP Verify</h3>
   <p class="hint">Hamne <b id="otpEmail"></b> par OTP bheja hai. Wahi6-digit code daalo.</p>
   <div class="err" id="otpDemo" style="display:none;background:#fff3e0;color:#b26a00"></div>
   <div class="field"><label>OTP (6 digits)</label><input id="otpIn" type="text" inputmode="numeric" maxlength="6" placeholder="______" autocomplete="one-time-code"></div>
   <div class="err" id="otpErr" style="display:none"></div>
   <button class="subm" type="button" onclick="verifyOtp()">&#9989; Verify &amp; Confirm Order</button>
   <button class="chg" type="button" onclick="showPay()">&#8592; Wapas Payment par</button>
  </div>
  <div id="payDone" style="display:none">
   <h3>&#9989; Order Confirmed!</h3>
   <div class="asaved" id="doneTxt"></div>
   <div class="hint" id="doneEta" style="margin:8px 0"></div>
   <ol class="tl" style="margin-top:10px">
    <li class="done"><span class="st">Order Confirmed</span><span class="sd" id="doneDate"></span></li>
    <li><span class="st">Shipped</span></li>
    <li><span class="st">Out For Delivery</span></li>
    <li><span class="st">Delivered</span></li>
   </ol>
   <a class="subm" style="display:block;text-align:center;text-decoration:none;margin-top:12px" href="/orders">&#128230; My Orders me order status dekho</a>
   <button class="chg" type="button" onclick="waShare()">&#128172; WhatsApp par order details bhejo</button>
  </div>
 </div>
</div>
"""

# ============================================================ SETTINGS PAGE
SETTPL = """
<div class="wrap" style="max-width:780px;padding-top:20px;padding-bottom:50px">
 <div class="flash">{% if aok %}&#9989; {{ aok }} &nbsp;|&nbsp; {% endif %}{% if aerr %}<span style="color:#c62828">&#9888; {{ aerr }}</span> &nbsp;|&nbsp; {% endif %}<a href="/admin">&#8592; Dashboard</a></div>
 <div class="form">
  <h2 style="font-size:19px;margin-bottom:4px">&#9881;&#65039; Contact Settings</h2>
  <p style="font-size:13px;color:#888;margin-bottom:16px">Site ka topbar, drawer, footer aur saare WhatsApp buttons — sab yahin se update hote hain.</p>
  <form method="post" action="/admin/settings">
   <div class="f" style="margin-bottom:14px"><label>&#128222; Call / WhatsApp Number (country code ke saath)</label>
    <input type="text" name="wa" inputmode="numeric" value="{{ s_wa }}" placeholder="jaise 919135025744" required></div>
   <div class="f" style="margin-bottom:14px"><label>&#9993; Email</label>
    <input type="email" name="email" value="{{ s_email }}" placeholder="support@email.com" required></div>
   <div class="f" style="margin-bottom:14px"><label>&#128337; Technical Support Timing</label>
    <input type="text" name="hours" value="{{ s_hours }}" placeholder="jaise: 11:00 AM - 7:00 PM" required></div>
   <button class="btn2" type="submit">&#128190; Save Settings</button>
   <a class="btn2 ghost" href="/admin">&#8592; Back</a>
  </form>
 </div>
</div>
"""

# ============================================================ JS (shared)
# admin-panel JS (extracted into shared /app.js, guarded for non-admin pages)
ADMIN_JS = r'''(function(){
var _pimgs = document.getElementById("pimgs");
var _pform = document.getElementById("pform");
if(!_pimgs || !_pform) return;
const MAXIMGS = 5, MAXBYTES = 50*1024*1024;
function resize(file, cb){
  const img = new Image(), url = URL.createObjectURL(file);
  img.onload = function(){
    let w = img.width, h = img.height, max = 900;
    if(w>max||h>max){ if(w>max){h=h*max/w;w=max;} else {w=w*max/h;h=max;} }
    const c = document.createElement('canvas'); c.width=w; c.height=h;
    c.getContext('2d').drawImage(img,0,0,w,h);
    let q = 0.72, out = c.toDataURL('image/jpeg', q);
    while(out.length>170000 && q>0.35){ q-=0.1; out = c.toDataURL('image/jpeg', q); }
    URL.revokeObjectURL(url); cb(out);
  };
  img.src = url;
}
document.getElementById('pimgs').addEventListener('change', function(e){
  const files = Array.from(e.target.files).slice(0, MAXIMGS);
  const prevs = document.getElementById('prevs'); prevs.innerHTML='';
  const big = files.filter(f=>f.size>MAXBYTES);
  if(big.length){ alert(big.length+' photo50MB se badi hai — chhoti wali use karo'); }
  let done=0, arr=[];
  files.filter(f=>f.size<=MAXBYTES).forEach(f=>{
    resize(f, function(d){
      arr.push(d); done++;
      if(done===files.filter(x=>x.size<=MAXBYTES).length){
        document.getElementById('images_json').value = JSON.stringify(arr);
        arr.forEach(u=>{ const i=new Image(); i.src=u; prevs.appendChild(i); });
      }
    });
  });
  if(!files.filter(f=>f.size<=MAXBYTES).length){ document.getElementById('images_json').value=''; }
});
document.getElementById('pform').addEventListener('submit', function(){
  const n=document.getElementById('pname'), pr=document.getElementById('pprice');
  if(!n.value.trim()){ alert('Product name zaroori hai!'); n.focus(); event.preventDefault(); return false; }
  if(!pr.value||Number(pr.value)<=0){ alert('Selling price zaroori hai!'); pr.focus(); event.preventDefault(); return false; }
});
})();'''

JS = r"""
<script>
const SHOPNAME = "ApnaShopStore";
let _mem = {};
function lsGet(k){ try{ return localStorage.getItem(k); }catch(e){ return (k in _mem) ? _mem[k] : null; } }
function lsSet(k, v){ try{ localStorage.setItem(k, v); _mem[k] = v; }catch(e){ _mem[k] = v; } }
function readCart(){ try{ return JSON.parse(lsGet('harsh_cart')||'[]'); }catch(e){ return []; } }
function writeCart(c){
  const s = JSON.stringify(c);
  try{ localStorage.setItem('harsh_cart', s); _mem['harsh_cart'] = s; }
  catch(e){
    try{
      const light = c.map(x=>({id:x.id, name:x.name, price:x.price, qty:x.qty, img:''}));
      const s2 = JSON.stringify(light);
      localStorage.setItem('harsh_cart', s2); _mem['harsh_cart'] = s2;
    }catch(e2){
      _mem['harsh_cart'] = s;
      alert('Cart update fail — device storage full hai. Browser cache clear karke try karo.');
    }
  }
  paintBadge();
}
function paintBadge(){
  const c = readCart(), n = c.reduce((s,it)=>s+it.qty,0);
  document.querySelectorAll('#cbadge,.cbadge').forEach(function(el){ el.textContent = n; });
}
function makeThumb(src, cb){
  if(!src || src.length < 4000){ cb(src||''); return; }
  try{
    const im = new Image();
    im.onload = function(){
      try{
        const m = 110; let w = im.width, h = im.height;
        if(w > h){ h = h*m/w; w = m; } else { w = w*m/h; h = m; }
        const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
        cv.getContext('2d').drawImage(im, 0, 0, w, h);
        cb(cv.toDataURL('image/jpeg', 0.6));
      }catch(e){ cb(''); }
    };
    im.onerror = function(){ cb(''); };
    im.src = src;
  }catch(e){ cb(''); }
}
function addToCart(btn){
  const id = btn.dataset.id, name = btn.dataset.name,
        price = Number(btn.dataset.price), img = btn.dataset.img || '';
  makeThumb(img, function(th){
    const c = readCart();
    const ex = c.find(x=>x.id===id);
    if(ex) ex.qty++; else c.push({id:id, name:name, price:price, qty:1, img:th});
    writeCart(c);
    const t = btn.textContent;
    btn.textContent = '\u2713 Added!';
    setTimeout(function(){ btn.textContent = t; }, 1200);
  });
}
function readAddr(){ try{ return JSON.parse(lsGet('harsh_addr')||'null'); }catch(e){ return null; } }
function writeAddr(a){ lsSet('harsh_addr', JSON.stringify(a)); }
function addrBlock(a){
  let s = 'DELIVERY ADDRESS\n' + (a.name||'') + '\nPhone: ' + (a.phone||'') + '\n' + (a.flat||'') +
    (a.area ? '\nArea: ' + a.area : '') +
    '\nPost: ' + (a.post||'-') + ' | Pin: ' + (a.pin||'-') +
    '\nDistrict: ' + (a.district||'-') + (a.state ? ', ' + a.state : '');
  if(a.lat) s += '\nGPS: ' + a.lat + ',' + a.lng + ' -> https://maps.google.com/?q=' + a.lat + ',' + a.lng;
  return s;
}
function postOrder(items, total, a){
  try{
    fetch('/order', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({items:items, total:total, address:a})}).catch(function(){});
  }catch(e){}
}
function openAddr(action){
  pending = action || null;
  document.getElementById('addrModal').classList.add('open');
  if(readAddr() && pending) showConfirm(); else showForm();
}
function closeAddr(){ document.getElementById('addrModal').classList.remove('open'); pending = null; }
function showConfirm(){
  const a = readAddr() || {};
  document.getElementById('addrForm').style.display = 'none';
  document.getElementById('addrConfirm').style.display = 'block';
  document.getElementById('savedTxt').textContent =
    (a.name||'') + '\n' + (a.phone||'') + '\n' + (a.flat||'') +
    (a.area ? '\nArea: ' + a.area : '') +
    '\nPost: ' + (a.post||'-') + ' | Pin: ' + (a.pin||'-') +
    '\nDistrict: ' + (a.district||'-') + (a.state ? ', ' + a.state : '') +
    (a.lat ? '\nGPS: ' + a.lat + ',' + a.lng : '');
}
function showForm(){
  document.getElementById('addrConfirm').style.display = 'none';
  document.getElementById('addrForm').style.display = 'block';
  const a = readAddr();
  const dn = document.body.dataset.uname || '', dp = document.body.dataset.uphone || '';
  const v = a || {};
  document.getElementById('a_name').value = v.name || dn || '';
  document.getElementById('a_phone').value = v.phone || dp || '';
  const flatv = v.flat || '';
  document.getElementById('a_flat').value = flatv.indexOf(', India') > -1 ? '' : flatv;
  document.getElementById('a_area').value = v.area || '';
  document.getElementById('a_pin').value = v.pin || '';
  document.getElementById('a_post').value = v.post || '';
  document.getElementById('a_dist').value = v.district || '';
  document.getElementById('a_state').value = v.state || 'Bihar';
  document.getElementById('aErr').style.display = 'none';
}
function doPending(){
  const p = pending; pending = null;
  document.getElementById('addrModal').classList.remove('open');
  if(!p) return;
  let items;
  if(p.type === 'buy') items = [{id: p.id || '', name: p.name, price: p.price, qty: p.qty || 1, img: p.img || ''}];
  else items = readCart().map(it => ({id: it.id || '', name: it.name, price: it.price, qty: it.qty, img: it.img || ''}));
  if(!items.length){ alert('Cart khaali hai! Pehle kuch add karo.'); return; }
  openPay(items, p.type);
}
/* ---- checkout: summary -> OTP -> confirm ---- */
let payItems = [], payType = 'buy', paySub = 0, otpId = '';
function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function openPay(items, ptype){
  payItems = items; payType = ptype || 'buy';
  paySub = items.reduce((s, it) => s + it.price * it.qty, 0);
  document.getElementById('payItems').innerHTML = items.map((it, i) =>
    '<div style="font-size:14px;padding:4px 0;color:#333">' + (i + 1) + '. ' + esc(it.name) +
    ' &#8212; &#8377;' + it.price + ' &times; ' + it.qty + ' = <b>&#8377;' + (it.price * it.qty) + '</b></div>').join('');
  document.getElementById('paySub').textContent = '\u20b9' + paySub;
  document.getElementById('payTot').textContent = '\u20b9' + (paySub + 40);
  const eta = new Date(Date.now() + 5 * 86400000);
  document.getElementById('payEta').textContent = eta.toLocaleDateString('en-GB', {day:'numeric', month:'long', year:'numeric', timeZone:'Asia/Kolkata'});
  const a = readAddr() || {};
  document.getElementById('payAddr').innerHTML = '&#128205; <b>' + esc(a.name || '') + '</b>, ' +
    esc(a.flat || '') + (a.area ? ', ' + esc(a.area) : '') + ', ' + esc(a.post || '') + ' &#8212; Pin ' + esc(a.pin || '') + ', ' +
    esc(a.district || '') + ', ' + esc(a.state || '');
  showPay();
  document.getElementById('payModal').classList.add('open');
}
function showPay(){
  document.getElementById('paySummary').style.display = 'block';
  document.getElementById('payOtp').style.display = 'none';
  document.getElementById('payDone').style.display = 'none';
}
function closePay(){ document.getElementById('payModal').classList.remove('open'); }
function startOtp(){
  const a = readAddr() || {};
  fetch('/otp/new', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({items: payItems, address: a})})
  .then(r => r.json()).then(j => {
    if(!j.ok){ alert(j.err || 'OTP nahi bhej paya — try again'); return; }
    otpId = j.otp_id;
    document.getElementById('otpEmail').textContent = j.email || '';
    const dbx = document.getElementById('otpDemo');
    if(j.demo && j.demo_code){
      dbx.style.display = 'block';
      dbx.textContent = 'Demo mode (email abhi configured nahi): OTP = ' + j.demo_code;
    } else dbx.style.display = 'none';
    document.getElementById('otpIn').value = '';
    document.getElementById('otpErr').style.display = 'none';
    document.getElementById('paySummary').style.display = 'none';
    document.getElementById('payDone').style.display = 'none';
    document.getElementById('payOtp').style.display = 'block';
  }).catch(() => alert('Network error — dobara try karo'));
}
function showOtpErr(m){ const e = document.getElementById('otpErr'); e.style.display = 'block'; e.textContent = m; }
function verifyOtp(){
  const code = (document.getElementById('otpIn').value || '').replace(/\D/g, '');
  if(code.length !== 6){ showOtpErr('6-digit OTP daalo'); return; }
  fetch('/otp/verify', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({otp_id: otpId, code: code})})
  .then(r => r.json()).then(j => {
    if(!j.ok){ showOtpErr(j.err || 'Galat OTP — dobara try karo'); return; }
    if(payType === 'cart'){ writeCart([]); paintBadge(); }
    const eta = new Date(Date.now() + 5 * 86400000).toLocaleDateString('en-GB', {day:'numeric', month:'long', year:'numeric', timeZone:'Asia/Kolkata'});
    document.getElementById('doneTxt').innerHTML =
      'Order ID: <b>#' + esc(String(j.oid12 || '').slice(0, 12) || String(j.oid || '').slice(0, 8)) + '</b><br>' +
      'Payment: <b>Cash on Delivery</b><br>Total: <b>&#8377;' + (paySub + 40) + '</b>';
    document.getElementById('doneEta').innerHTML = '&#128230; Delivery by <b>' + eta + '</b>';
    document.getElementById('doneDate').textContent = new Date().toLocaleDateString('en-GB', {timeZone:'Asia/Kolkata'});
    document.getElementById('payOtp').style.display = 'none';
    document.getElementById('paySummary').style.display = 'none';
    document.getElementById('payDone').style.display = 'block';
  }).catch(() => alert('Network error — dobara try karo'));
}
function waShare(){
  const a = readAddr() || {};
  const lines = payItems.map((it, i) => (i + 1) + ') ' + it.name + ' \u2014 Rs.' + it.price + ' x ' + it.qty).join('\n');
  const txt = 'NEW ORDER (COD) \u2014 ' + SHOPNAME + '\n\n' + lines +
    '\n\nItems: Rs.' + paySub + '\nDelivery: Rs.40\n*Total: Rs.' + (paySub + 40) + '*' +
    '\nPayment: Cash on Delivery\n\n' + addrBlock(a) +
    '\nETA: ' + new Date(Date.now() + 5 * 86400000).toLocaleDateString('en-GB', {day:'numeric', month:'long', year:'numeric', timeZone:'Asia/Kolkata'}) + '\n' + location.origin;
  window.open('https://wa.me/__WANUM__?text=' + encodeURIComponent(txt), '_blank');
}
function saveAddr(){
  const g = id => document.getElementById(id).value.trim();
  const name = g('a_name'), phone = g('a_phone').replace(/\D/g,''), flat = g('a_flat'), area = g('a_area'),
        pin = g('a_pin').replace(/\D/g,''), post = g('a_post'), district = g('a_dist'), state = g('a_state');
  let err = '';
  if(name.length < 2) err = 'Full name daalo';
  else if(phone.length !== 10) err = '10-digit mobile number daalo';
  else if(!flat) err = 'Flat / House / Building ka naam likho';
  else if(!area) err = 'Area / Locality likho';
  else if(pin.length !== 6) err = '6-digit pincode daalo';
  else if(!district) err = 'District likho';
  if(err){ const e = document.getElementById('aErr'); e.textContent = '\u274c ' + err; e.style.display = 'block'; return; }
  const oldA = readAddr() || {};
  const addrObj = {name:name, phone:phone, flat:flat, area:area, pin:pin, post:post, district:district, state:state,
                   lat: gpsLat || oldA.lat || '', lng: gpsLng || oldA.lng || ''};
  writeAddr(addrObj);
  if(document.body.dataset.uid){
    try{ fetch('/me/address', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(addrObj)}).catch(function(){}); }catch(e){}
  }
  if(pending){ doPending(); }
  else { closeAddr(); renderDeliver(); if(typeof cartPage === 'function') cartPage();
         if(window._paintAddr){ try{ window._paintAddr(); }catch(e){} } }
}
let pending = null, gpsLat = null, gpsLng = null;
function modeGps(){ document.getElementById('mGps').classList.add('act'); document.getElementById('mMan').classList.remove('act'); document.getElementById('gpsBox').style.display = 'block'; }
function modeMan(){ document.getElementById('mMan').classList.add('act'); document.getElementById('mGps').classList.remove('act'); document.getElementById('gpsBox').style.display = 'none'; }
function useGps(){
  const st = document.getElementById('gpsStat');
  if(!navigator.geolocation){ st.textContent = '\u274c Is browser mein location support nahi'; return; }
  st.textContent = '\u23f3 Location mil rahi hai...';
  navigator.geolocation.getCurrentPosition(function(pos){
    gpsLat = pos.coords.latitude.toFixed(6); gpsLng = pos.coords.longitude.toFixed(6);
    st.textContent = '\U0001f4cd ' + gpsLat + ', ' + gpsLng + ' (\u00b1' + Math.round(pos.coords.accuracy) + 'm) — address auto-bhar rahe hain...';
    fetch('/reverse?lat=' + gpsLat + '&lon=' + gpsLng).then(r=>r.json()).then(function(j){
      if(j.ok){
        if(j.area) document.getElementById('a_area').value = j.area;
        const fv = document.getElementById('a_flat').value;
        if(fv.indexOf(', India') > -1) document.getElementById('a_flat').value = '';
        if(j.pin) document.getElementById('a_pin').value = j.pin;
        if(j.post) document.getElementById('a_post').value = j.post;
        if(j.district) document.getElementById('a_dist').value = j.district;
        if(j.state) document.getElementById('a_state').value = j.state;
        st.textContent = '\u2713 Location mil gaya + address auto-bhar gaya — check karo, phir Save dabao';
      } else {
        st.textContent = '\u2713 GPS save ho gaya — baaki fields khud bharo';
      }
    }).catch(function(){ st.textContent = '\u2713 GPS save ho gaya — baaki fields khud bharo'; });
  }, function(err){
    st.textContent = (err.code === 1) ? '\u274c Location permission deny hua — Custom Location se bharo'
                                      : '\u274c Location nahi mili — Custom Location se bharo';
  }, {enableHighAccuracy:true, timeout:12000, maximumAge:60000});
}
function pinLookup(){
  const pin = document.getElementById('a_pin').value.replace(/\D/g,'');
  document.getElementById('a_pin').value = pin;
  if(pin.length !== 6) return;
  const st = document.getElementById('pinStat');
  st.textContent = '\u23f3 Post office dhoondh rahe hain...';
  fetch('/pincode/' + pin).then(r=>r.json()).then(function(j){
    if(j.ok){
      const dl = document.getElementById('postlist'); dl.innerHTML = '';
      (j.posts||[]).forEach(function(n){ const o = document.createElement('option'); o.value = n; dl.appendChild(o); });
      if(j.district) document.getElementById('a_dist').value = j.district;
      if(j.state) document.getElementById('a_state').value = j.state;
      st.textContent = '\u2713 ' + (j.posts||[]).length + ' post office mile — select karo';
    } else { st.textContent = '\u274c Pincode nahi mila — post/district khud likho'; }
  }).catch(function(){ st.textContent = 'Lookup fail — fields khud bharo'; });
}
function needLogin(nextUrl){
  if(document.body.dataset.uid) return true;
  location.href = '/login?next=' + encodeURIComponent(nextUrl) +
    '&err=' + encodeURIComponent('Buy karne se pehle account login zaroori hai — bina account ke order nahi ho sakta.');
  return false;
}
function pqty(d){
  const el = document.getElementById('qval'); if(!el) return;
  el.textContent = Math.max(1, Math.min(99, (parseInt(el.textContent, 10) || 1) + d));
}
function startBuy(btn){
  const qEl = document.getElementById('qval');
  const qty = qEl ? Math.max(1, Math.min(99, parseInt(qEl.textContent, 10) || 1)) : 1;
  const pim = (document.getElementById('pmain')||{}).src || '';
  const payload = {id: btn.dataset.id || '', name: btn.dataset.name, price: Number(btn.dataset.price), qty: qty, img: pim};
  try{ sessionStorage.setItem('harsh_buy', JSON.stringify(payload)); }catch(e){}
  if(!needLogin('/checkout')) return;
  location.href = '/checkout';
}
/* ---- wishlist ---- */
function readWish(){ try{ return JSON.parse(lsGet('harsh_wish')||'[]'); }catch(e){ return []; } }
function writeWish(w){ lsSet('harsh_wish', JSON.stringify(w)); }
function toggleWish(ev, btn){
  if(ev){ ev.preventDefault(); ev.stopPropagation(); }
  const id = btn.dataset.id, name = btn.dataset.name, price = Number(btn.dataset.price)||0, img = btn.dataset.img||'';
  const w = readWish(); const i = w.findIndex(x=>x.id===id);
  if(i>=0) w.splice(i,1); else w.push({id:id, name:name, price:price, img:img});
  writeWish(w); paintWishHearts();
}
function paintWishHearts(){
  const ids = new Set(readWish().map(x=>x.id));
  document.querySelectorAll('.wheart, .imgbtn[data-id]').forEach(function(b){
    const on = ids.has(b.dataset.id);
    b.classList.toggle('on', on);
    const g = b.querySelector('.wg');
    if(g) g.textContent = on ? '\u2665' : '\u2661';
    else b.innerHTML = on ? '\u2665' : '\u2661';
  });
}
function shareProduct(btn){
  const name = (btn && btn.dataset.name) || document.title;
  const url = location.href;
  if(navigator.share){
    navigator.share({title: name, text: name + ' \u2014 ' + SHOPNAME, url: url}).catch(function(){});
  } else {
    window.open('https://wa.me/?text=' + encodeURIComponent(name + ' \u2014 ' + SHOPNAME + '\n' + url), '_blank');
  }
}
function wishDel(id){ writeWish(readWish().filter(x=>x.id!==id)); wishPage(); }
function wishToCart(id){
  const it = readWish().find(x=>x.id===id); if(!it) return;
  const c = readCart(); const ex = c.find(x=>x.id===id);
  if(ex) ex.qty++; else c.push({id:it.id, name:it.name, price:it.price, qty:1, img:it.img||''});
  writeCart(c); paintBadge(); alert('Cart me daal diya! \u2705');
}
function wishPage(){
  const el = document.getElementById('wishList'); if(!el) return;
  const w = readWish();
  if(!w.length){ el.innerHTML = '<div class="empty"><div class="big">&#9825;</div><h3>Wishlist khaali hai</h3><p>Product par &#9825; dabao — yahan save ho jayega.</p><a class="btn order" style="display:inline-block;margin-top:14px" href="/">Shopping Karo</a></div>'; return; }
  el.innerHTML = '<div class="grid">' + w.map(function(it){
    return '<div class="pcard"><div class="pimg" style="min-height:130px">' +
      (it.img ? '<img src="' + esc(it.img) + '" style="width:100%;height:130px;object-fit:cover" alt="">' : '<span style="font-size:44px">&#128722;</span>') +
      '</div><div style="padding:10px"><b>' + esc(it.name) + '</b><div style="color:#666;margin:5px 0">&#8377;' + it.price + '</div>' +
      '<div style="display:flex;gap:8px"><button class="btn cart" style="flex:1;padding:9px" onclick="wishToCart(\'' + it.id + '\')">+ Cart</button>' +
      '<button class="btn2 ghost" onclick="wishDel(\'' + it.id + '\')" title="hatao">&#128465;</button></div></div></div>';
  }).join('') + '</div>';
}
paintWishHearts();
if(document.getElementById('wishList')) wishPage();
function sendBuy(name, price){
  const a = readAddr() || {};
  postOrder([{name:name, price:price, qty:1}], price, a);
  const txt = 'NEW ORDER — ' + SHOPNAME + '\n\n1) ' + name + ' — Rs.' + price + ' x1 = Rs.' + price +
    '\n*Total: Rs.' + price + '*\n\n' + addrBlock(a) +
    '\n*Date: ' + new Date().toLocaleString('en-IN', {timeZone:'Asia/Kolkata'}) + '*\n' + location.origin;
  window.open('https://wa.me/__WANUM__?text=' + encodeURIComponent(txt), '_blank');
}
function goCheckout(){
  if(!needLogin('/cart')) return;
  try{ sessionStorage.removeItem('harsh_buy'); }catch(e){}
  location.href = '/checkout';
}
function waOrder(){
  const c = readCart();
  if(!c.length){ alert('Cart khaali hai! Pehle kuch add karo.'); return; }
  if(!needLogin('/cart')) return;
  openAddr({type:'cart'});
}
function sendCart(){
  const c = readCart();
  if(!c.length) return;
  const a = readAddr() || {};
  const total = c.reduce((s,it)=>s+it.price*it.qty,0);
  postOrder(c.map(it=>({name:it.name, price:it.price, qty:it.qty})), total, a);
  const lines = c.map((it,i)=>(i+1)+') '+it.name+' — Rs.'+it.price+' x '+it.qty+' = Rs.'+(it.price*it.qty));
  const txt = 'NEW ORDER — ' + SHOPNAME + '\n\n' + lines.join('\n') +
    '\n\n*Total: Rs.' + total + '*\n\n' + addrBlock(a) +
    '\n*Date: ' + new Date().toLocaleString('en-IN', {timeZone:'Asia/Kolkata'}) + '*\n' + location.origin;
  window.open('https://wa.me/__WANUM__?text=' + encodeURIComponent(txt), '_blank');
}
function renderDeliver(){
  const el = document.getElementById('dline'); if(!el) return;
  const a = readAddr();
  if(!a){ el.innerHTML = '<span style="color:#999">Abhi koi address nahi — <b>Address</b> button se add karo</span>'; return; }
  el.textContent = a.name + ', ' + a.flat + (a.area ? ', ' + a.area : '') + ', ' + a.post + ' — Pin ' + a.pin + ', ' + a.district + ', ' + a.state +
    (a.lat ? ' (GPS: ' + a.lat + ',' + a.lng + ')' : '');
}
function openLb(src){ const lb = document.getElementById('lb'); if(!lb) return; document.getElementById('lbimg').src = src; if(!lb.classList.contains('open')){ try{ history.pushState({lb:1}, ''); }catch(e){} } lb.classList.add('open'); }
function closeLb(){ const lb = document.getElementById('lb'); if(!lb || !lb.classList.contains('open')) return; if(history.state && history.state.lb){ history.back(); } else { lb.classList.remove('open'); } }
window.addEventListener('popstate', function(){ const lb = document.getElementById('lb'); if(lb && lb.classList.contains('open')) lb.classList.remove('open'); });
function openCancel(){ var b=document.getElementById('cxlBox'); if(b){ b.style.display='flex'; } }
function closeCancel(){ var b=document.getElementById('cxlBox'); if(b){ b.style.display='none'; } }
function submitCancel(){
  var r=document.querySelector('input[name=cxlR]:checked');
  var e=document.getElementById('cxlErr');
  if(!r){ if(e){ e.style.display='block'; e.textContent='Please choose a reason'; } return; }
  var c=(document.getElementById('cxlC')||{}).value || '';
  var b=document.getElementById('cxlGo');
  if(b){ b.disabled=true; b.textContent='Cancelling...'; }
  fetch(location.pathname+'/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({reason:r.value,comment:c.trim()})})
  .then(function(x){ return x.json(); })
  .then(function(j){ if(j.ok){ location.reload(); return; } if(b){ b.disabled=false; b.textContent='Submit & Cancel'; } if(e){ e.style.display='block'; e.textContent=(j&&j.err)||'Cancel failed - try again'; } })
  .catch(function(){ if(b){ b.disabled=false; b.textContent='Submit & Cancel'; } if(e){ e.style.display='block'; e.textContent='Network error - try again'; } });
}
function pickP(el){
  const main = document.getElementById('pmain'); if(!main) return;
  main.src = el.src;
  el.parentNode.querySelectorAll('img').forEach(x=>x.classList.remove('act'));
  el.classList.add('act');
}
function cartPage(){
  const root = document.getElementById('cartroot'); if(!root) return;
  const c = readCart();
  const a = readAddr();
  const abox = a ? '<div class="addrbox"><b>\U0001f4cd Deliver to:</b> ' + a.name + ', ' + a.flat + ', ' + a.post +
      ' — ' + a.district + ' (' + a.pin + ') <button class="chg2" onclick="openAddr(null)">Change</button></div>' : '';
  if(!c.length){
    root.innerHTML = '<div class="empty"><div class="big">\U0001f6d2</div><h3>Cart khaali hai</h3><p>Products dekho aur + Add to Cart dabao.</p><a class="btn order" style="margin-top:14px;display:inline-block" href="/">Shopping Shuru Karo</a></div>';
    return;
  }
  const total = c.reduce((s,it)=>s+it.price*it.qty,0);
  let rows = c.map(it=>
    '<div class="citem">'+
    (it.img? '<img src="'+it.img+'">' : '<div style="width:56px;height:50px;background:#f0f0f0;border-radius:8px;display:flex;align-items:center;justify-content:center">\U0001f6d2</div>')+
    '<div class="ci-n">'+it.name+'<div style="font-weight:normal;color:#888;font-size:12px">Rs.'+it.price+' each</div></div>'+
    '<div class="qty"><button onclick="cq(\''+it.id+'\',-1)">&minus;</button><span>'+it.qty+'</span><button onclick="cq(\''+it.id+'\',1)">+</button></div>'+
    '<div class="ci-p">Rs.'+(it.price*it.qty)+'</div>'+
    '<button class="rmx" onclick="crm(\''+it.id+'\')">\u2715</button>'+
    '</div>').join('');
  root.innerHTML = abox + rows +
    '<div class="cfoot"><div class="ctotal">Total: <span>Rs.'+total+'</span></div>'+
    '<button class="btn order" onclick="goCheckout()">\U0001f512 Checkout Kare \u2014 Payment Option</button></div>';
}
function cq(id, d){
  const c = readCart(), it = c.find(x=>x.id===id); if(!it) return;
  it.qty += d; if(it.qty<1) it.qty = 1;
  writeCart(c); cartPage();
}
function crm(id){ writeCart(readCart().filter(x=>x.id!==id)); cartPage(); }
function pick(pid, el){
  const main = document.getElementById('img-'+pid); if(!main) return;
  main.src = el.src;
  el.parentNode.querySelectorAll('img').forEach(x=>x.classList.remove('act'));
  el.classList.add('act');
}
document.addEventListener('DOMContentLoaded', function(){
  try{
    if(!readAddr()){
      const raw = document.body.dataset.aaddr;
      if(raw){ const a = JSON.parse(raw); if(a && a.flat) writeAddr(a); }
    }
  }catch(e){}
  paintBadge(); cartPage(); renderDeliver();
});

/* ---- password dekhao 👁 (show/hide toggle) ---- */
(function(){
  var list = document.querySelectorAll('input[type="password"]');
  for(var i = 0; i < list.length; i++){
    (function(inp){
      try{
        var p = inp.parentElement;
        if(!p) return;
        if(getComputedStyle(p).position === 'static'){ p.style.position = 'relative'; }
        inp.style.paddingRight = '42px';
        var b = document.createElement('button');
        b.type = 'button';
        b.textContent = '\u{1F441}';
        b.title = 'Password dikhao / chhupao';
        b.style.cssText = 'position:absolute;right:6px;top:' +
          (inp.offsetTop + inp.offsetHeight / 2) + 'px;transform:translateY(-50%);' +
          'background:none;border:0;cursor:pointer;font-size:16px;line-height:1;padding:4px;';
        b.addEventListener('click', function(){
          var show = (inp.type === 'password');
          inp.type = show ? 'text' : 'password';
          b.textContent = show ? '\u{1F648}' : '\u{1F441}';
          try{ inp.focus(); }catch(e){}
        });
        p.appendChild(b);
      }catch(e){}
    })(list[i]);
  }
})();
</script>
</body></html>"""

# ============================================================ app.js (sirf ek JS file)
@app.get("/app.js")
def r_app_js():
    try:
        wa = get_settings()["wa"]
    except Exception:
        wa = WA_NUMBER
    inner = JS
    i = inner.find("<script>")
    if i >= 0:
        inner = inner[i + 8:]
    i = inner.rfind("</script>")
    if i >= 0:
        inner = inner[:i]
    body = (inner + "\n" + ADMIN_JS + CHECKJS + """
if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js').catch(function(){});}
""").replace("__WANUM__", wa)
    resp = make_response(body)
    resp.headers["Content-Type"] = "application/javascript; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.json")
def r_manifest():
    m = {"name": "ApnaShopStore",
         "short_name": "ApnaShopStore",
         "description": "Watches, LED Lights, Fans, Clocks - best daam mein",
         "start_url": "/", "scope": "/", "display": "standalone",
         "background_color": "#0d1b38", "theme_color": "#16213e",
         "lang": "hi-IN",
         "icons": [
             {"src": "/icon-192.png", "sizes": "192x192",
              "type": "image/png", "purpose": "any maskable"},
             {"src": "/icon-512.png", "sizes": "512x512",
              "type": "image/png", "purpose": "any maskable"}]}
    resp = make_response(json.dumps(m))
    resp.headers["Content-Type"] = "application/manifest+json"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


def _png_resp(b64):
    resp = make_response(base64.b64decode(b64))
    resp.headers["Content-Type"] = "image/png"
    resp.headers["Cache-Control"] = "public, max-age=604800"
    return resp


@app.get("/icon-192.png")
def r_icon192():
    return _png_resp("iVBORw0KGgoAAAANSUhEUgAAAMAAAADACAIAAADdvvtQAAAC5ElEQVR42u3dsW0CQRCG0eV0KW6AKpxRCwXSDr24AmcOT/hA3M7874ssOUNPM7vYcKfz5TqkvS1eAgGkw1r/fvq5P7wcerKv27cJJCtMAAkgASQBpCOv8du3NcW2/f6OCSQrTAAJIAEkvfcWps/cZerefE2gufRYYXqpcm+8AWT8ANRFT8X3/QEyewASQMZP0b9bA2R5AeT2DpDxA5Di9ABkfwFk/ACUrKf6f50DZPYAJIAyx0+DT00BZHkB5PYOkPEDED0Ayf4CyPgBqLmeTt95ApDZA5AAyhk/zb6zCyDLCyC3d4CMH4DoAUj2F0DGD0AN9XT9xm2AzB6ABFDv8dP4iREAWV4ACaDG46f3E48AsrwAmrj2D1wDyPgBiB6AWupJeGAoQALI+AHI0QcgAWT82F8AWV4A1daTM36sMAFkeQHUSU/U/rLCBJDxA5CjD0ACyPixvwCyvAAqqSdz/DgDCSDLC6DqemL3lxUmgIyfQ1vpwdQEat7MQ64nIDcvgOipccZa6KEHIEcfgIwfZyB60saPFUYPQO3GT623thd6ZAJZXgAZPzX/LrvQo1BA7u0AqbaewoAcfQCixxlI2eOnJCDLCyB6muixwpQEyPgBiJ5WesoAcm8HSA3HTw1AltfMrV704VP0VpgAar4iu36JB0COPgDRA5AAUtz4AcizVwASQJYXQErUMzz2mx6ABJDlBZCGZ6aKHoAOPkEDJOMHIHoAogcgAeQEbfwAZHkBJICMH4AcgOgByOwBSAAZPwDRozxAu0/Q9AAkgCwvgOgBSIoEtOMEbfwAZHkBRA9AAsj4UTCg50/Q9ABk9gAkgIwfgIIOQPQAJIAsL4DoAYgeAfSfE7QAMn4AogcgegCSANo8QRs/AFleAAkg4wegoAMQPQCZPQAJIONHQYDoAWj/CZoegASQ5QUQPbLCBJAAEkDSGGOs27/2eQaZQAJIAAkgCSABpHk6nS9Xr4JMIAGkgv0CMo4MuFqUgygAAAAASUVORK5CYII=")


@app.get("/icon-512.png")
def r_icon512():
    return _png_resp("iVBORw0KGgoAAAANSUhEUgAAAgAAAAIACAIAAAB7GkOtAAAJa0lEQVR42u3dwU0DSRiEUYzmahIgCm6OhQBJh1yIgAPigIWNMZ6hu+q960p7QKv6fnqkZbd/PNwB0OfejwBAAAAQAAAEAAABAEAAABAAAAQAgGksZ/7Z28urHxDA1B6en/wGAIAAACAAAAIAgAAAIAAACAAAAgCAAAAgAAAIAAACAIAAACAAAAgAAAIAgAAAIAAArGFZ41965i+QAXCFNf5Gr98AAEoJAIAAACAAAAgAAAIAgAAAIAAACAAAAgCAAAAgAAAIAAACAIAAACAAAKxq8SOAea3xR0JO8Yee/AYANK4/AgCUcv4LAOD8RwCAmvV3/gsAAAIA1Jz/CABQuv7efwQAcPsjAEAN578AAM5/BACw/ggAkM37jwAAzn8EALD+CACQzfuPAADOfwQAqFl/578AAG5/BAAAAQCyz3/vPwIANK4/AgCUcv4LAOD8RwAA648AANm8/wgA4PxHAICa9Xf+CwDg9kcAABAAIPv89/4jAEDj+iMAAAgA0HT+e/8RAKBx/REAoJTzXwAA5z8CAFh/BADIXn/vPwIAgAAAzn8EAAhefxAAAAEAms5/7z8IADSuPwgAlHL+IwDg/EcAAOuPAADZ6+/9BwEAEACg5vwHAYDS9ff+gwAAIADg/EcAgOD1BwEAQACg6fz3/oMAQOP6gwBA6fo7/xEAAAQAas5/EAAoXX/vPwgAAAIAzn8QAAhefxAAAAQAms5/7z8IADSuPwgAWH8QAGji/QcBAOc/CADUrL/zHwEAQACg5vwHAYDS9ff+gwAAIADg/AcBgOD1BwEA6w8CAE28/yAA4PwHAYCa9Xf+IwAACADUnP8gAFC6/t5/EAAABABqzn8QAChdf+8/CAC4/UEAoIbzHwEA5z8IAFh/EADI5v0HAQDnPwgA1Ky/8x8BAEAAoOb8BwGA0vX3/oMAgNsfBABqOP8RAHD+gwCA9QcBgGzefxAAcP6DAID1BwGAbN5/EABw/oMAQM36O/8RAHD7gwAAIACQff57/0EAoHH9QQCglPMfAQDnPwgAWH8QAMjm/QcBAOc/CADUrL/zHwEAtz8IAAACANnnv/cfBAAa1x8EAAABgKbz3/sPAgCN6w8CAKWc/wgAOP9BAMD6gwBg/bN5/0EAABAAcP6DAGD9AQEAQABw/kfw/oMAQOP6gwBAKec/AgDOfxAArL/1BwHA+mfz/oMAACAAOP8BAcD6Z/P+gwAAIAA4/53/IABYf0AAABAAnP8RvP8gAODxBwQA6+/8BwEAQABw/gMCgPWP4P0HAQBAAHD+O/9BALD+gAAAIAA4/yN4/0EAsP6AAGD9AQGAbN5/EACc/4AAYP2d/yAAAAgAzn9AALD+Ebz/IAAACADOf+c/CADWHxAArD8gABDB+w8CgPMfEACsv/MfBAAAAcD5DwgA1j+C9x8EAAABwPkPCADWP5v3HwQA6w8IADj/YRiLHwHOfz8TOfQbAFg6rL8AACAA4PzH+S8AYP2x/gIAYP0FAOc/IABYf3D+CwDWH+uPAADWHwHA+Q8IANYf5z8CAFh/BADnP9YfAcD6AwIAOP8RAJz/WH8EAOsPCADWH+c/AgBYfwQA5z/WHwHA+gMCADj/EQCc/1h/AQDrj/UXAAAEAOc/OP8FAOuP9fdDEACsP9YfAQBAAHD+4/xHALD+WH8EALD+CADOf0AAsP44/xEAwPojADj/AQHA+uP8RwCw/lh/BACw/ggAzn9AALD+OP8RAMD6IwA4/7H+CADWHxAAwPmPADj/wfoLANYf648AYP0BAQCc/wgAzn+sPwKA9QcEAHD+IwA4/7H+CADWH+uPAAAgADj/cf4jAFh/rD8CgPXH+iMAAAgAzn+c/wgA1h/rjwAA1h8BwPkPCADWH+c/AgBYfwTA+Q8gANYf5z8IgPXH+oMAgPUHAXD+A70WPwJXngr6DwO/AQDWHwEA57/1RwAAEADA+Y8AANYfAQCsPwIAq/MFGAQAnP8gAGD9QQDA+oMAEMgHABAAcP6DAID1BwEAQADA+Q8CQIrmL8DWHwEA6w8CAIAAgPMfBACsPwgAWQq/AFt/BAAAAQDnPwgAWH8QALD+IACE8n+BBgEA5z8IAFh/EAAABIBAJR8AnP8IADSy/ggAWH8QAAAEAJz/IADUyf4CbP0RAHD7gwAAIADg/AcBAOsPAkCTyC/A1h8BAEAAoIbzHwEA6w8CACf4K2AgAOD8BwEA6w8CANYfBAAAASBFzBdg5z8CAI2sPwIA1h8EAAABAOc/CAB8MfsXYOuPAIDbHwQAAAEA5z8IAFh/EAD4NOkXYOuPAAAgAFDD+Y8AgPUHAYCr+DOQIADg/AcBAOsPAgDWHwQAAAEgxURfgJ3/CAA0sv4IAFh/EAAABACc/yAA8AvjfwG2/ggAuP1BAAAQAHD+gwCA9QcBgMv4v0CDAIDzHwQArD8IAFh/EAAC+QAAAgDOfxAAsP4gAGD9QQAAEABSDPUF2PmPAEAj648AgPUHAQBAAMD5DwIANzPCF2DrjwAAIABQw/mPAID1BwGArfzvBwDrDwIAIABQw/kPAoD1BwEA6w8CABvwZyBBAMD5DwIA1h8EAKw/CAAAAkCKjb8AO/9BAGhk/UEAsP6AAAAgADj/QQBgI9t8Abb+IAAACAA1nP8gAFh/QAAYw9ofAKw/CAAAAkAN5z8IANYfEACsPyAA/Dt/BhIEAJz/IABg/UEAwPqDAAAgAKS4+Rdg5z8IAI2sPwgAAAKA8x8QAKw/IAAM4VZfgK0/CAAAAkAN5z8IANYfEABm8PcPANYfBAAAAaCG8x8EAOsPCADWHxAABufPQIIAgPMfBACsPwgAAAIAzn8QAFJc8QXY+oMA4PYHBAAAAcD5DwgAo/vVBwDrDwKA2x8QAAAEAOc/IABYf0AAGNglX4CtPwgAAAJADec/CADWHxAArD8gAEzNn4EEAQDnPwgAWH8QAAAEAOc/IACk+PYLsPUHAcDtDwgAAAKA8x8QAOZ29AHA+oMA4PYHBAAAAcD5DwgA1h8QAKb18QXY+oMAACAA1HD+gwBg/QEBAEAAABAAAAQAAAEAQAAAEAAABAAAAQBAAAAQAAAEAIAfLGv8S4/+ODgAfgMAQAAAEAAABAAAAQBAAAAQAAAEAAABAEAAABAAAAQAAAEAQAAABAAAAQBAAAAQAADC7PaPBz8FAL8BACAAAAgAAAIAgAAAIAAACAAAAgDAwN4BN9mpn2qN3IcAAAAASUVORK5CYII=")


@app.get("/sw.js")
def r_sw():
    sw = """const C = 'harsh-v1';
self.addEventListener('install', function(e){ self.skipWaiting(); });
self.addEventListener('activate', function(e){ e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', function(e){
  var r = e.request;
  if(r.method !== 'GET' || r.url.indexOf(self.location.origin) !== 0) return;
  e.respondWith(fetch(r).then(function(resp){
    var cacheable = resp && resp.ok && (
      r.url.indexOf('/app.js') >= 0 || r.url.indexOf('/icon-') >= 0 ||
      r.url.indexOf('manifest') >= 0 || r.url.slice(-1) === '/');
    if(cacheable){ var cl = resp.clone(); caches.open(C).then(function(c){ c.put(r, cl); }); }
    return resp;
  }).catch(function(){
    return caches.open(C).then(function(c){ return c.match(r); }).then(function(x){
      return x || Response.error(); });
  }));
});"""
    resp = make_response(sw)
    resp.headers["Content-Type"] = "application/javascript; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"
    return resp



# ============================================================ ROUTES
@app.get("/")
def r_home():
    return home()


@app.get("/cart")
def r_cart():
    return chrome(CARTPAGE, title="My Cart", user=current_user())


@app.route("/register", methods=["GET", "POST"])
def r_register():
    if request.method == "GET":
        return auth_page("register", next=safe_next(request.args.get("next")),
                         err=request.args.get("err", ""))
    nxt = safe_next(request.form.get("next"))
    name = (request.form.get("name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    phone = re.sub(r"\D", "", request.form.get("phone") or "")
    if phone.startswith("91") and len(phone) == 12:
        phone = phone[2:]
    pw = request.form.get("password") or ""
    if len(name) < 2:
        return auth_page("register", err="Naam zaroori hai (min2 characters)", v_name=name, v_email=email, v_phone=phone, next=nxt)
    if not ok(email):
        return auth_page("register", err="Sahi email daalo", v_name=name, v_email=email, v_phone=phone, next=nxt)
    if len(phone) != 10:
        return auth_page("register", err="10-digit mobile number daalo", v_name=name, v_email=email, v_phone=phone, next=nxt)
    if len(pw) < 6:
        return auth_page("register", err="Password min6 characters ka hona chahiye", v_name=name, v_email=email, v_phone=phone, next=nxt)
    try:
        d = db()
        if d.users.find_one({"email": email}) is not None:
            return auth_page("register", err="Is email se account pehle se hai — Login karo", v_name=name, v_email=email, v_phone=phone, next=nxt)
        pid = uuid.uuid4().hex
        code = "%06d" % secrets.randbelow(1000000)
        d.otps.delete_many({"purpose": "reg", "email": email})
        d.otps.insert_one({"id": pid, "purpose": "reg", "email": email,
                           "name": name, "phone": phone,
                           "pw": generate_password_hash(pw),
                           "next": nxt, "code": code, "tries": 0,
                           "exp": dt.datetime.utcnow() + dt.timedelta(minutes=5),
                           "created_at": dt.datetime.utcnow()})
        sent = _mail_send(email, "ApnaShopStore — Email Verify OTP",
                          "Aapka OTP: %s\nYe code sirf 5 minute valid hai. "
                          "Agar aapne account nahi banaya to ye email ignore karo." % code)
        return reg_otp_page(pid, email, sent, code, err="")
    except Exception as e:
        print("register:", repr(e))
        return auth_page("register", err="Server busy — thodi der baad try karo", v_name=name, v_email=email, v_phone=phone, next=nxt)


REGOTP = """
<div class="authwrap"><div class="authcard">
 <div class="ah"><div class="lg">&#9993; Email Verify</div><p>Account banane ke liye OTP daalo</p></div>
 {% if err %}<div class="err">&#9888; {{ err }}</div>{% endif %}
 {% if okm %}<div class="err" style="background:#e8f5e9;color:#2e7d32;border:1px solid #a5d6a7">{{ okm }}</div>{% endif %}
 <p style="font-size:14px;color:#555;margin-bottom:12px">6-digit OTP bheja gaya hai:<br><b>{{ email }}</b> par</p>
 {% if demo %}<div class="err" style="background:#fff3cd;color:#8a6d00;border:1px solid #ffe08a">Demo mode: OTP = <b>{{ demo }}</b></div>{% endif %}
 <form method="post" action="/register/verify">
  <input type="hidden" name="pid" value="{{ pid }}">
  <div class="field"><label>OTP Daalo</label><input type="text" name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" placeholder="6-digit code" required autofocus></div>
  <button class="subm" type="submit">Verify &amp; Create Account &#10003;</button>
 </form>
 <form method="post" action="/register/resend" style="margin-top:10px">
  <input type="hidden" name="pid" value="{{ pid }}">
  <button class="subm" type="submit" style="background:#fff;color:#2563eb;border:1.5px solid #2563eb">OTP Dobara Bhejo</button>
 </form>
 <div class="sw"><a href="/register">Email/Details badlo</a></div>
</div></div>
"""


def reg_otp_page(pid, email, sent, code, err="", okm=""):
    return render_template_string(
        chrome(REGOTP, title="Email Verify", user=None),
        pid=pid, email=email, demo=("" if sent else code),
        err=err, okm=okm)


@app.post("/register/verify")
def r_register_verify():
    pid = (request.form.get("pid") or "").strip()
    code = re.sub(r"\D", "", request.form.get("code") or "")
    try:
        d = db()
        o = d.otps.find_one({"id": pid, "purpose": "reg"})
        if not o:
            return auth_page("register", err="Session khatam — details dobara bharo")
        nxt = safe_next(o.get("next"))
        if o.get("exp") and o["exp"] < dt.datetime.utcnow():
            d.otps.delete_one({"id": pid, "purpose": "reg"})
            return auth_page("register", err="OTP expire ho gaya — dobara se register karo")
        if int(o.get("tries") or 0) >= 5:
            d.otps.delete_one({"id": pid, "purpose": "reg"})
            return auth_page("register", err="Bahut galat OTP — details dobara bharo")
        if code != str(o.get("code")):
            d.otps.update_one({"id": pid, "purpose": "reg"}, {"$inc": {"tries": 1}})
            left = max(5 - int(o.get("tries") or 0) - 1, 0)
            return reg_otp_page(pid, o["email"], False, "", err="Galat OTP — %d try bache" % left)
        if d.users.find_one({"email": o["email"]}) is not None:
            d.otps.delete_one({"id": pid, "purpose": "reg"})
            return auth_page("register", err="Is email se account ban chuka — Login karo")
        uid = uuid.uuid4().hex
        d.users.insert_one({"id": uid, "name": o.get("name", ""), "email": o["email"],
                            "phone": o.get("phone", ""), "pw": o.get("pw", ""),
                            "photo": "", "created_at": dt.datetime.utcnow()})
        d.otps.delete_one({"id": pid, "purpose": "reg"})
        session["uid"] = uid
        return _land(nxt, f"Account ban gaya! Welcome, {(o.get('name') or '').split(' ')[0]}")
    except Exception as e:
        print("register_verify:", repr(e))
        return auth_page("register", err="Server busy — thodi der baad try karo")


@app.post("/register/resend")
def r_register_resend():
    pid = (request.form.get("pid") or "").strip()
    try:
        d = db()
        o = d.otps.find_one({"id": pid, "purpose": "reg"})
        if not o:
            return auth_page("register", err="Session khatam — details dobara bharo")
        code = "%06d" % secrets.randbelow(1000000)
        d.otps.update_one({"id": pid, "purpose": "reg"},
                          {"$set": {"code": code, "tries": 0,
                                    "exp": dt.datetime.utcnow() + dt.timedelta(minutes=5)}})
        sent = _mail_send(o["email"], "ApnaShopStore — Email Verify OTP",
                          "Aapka naya OTP: %s\nYe code 5 minute valid hai." % code)
        return reg_otp_page(pid, o["email"], sent, code,
                            okm=("OTP dobara bhej diya!" if sent else ""))
    except Exception as e:
        print("register_resend:", repr(e))
        return auth_page("register", err="Server busy — thodi der baad try karo")


@app.route("/login", methods=["GET", "POST"])
def r_login():
    if request.method == "GET":
        return auth_page("login", next=safe_next(request.args.get("next")),
                         err=request.args.get("err", ""))
    nxt = safe_next(request.form.get("next"))
    email = (request.form.get("email") or "").strip().lower()
    pw = request.form.get("password") or ""
    try:
        u = db().users.find_one({"email": email})
        if u is None or not check_password_hash(u.get("pw", ""), pw):
            return auth_page("login", err="Galat email ya password!", v_email=email, next=nxt)
        session["uid"] = u["id"]
        return _land(nxt, f"Welcome back, {u['name'].split(' ')[0]}!")
    except Exception as e:
        print("login:", repr(e))
        return auth_page("login", err="Server busy — thodi der baad try karo", v_email=email, next=nxt)


@app.get("/logout")
def r_logout():
    was_admin = session.get("admin") is True
    was_store = bool(session.get("store"))
    session.pop("uid", None)
    session.pop("admin", None)
    session.pop("admin_email", None)
    session.pop("store", None)
    if was_admin:
        return redirect("/admin?ok=" + re.sub(r"\s+", "+", "Logout ho gaya — phir se login karo"))
    if was_store:
        return redirect("/store/login?ok=" + re.sub(r"\s+", "+", "Logout ho gaya"))
    return redirect("/?ok=Logout+ho+gaya")


def admin_logged():
    return session.get("admin") is True


def attach_store_names(prods):
    try:
        smap = {str(s["_id"]): (s.get("name") or "Store")
                for s in db().stores.find({}, {"name": 1})}
    except Exception:
        smap = {}
    for x in prods:
        x["store"] = smap.get(str(x.get("store_id") or ""), "Main Shop")
    return prods


@app.route("/admin", methods=["GET", "POST"])
@app.route("/admin/login", methods=["GET", "POST"])
def r_admin():
    if request.method == "GET":
        if not admin_logged():
            return chrome(render_template_string(ADMIN_LOGIN, err="",
                                                 ok=(request.args.get("ok") or ""),
                                                 v_email="", shop_name=SHOP),
                          title="Admin Login")
        try:
            seed_if_needed()
            d = db()
            ps = attach_store_names([norm(p) for p in d.products.find().sort("created_at", -1)])
            s_total = len(ps)
            s_av = sum(1 for x in ps if x["status"] == "available")
            s_oos = s_total - s_av
            cats = get_cats()
            blank = {"id": "", "name": "", "price": "", "mrp": "", "category": "",
                     "rating": 0, "status": "available", "desc": "", "imgs": []}
            stg = get_settings()
            html = render_template_string(
                ADMIN_CSS + ADMIN, p=blank, prods=ps, aemail=(session.get("admin_email") or ADMIN_EMAIL),
                s_total=s_total, s_av=s_av, s_oos=s_oos, cats=cats,
                aok=(request.args.get("ok") or ""), aerr=(request.args.get("err") or ""),
                s_wa=stg["wa"], s_email=stg["email"], s_hours=stg["hours"])
            return chrome(html, title="Admin", user=None)
        except Exception as e:
            print("admin:", repr(e))
            return chrome("<div class='wrap' style='padding:40px0'><h2>Admin panel abhi load nahi ho paya</h2><p>Refresh karo.</p></div>", title="Admin")
    email = (request.form.get("email") or "").strip()
    password = request.form.get("password") or ""
    if ((email == ADMIN_EMAIL and password == ADMIN_PASSWORD)
            or (ADMIN_EMAIL2 and email == ADMIN_EMAIL2
                and password == ADMIN_PASSWORD2)):
        session["admin"] = True
        session["admin_email"] = email
        return redirect("/admin")
    return chrome(render_template_string(ADMIN_LOGIN, err="Galat email ya password!",
                                         ok="", v_email=email, shop_name=SHOP),
                  title="Admin Login")


@app.post("/admin/add")
def r_admin_add():
    if not admin_logged():
        return redirect("/admin")
    f = request.form
    name = (f.get("name") or "").strip()
    if not name:
        return redirect("/admin?err=Name+zaroori+hai")
    try:
        price = int(float(f.get("price") or 0))
        mrp = int(float(f.get("mrp") or 0) or 0)
    except ValueError:
        return redirect("/admin?err=Price+number+mein+daalo")
    if price <= 0:
        return redirect("/admin?err=Selling+price+zaroori+hai")
    status = f.get("status") if f.get("status") in ("available", "oos") else "available"
    desc = (f.get("desc") or "").strip()
    category = (f.get("category") or "").strip() or "General"
    try:
        rating = int(f.get("rating") or 0)
    except ValueError:
        rating = 0
    if rating < 0 or rating > 5:
        rating = 0
    raw = f.get("images") or "[]"
    try:
        imgs = [u for u in json.loads(raw) if isinstance(u, str) and u.startswith("data:image/")][:5]
    except Exception:
        imgs = []
    pid = (f.get("id") or "").strip()
    d = db()
    if pid:
        upd = {"name": name, "price": price, "mrp": mrp,
               "category": category, "rating": rating, "status": status, "desc": desc}
        unset = {}
        if imgs:
            tg_files, tg_warn = tg_store_and_notify(name, price, mrp, category, status, imgs, "update")
            if tg_files:
                upd["tg"] = tg_files
                unset = {"images": "", "image": ""}
            else:
                upd["images"] = imgs
                upd["image"] = imgs[0]
        if unset:
            d.products.update_one(_pid_q(pid), {"$set": upd, "$unset": unset})
        else:
            d.products.update_one(_pid_q(pid), {"$set": upd})
        return redirect("/admin?ok=" + re.sub(r"\s+", "+", "Update ho gaya"))
    tg_files, tg_warn = tg_store_and_notify(name, price, mrp, category, status, imgs, "add")
    doc = {"id": uuid.uuid4().hex, "name": name, "price": price, "mrp": mrp,
           "category": category, "rating": rating, "status": status, "desc": desc,
           "created_at": dt.datetime.utcnow()}
    if tg_files:
        doc["tg"] = tg_files
    elif imgs:
        doc["images"] = imgs
        doc["image"] = imgs[0]
    d.products.insert_one(doc)
    return redirect("/admin?ok=" + re.sub(r"\s+", "+", f"{name} publish ho gaya — {status}"))


# ============================================================ USERS MANAGE
AUSERS = """
<div class="wrap" style="padding-top:20px;padding-bottom:60px">
 <div class="flash">{% if aok %}&#9989; {{ aok }} &nbsp;|&nbsp; {% endif %}{% if aerr %}<span style="color:#c62828">&#9888; {{ aerr }}</span> &nbsp;|&nbsp; {% endif %}<a href="/admin" style="color:#1565c0;font-weight:bold">&#8592; Dashboard</a> &nbsp; <a href="/" style="color:#1565c0">View Site</a></div>
 <h2 style="font-size:19px;margin:14px 0 4px">&#128101; Users Manage — {{ users|length }} account(s)</h2>
 <p style="color:#666;font-size:13.5px;margin-bottom:14px">Har user ka name, email, number, address aur orders yahan dikhte hain. Delete karne par account + uske saare orders permanent hat jayenge.</p>
 {% for u in users %}
 <div class="addrbox" style="border-left-color:#1565c0;padding:14px 16px;margin-bottom:12px">
  <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:flex-start">
   <div style="min-width:230px">
    <b style="font-size:16px">{{ u.name }}</b><br>
    &#128231; <a href="mailto:{{ u.email }}">{{ u.email }}</a><br>
    &#128222; <b>{{ u.phone or "—" }}</b> &nbsp;|&nbsp; &#128197; {{ u.created }}<br>
    &#128230; Orders: <b>{{ u.ocs }}</b>
   </div>
   <div style="flex:1;min-width:250px;background:#f7f7fb;border-radius:8px;padding:10px 12px;font-size:13px;line-height:1.65">
    &#128205; <b>Address</b><br>
    {% if u.address %}
      {{ u.address.get("name", "") }} — &#128222; {{ u.address.get("phone", "") }}<br>
      {{ u.address.get("flat", "") }}{% if u.address.get("area") %}, {{ u.address.get("area") }}{% endif %}<br>
      Post: {{ u.address.get("post", "") }} | Pin: {{ u.address.get("pin", "") }}<br>
      {{ u.address.get("district", "") }}, {{ u.address.get("state", "") }}
      {% if u.address.get("lat") %}<br>GPS: {{ u.address.get("lat") }}, {{ u.address.get("lng") }}{% endif %}
    {% else %}
      <span style="color:#999">Abhi tak address nahi daala</span>
    {% endif %}
   </div>
   <form method="post" action="/admin/userdel" onsubmit="return confirm('Ye account aur uske saare orders delete kar dein? Ye wapas nahi aayega.');">
    <input type="hidden" name="id" value="{{ u.rid }}">
    <button type="submit" style="background:#c62828;color:#fff;padding:9px 16px;border-radius:8px;border:0;font-weight:bold;cursor:pointer;font-family:inherit">&#128465; Delete</button>
   </form>
  </div>
 </div>
 {% else %}
  <div class="addrbox">Koi user nahi mila.</div>
 {% endfor %}
</div>
"""


@app.get("/admin/users")
def r_admin_users():
    if not admin_logged():
        return redirect("/admin")
    try:
        seed_if_needed()
        d = db()
        rows = []
        for u in d.users.find().sort("created_at", -1):
            rid = str(u.get("id") or u.get("_id"))
            ca = u.get("created_at")
            try:
                cstr = fmt_ist(ca, "%d %b %Y") if ca else "—"
            except Exception:
                cstr = "—"
            rows.append({"rid": rid, "name": u.get("name", ""),
                         "email": u.get("email", ""), "phone": u.get("phone", ""),
                         "created": cstr, "address": u.get("address") or None,
                         "ocs": d.orders.count_documents({"uid": rid})})
        html = render_template_string(
            chrome(AUSERS, title="Users Manage", user=current_user()),
            users=rows,
            aok=(request.args.get("ok") or ""),
            aerr=(request.args.get("err") or ""))
        return html
    except Exception as e:
        print("admin_users:", repr(e))
        return redirect("/admin?err=" + re.sub(r"\s+", "+", "Users load nahi hua — try again"))


@app.post("/admin/userdel")
def r_admin_userdel():
    if not admin_logged():
        return redirect("/admin")
    uid = (request.form.get("id") or "").strip()
    if not uid:
        return redirect("/admin/users?err=" + re.sub(r"\s+", "+", "User id nahi mili"))
    try:
        d = db()
        r = d.users.delete_one({"id": uid})
        if r.deleted_count == 0:
            try:
                from bson import ObjectId
                r = d.users.delete_one({"_id": ObjectId(uid)})
            except Exception:
                pass
        oc = d.orders.delete_many({"uid": uid}).deleted_count
        if session.get("uid") == uid:
            session.pop("uid", None)
        if r.deleted_count:
            return redirect("/admin/users?ok=" + re.sub(
                r"\s+", "+", f"Delete ho gaya — user + {oc} orders hataye"))
        return redirect("/admin/users?err=" + re.sub(r"\s+", "+", "User nahi mila"))
    except Exception as e:
        print("userdel:", repr(e))
        return redirect("/admin/users?err=" + re.sub(r"\s+", "+", "Delete fail — try again"))


# ============================================================ ADD CATEGORY
ACAT = """
<div class="wrap" style="padding-top:20px;padding-bottom:60px">
 <div class="flash">{% if aok %}&#9989; {{ aok }} &nbsp;|&nbsp; {% endif %}{% if aerr %}<span style="color:#c62828">&#9888; {{ aerr }}</span> &nbsp;|&nbsp; {% endif %}<a href="/admin" style="color:#1565c0;font-weight:bold">&#8592; Dashboard</a> &nbsp; <a href="/" style="color:#1565c0">View Site</a></div>

 <h2 style="font-size:19px;margin:14px 0 4px">&#10133; Add Category</h2>
 <p style="color:#666;font-size:13.5px;margin-bottom:14px">Yahan nayi category banao — uske baad Product Add karte waqt Category me se <b>Select</b> kar paoge.</p>

 <form method="post" action="/admin/category" style="background:#fff;padding:18px;border-radius:12px;max-width:520px;box-shadow:0 2px 8px rgba(0,0,0,.08);margin-bottom:20px">
  <div class="field"><label>Category ka naam</label>
   <input type="text" name="name" list="sugcat" placeholder="jaise: Bulbs, Wires, Switches" required maxlength="40" autocomplete="off">
   <datalist id="sugcat">{% for c in known %}<option value="{{ c }}">{% endfor %}</datalist>
  </div>
  <div class="field"><label>Emoji (optional — chhoda to &#128230; lagega)</label>
   <input type="text" name="emoji" placeholder="jaise: &#128161;" maxlength="8">
  </div>
  <button type="submit" style="background:#2e7d32;color:#fff;padding:12px 24px;border:0;border-radius:9px;font-weight:bold;font-size:15px;cursor:pointer;font-family:inherit">Add Category &#10003;</button>
 </form>

 <h3 style="font-size:16px;margin-bottom:10px">&#128193; Maujooda Categories ({{ cats|length }})</h3>
 {% for c in cats %}
  <span style="display:inline-flex;align-items:center;gap:8px;background:#fff;border:1.5px solid #e0e0e0;border-radius:20px;padding:6px 8px 6px 16px;margin:0 8px 10px 0;font-size:14px;font-weight:bold">{{ c.emoji }} {{ c.name }} <span style="color:#888;font-weight:normal">({{ c.count }})</span>
   {% if c.name|lower != 'general' %}
   <form method="post" action="/admin/catdel" style="display:inline;margin:0" onsubmit="return confirm('Ye category delete karu?\nIske SAARE products General category me chale jayenge.')">
    <input type="hidden" name="name" value="{{ c.name }}">
    <button type="submit" title="Delete category" style="background:#fdecea;color:#c62828;border:1px solid #ef9a9a;border-radius:50%;width:26px;height:26px;font-size:13px;cursor:pointer;line-height:1">&#128465;</button>
   </form>
   {% endif %}
  </span>
 {% endfor %}
</div>
"""


@app.get("/admin/category")
def r_admin_category():
    if not admin_logged():
        return redirect("/admin")
    try:
        seed_if_needed()
        d = db()
        cats = get_cats()
        for c in cats:
            c["count"] = d.products.count_documents({"category": c["name"]})
        html = render_template_string(
            chrome(ACAT, title="Add Category", user=current_user()),
            cats=cats, known=KNOWN_CATS,
            aok=(request.args.get("ok") or ""),
            aerr=(request.args.get("err") or ""))
        return html
    except Exception as e:
        print("admin_category:", repr(e))
        return redirect("/admin?err=" + re.sub(r"\s+", "+", "Category page load nahi hua"))


@app.post("/admin/category")
def r_admin_category_add():
    if not admin_logged():
        return redirect("/admin")
    name = re.sub(r"\s+", " ", (request.form.get("name") or "")).strip()
    emoji = (request.form.get("emoji") or "").strip()[:8] or "\U0001f4e6"
    if not (2 <= len(name) <= 40):
        return redirect("/admin/category?err=" + re.sub(
            r"\s+", "+", "Category naam2-40 characters ka hona chahiye"))
    d = db()
    existing = d.categories.find_one(
        {"name": {"$regex": "^" + re.escape(name) + "$", "$options": "i"}})
    if existing:
        if existing.get("hidden"):
            d.categories.update_one({"_id": existing["_id"]},
                                    {"$set": {"hidden": False, "emoji": emoji}})
            return redirect("/admin/category?ok=" + re.sub(
                r"\s+", "+", f"Category '{name}' wapas aa gayi!"))
        return redirect("/admin/category?err=" + re.sub(
            r"\s+", "+", "Ye category pehle se maujood hai"))
    if any(c["name"].lower() == name.lower() for c in get_cats()):
        return redirect("/admin/category?err=" + re.sub(
            r"\s+", "+", "Ye category pehle se maujood hai"))
    try:
        db().categories.insert_one(
            {"name": name, "emoji": emoji, "created_at": dt.datetime.utcnow()})
        return redirect("/admin/category?ok=" + re.sub(
            r"\s+", "+", f"Category '{name}' add ho gayi!"))
    except Exception as e:
        print("category_add:", repr(e))
        return redirect("/admin/category?err=" + re.sub(
            r"\s+", "+", "Add nahi hua — thodi der baad try karo"))


@app.post("/admin/catdel")
def r_admin_catdel():
    if not admin_logged():
        return redirect("/admin")
    name = re.sub(r"\s+", " ", (request.form.get("name") or "")).strip()
    if not name or name.lower() == "general":
        return redirect("/admin/category?err=" + re.sub(
            r"\s+", "+", "Ye category delete nahi ho sakti"))
    try:
        d = db()
        #1) us category ke SAARE products -> General
        res = d.products.update_many(
            {"category": {"$regex": "^" + re.escape(name) + "$", "$options": "i"}},
            {"$set": {"category": "General"}})
        #2) category doc: custom -> delete; KNOWN -> hidden tombstone
        rx_name = {"name": {"$regex": "^" + re.escape(name) + "$", "$options": "i"}}
        if any(k.lower() == name.lower() for k in KNOWN_CATS):
            doc = d.categories.find_one(rx_name)
            if doc:
                d.categories.update_one({"_id": doc["_id"]},
                                        {"$set": {"hidden": True}})
            else:
                canon = next(k for k in KNOWN_CATS if k.lower() == name.lower())
                d.categories.insert_one(
                    {"name": canon, "emoji": CAT_EMOJI.get(canon.lower(), "\U0001f4e6"),
                     "hidden": True, "created_at": dt.datetime.utcnow()})
        else:
            d.categories.delete_many(rx_name)
        return redirect("/admin/category?ok=" + re.sub(
            r"\s+", "+",
            f"Category '{name}' delete — {res.modified_count} product General me shift"))
    except Exception as e:
        print("catdel:", repr(e))
        return redirect("/admin/category?err=" + re.sub(
            r"\s+", "+", "Delete nahi hua — thodi der baad try karo"))


# ============================================================ USER ORDERS (admin)
AORDERS = """
<div class="wrap" style="padding-top:20px;padding-bottom:60px">
 <div class="flash">{% if aok %}&#9989; {{ aok }} &nbsp;|&nbsp; {% endif %}{% if aerr %}<span style="color:#c62828">&#9888; {{ aerr }}</span> &nbsp;|&nbsp; {% endif %}<a href="/admin" style="color:#1565c0;font-weight:bold">&#8592; Dashboard</a> &nbsp; <a href="/" style="color:#1565c0">View Site</a></div>
 <h2 style="font-size:19px;margin:14px 0 4px">&#128230; User Orders ({{ orders|length }})</h2>
 <p style="color:#666;font-size:13.5px;margin-bottom:14px">Har order ka status yahan se update karo — user <b>My Orders</b> me live dekh payega (Flipkart jaisa).</p>
 {% for o in orders %}
 <div style="background:#fff;border-radius:12px;padding:14px 16px;margin-bottom:14px;box-shadow:0 2px 8px rgba(0,0,0,.08)">
  <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:center">
   <b>#{{ o.oid }} &middot; {{ o.date }}</b>
   <span class="ostep" style="background:{{ o.chip_bg }}">{{ o.status_label }}</span>
  </div>
  <div style="font-size:13.5px;color:#555;margin:6px 0">{{ o.uname }} &middot; {{ o.uemail }} &nbsp;&#128222; {{ o.phone }}</div>
  {% for it in o.prods %}<div style="font-size:14px;color:#444;padding:2px 0">{{ it.qty }} &times; {{ it.name }} &#8212; &#8377;{{ it.price * it.qty }}</div>{% endfor %}
  <div style="font-size:14px;margin-top:6px">
   {% if o.subtotal is not none %}Items &#8377;{{ o.subtotal }} + Delivery &#8377;{{ o.delivery }} = {% endif %}<b>Total &#8377;{{ o.total }}</b> &nbsp;|&nbsp; {{ o.payment }}
  </div>
  <div style="font-size:12.5px;color:#888;border-top:1px dashed #eee;margin-top:8px;padding-top:8px">&#128205; {{ o.name }}, {{ o.flat }}{% if o.area %}, {{ o.area }}{% endif %}, {{ o.post }} &#8212; Pin {{ o.pin }}, {{ o.district }}, {{ o.state }}</div>
  <div style="font-size:12.5px;color:#888;margin-top:4px">Timeline: {{ o.tl }}</div>
  <form method="post" action="/admin/orderstatus" style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;align-items:center">
   <input type="hidden" name="id" value="{{ o.rid }}">
   <select name="status" style="padding:8px 10px;border-radius:8px;border:1.5px solid #ddd;font-family:inherit;font-size:14px">
    <option value="confirmed" {{ 'selected' if o.status=='confirmed' else '' }}>&#9989; Order Confirmed</option>
    <option value="shipped" {{ 'selected' if o.status=='shipped' else '' }}>&#128666; Shipped</option>
    <option value="out" {{ 'selected' if o.status=='out' else '' }}>&#128665; Out For Delivery</option>
    <option value="delivered" {{ 'selected' if o.status=='delivered' else '' }}>&#128230; Delivered</option>
    <option value="cancelled" {{ 'selected' if o.status=='cancelled' else '' }}>&#10060; Cancelled</option>
   </select>
   <button type="submit" style="background:#1565c0;color:#fff;padding:9px 16px;border:0;border-radius:8px;font-weight:bold;cursor:pointer;font-family:inherit">Status Update &#10003;</button>
  </form>
 </div>
 {% else %}
 <p style="color:#888">Koi order nahi abhi.</p>
 {% endfor %}
</div>
"""


@app.get("/admin/orders")
def r_admin_orders():
    if not admin_logged():
        return redirect("/admin")
    try:
        seed_if_needed()
        d = db()
        rows = list(d.orders.find().sort("created_at", -1).limit(200))
        users = {u.get("id"): u for u in d.users.find()}
        labels = {"confirmed": "&#9989; Order Confirmed", "shipped": "&#128666; Shipped",
                  "out": "&#128665; Out For Delivery", "delivered": "&#128230; Delivered", "cancelled": "&#10060; Cancelled"}
        orders = []
        for o in rows:
            st = str(o.get("status") or "confirmed")
            if st == "placed":
                st = "confirmed"
            u = users.get(o.get("uid")) or {}
            tl = [t.get("s", "") for t in (o.get("timeline") or []) if isinstance(t, dict)]
            tl_s = " &#8594; ".join(tl) if tl else "confirmed"
            created = o.get("created_at")
            try:
                date_s = fmt_ist(created, "%d %b %Y, %I:%M %p")
            except Exception:
                date_s = "—"
            a = o.get("address") or {}
            orders.append({
                "rid": str(o.get("id") or o.get("_id")),
                "oid": (str(o.get("oid12") or "") or str(o.get("id") or "")[:8]),
                "date": date_s,
                "uname": o.get("uname") or u.get("name") or "—",
                "uemail": o.get("uemail") or u.get("email") or "—",
                "phone": o.get("phone") or a.get("phone") or "—",
                "prods": o.get("items") or [],
                "subtotal": o.get("subtotal"), "delivery": o.get("delivery"),
                "total": int(o.get("total") or 0),
                "payment": "&#128176; Cash on Delivery" if o.get("payment") == "cod" else "&#128172; WhatsApp",
                "name": a.get("name") or o.get("name") or "",
                "flat": a.get("flat", ""), "area": a.get("area", ""), "post": a.get("post", ""),
                "pin": a.get("pin", ""), "district": a.get("district", ""),
                "state": a.get("state", ""),
                "status": st, "status_label": labels.get(st, st),
                "chip_bg": "#fdecea" if st == "cancelled" else ("#e8f5e9" if st in ("confirmed", "delivered") else "#e3f2fd"),
                "tl": tl_s})
        html = render_template_string(
            chrome(AORDERS, title="User Orders", user=current_user()),
            orders=orders,
            aok=(request.args.get("ok") or ""),
            aerr=(request.args.get("err") or ""))
        return html
    except Exception as e:
        print("admin_orders:", repr(e))
        return redirect("/admin?err=" + re.sub(r"\s+", "+", "Orders load nahi hue"))


@app.post("/admin/orderstatus")
def r_admin_orderstatus():
    if not admin_logged():
        return redirect("/admin")
    oid = (request.form.get("id") or "").strip()
    st = request.form.get("status") or ""
    if st not in ("confirmed", "shipped", "out", "delivered", "cancelled"):
        return redirect("/admin/orders?err=" + re.sub(r"\s+", "+", "Status galat hai"))
    try:
        d = db()
        q = {"$or": [{"id": oid}, {"_id": oid}]}
        o = d.orders.find_one(q)
        if not o:
            return redirect("/admin/orders?err=" + re.sub(r"\s+", "+", "Order nahi mili"))
        upd = {"status": st}
        cur = str(o.get("status") or "confirmed")
        if st != cur:
            tl = [t for t in (o.get("timeline") or []) if isinstance(t, dict)]
            if not any(t.get("s") == st for t in tl):
                tl.append({"s": st, "t": dt.datetime.utcnow()})
            upd["timeline"] = tl
        d.orders.update_one(q, {"$set": upd})
        return redirect("/admin/orders?ok=" + re.sub(r"\s+", "+", f"Status update ho gaya: {st}"))
    except Exception as e:
        print("orderstatus:", repr(e))
        return redirect("/admin/orders?err=" + re.sub(r"\s+", "+", "Update fail — try again"))


def _pid_q(pid):
    return {"$or": [{"id": pid}, {"_id": pid}]}


@app.post("/admin/toggle")
def r_admin_toggle():
    if not admin_logged():
        return redirect("/admin")
    pid = (request.form.get("id") or "").strip()
    d = db()
    p = d.products.find_one(_pid_q(pid))
    if p:
        new = "oos" if p.get("status") == "available" else "available"
        d.products.update_one({"_id": p["_id"]}, {"$set": {"status": new}})
    return redirect("/admin?ok=" + re.sub(r"\s+", "+", "Status update ho gaya"))


@app.post("/admin/delete")
def r_admin_delete():
    if not admin_logged():
        return redirect("/admin")
    pid = (request.form.get("id") or "").strip()
    r = db().products.delete_one(_pid_q(pid))
    if r.deleted_count:
        return redirect("/admin?ok=" + re.sub(r"\s+", "+", "Delete ho gaya"))
    return redirect("/admin?err=" + re.sub(r"\s+", "+",
        "Delete nahi hua — page refresh karke dobara try karo"))


@app.post("/admin/edit/<pid>")
def r_admin_edit(pid):
    if not admin_logged():
        return redirect("/admin")
    try:
        seed_if_needed()
        p = db().products.find_one(_pid_q(pid))
        if not p:
            return redirect("/admin?err=Product+nahi+mila")
        np = norm(p)
        ps = attach_store_names([norm(x) for x in db().products.find().sort("created_at", -1)])
        s_total = len(ps)
        s_av = sum(1 for x in ps if x["status"] == "available")
        s_oos = s_total - s_av
        cats = get_cats()
        stg = get_settings()
        html = render_template_string(
            ADMIN_CSS + ADMIN, p=np, prods=ps, aemail=(session.get("admin_email") or ADMIN_EMAIL),
            s_total=s_total, s_av=s_av, s_oos=s_oos, cats=cats,
            aok=(request.args.get("ok") or ""), aerr=(request.args.get("err") or ""),
            s_wa=stg["wa"], s_email=stg["email"], s_hours=stg["hours"])
        return chrome(html, title="Edit Product", user=None)
    except Exception as e:
        print("edit:", repr(e))
        return redirect("/admin?err=Edit+load+nahi+hua")


@app.route("/admin/settings", methods=["GET", "POST"])
def r_admin_settings():
    if not admin_logged():
        return redirect("/admin")
    if request.method == "GET":
        stg = get_settings()
        return chrome(render_template_string(
            ADMIN_CSS + SETTPL, s_wa=stg["wa"], s_email=stg["email"], s_hours=stg["hours"],
            aok=(request.args.get("ok") or ""), aerr=(request.args.get("err") or "")),
            title="Contact Settings")
    raw = re.sub(r"\D", "", request.form.get("wa") or "")
    if len(raw) == 10:
        wa = "91" + raw
    elif len(raw) == 11 and raw.startswith("0"):
        wa = "91" + raw[1:]
    elif 12 <= len(raw) <= 15:
        wa = raw
    else:
        return redirect("/admin?err=" + re.sub(r"\s+", "+",
            "WhatsApp number sahi daalo (10-digit ya country code ke saath)"))
    email = (request.form.get("email") or "").strip()
    if not ok(email):
        return redirect("/admin?err=" + re.sub(r"\s+", "+", "Sahi email daalo"))
    hours = (request.form.get("hours") or "").strip()[:80]
    if not hours:
        return redirect("/admin?err=" + re.sub(r"\s+", "+", "Support timing likho"))
    try:
        db().settings.update_one({"_id": "site"},
                                 {"$set": {"wa": wa, "email": email, "hours": hours}},
                                 upsert=True)
        _settings_cache["data"] = None
        _settings_cache["at"] = 0.0
        return redirect("/admin?ok=" + re.sub(r"\s+", "+",
            "Settings save ho gaye — topbar, footer, WhatsApp sab update ho gaya!"))
    except Exception as e:
        print("settings:", repr(e))
        return redirect("/admin?err=" + re.sub(r"\s+", "+",
            "Save fail — thodi der baad try karo"))


@app.get("/p/<pid>")
def r_product(pid):
    user = current_user()
    try:
        seed_if_needed()
        d = db()
        p = d.products.find_one(_pid_q(pid))
        if not p:
            return chrome("<div class='wrap lprompt'><div class='big'>&#128533;</div>"
                          "<h2>Product nahi mila</h2>"
                          "<a class='btn order' style='display:inline-block;margin-top:14px' href='/'>Home par jao</a></div>",
                          title="Product", user=user)
        np = norm(p)
        attach_stores([np])
        rel = [x for x in get_products()
               if x["category"].lower() == np["category"].lower() and x["id"] != np["id"]][:4]
        attach_stores(rel)
        html = render_template_string(
            chrome(PRODUCT, title=np["name"][:60], user=user),
            p=np, addr=ADDR, rel=rel, store=np.get("store"))
        return html
    except Exception as e:
        print("product:", repr(e))
        return chrome("<div class='wrap lprompt'><div class='big'>&#9888;</div>"
                      "<h2>Page load nahi hua</h2>"
                      "<a class='btn order' style='display:inline-block;margin-top:14px' href='/'>Home</a></div>",
                      title="Product", user=user)


DELIVERY_FEE = 40
ETA_DAYS = 5
ORDER_STEPS = [("confirmed", "Order Confirmed"), ("shipped", "Shipped"),
               ("out", "Out For Delivery"), ("delivered", "Delivered")]


def _mail_send(to, subject, body):
    """SMTP configured ho to email bhejo (env: SMTP_HOST/PORT/USER/PASS/MAIL_FROM)."""
    host = (os.environ.get("SMTP_HOST") or "").strip()
    if not host or not to:
        return False
    try:
        import smtplib
        from email.mime.text import MIMEText
        port = int(os.environ.get("SMTP_PORT") or "587")
        user = (os.environ.get("SMTP_USER") or "").strip()
        frm = (os.environ.get("MAIL_FROM") or user or to).strip()
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = frm
        msg["To"] = to
        if port == 465:
            s = smtplib.SMTP_SSL(host, port, timeout=8)
        else:
            s = smtplib.SMTP(host, port, timeout=8)
            try:
                s.starttls()
            except Exception:
                pass
        if user:
            s.login(user, os.environ.get("SMTP_PASS") or "")
        s.sendmail(frm, [to], msg.as_string())
        s.quit()
        return True
    except Exception as e:
        print("mail:", repr(e))
        return False


@app.post("/otp/new")
def r_otp_new():
    uid = session.get("uid")
    if not uid:
        return {"ok": False, "err": "Login zaroori hai"},401
    try:
        j = request.get_json(force=True, silent=True) or {}
        raw_items = j.get("items") or []
        clean = []
        for it in raw_items[:30]:
            try:
                q = max(1, min(99, int(float(it.get("qty") or 1))))
                img = str(it.get("img") or "")
                if not (img.startswith("data:image/") or img.startswith("http")):
                    img = ""
                clean.append({"name": str(it.get("name", ""))[:120],
                              "price": max(0, int(float(it.get("price") or 0))),
                              "qty": q, "img": img[:300000],
                              "pid": str(it.get("id") or it.get("pid") or "")[:64]})
            except Exception:
                continue
        if not clean:
            return {"ok": False, "err": "Cart khaali hai"}
        addr = j.get("address") or {}
        a_clean = {k: str(addr.get(k, ""))[:200]
                   for k in ("name", "phone", "flat", "area", "pin", "post", "district", "state", "lat", "lng")}
        if len(re.sub(r"\D", "", a_clean.get("phone", ""))) != 10:
            return {"ok": False, "err": "Address me10-digit mobile number daalo"}
        d = db()
        u = d.users.find_one({"id": uid}) or {}
        email = (u.get("email") or "").strip().lower()
        if "@" not in email or "." not in email.split("@")[-1]:
            return {"ok": False, "err": "Account ka email sahi nahi hai — pehle profile theek karo"}
        subtotal = sum(c["price"] * c["qty"] for c in clean)
        delivery = DELIVERY_FEE
        total = subtotal + delivery
        code = f"{secrets.randbelow(1000000):06d}"
        otp_id = uuid.uuid4().hex
        now = dt.datetime.utcnow()
        d.otps.delete_many({"uid": uid})
        d.otps.insert_one({"id": otp_id, "uid": uid, "email": email, "code": code,
                           "items": clean, "address": a_clean,
                           "subtotal": subtotal, "delivery": delivery, "total": total,
                           "tries": 0, "exp": now + dt.timedelta(minutes=5),
                           "created_at": now})
        sent = _mail_send(email, "ApnaShopStore — Order Verify OTP",
                          f"Aapka order verify karne ka OTP: {code}\n\n"
                          f"Ye OTP5 minute ke liye valid hai.\n"
                          f"Agar aapne order nahi kiya to ye email ignore karein.\n\n"
                          f"Harsh Electric & Watch House, Kako")
        resp = {"ok": True, "otp_id": otp_id, "email": email, "demo": not sent}
        if not sent:
            resp["demo_code"] = code
        return resp
    except Exception as e:
        print("otp_new:", repr(e))
        return {"ok": False, "err": "Server busy — thodi der baad try karo"}


@app.post("/otp/verify")
def r_otp_verify():
    uid = session.get("uid")
    if not uid:
        return {"ok": False, "err": "Login zaroori hai"},401
    try:
        j = request.get_json(force=True, silent=True) or {}
        otp_id = str(j.get("otp_id") or "")
        code = re.sub(r"\D", "", str(j.get("code") or ""))
        d = db()
        o = d.otps.find_one({"id": otp_id, "uid": uid})
        if not o:
            return {"ok": False, "err": "OTP session khatam — Place Order dobara karo"}
        now = dt.datetime.utcnow()
        if not o.get("exp") or o.get("exp") < now:
            d.otps.delete_one({"id": otp_id})
            return {"ok": False, "err": "OTP expire ho gaya — dobara try karo"}
        if int(o.get("tries") or 0) >= 5:
            d.otps.delete_one({"id": otp_id})
            return {"ok": False, "err": "Bahut galat attempts — naya OTP lo"}
        if code != str(o.get("code")):
            d.otps.update_one({"id": otp_id}, {"$inc": {"tries": 1}})
            return {"ok": False, "err": "Galat OTP — dobara daalo"}
        u = d.users.find_one({"id": uid}) or {}
        a = o.get("address") or {}
        items = o.get("items") or []
        stores = []
        oid12 = ""
        try:
            pids = [str(it.get("pid") or "") for it in items if it.get("pid")]
            pmap = {}
            if pids:
                for pr in d.products.find({"id": {"$in": pids}}):
                    pmap[str(pr.get("id") or "")] = pr
                    sid = str(pr.get("store_id") or "")
                    if sid and sid not in stores:
                        stores.append(sid)
            smap = {}
            sids = {str(pr.get("store_id") or "") for pr in pmap.values() if pr.get("store_id")}
            if sids:
                smap = {x["_id"]: x for x in d.stores.find({"_id": {"$in": list(sids)}})}
            for it in items:
                pr = pmap.get(str(it.get("pid") or ""))
                if pr is None:
                    it["seller"] = {"n": SHOP, "p": WA_PRETTY, "a": ADDR, "o": ""}
                    continue
                sd = smap.get(str(pr.get("store_id") or ""))
                if sd:
                    it["seller"] = {"n": sd.get("name", ""), "p": sd.get("phone", ""),
                                    "a": sd.get("address", ""), "o": sd.get("owner", "")}
                else:
                    it["seller"] = {"n": SHOP, "p": WA_PRETTY, "a": ADDR, "o": ""}
            for _ in range(10):
                oid12 = str(secrets.randbelow(900000000000) + 100000000000)
                if not d.orders.find_one({"oid12": oid12}, {"_id": 1}):
                    break
        except Exception:
            if not oid12:
                oid12 = str(secrets.randbelow(900000000000) + 100000000000)
        doc = {"id": uuid.uuid4().hex, "uid": uid,
               "uname": u.get("name", ""), "uemail": o.get("email", ""),
               "phone": re.sub(r"\D", "", a.get("phone", ""))[:12],
               "name": a.get("name", ""), "address": a,
               "items": items,
               "stores": stores,
               "oid12": oid12,
               "subtotal": int(o.get("subtotal") or 0),
               "delivery": int(o.get("delivery") or DELIVERY_FEE),
               "total": int(o.get("total") or 0),
               "payment": "cod", "status": "confirmed",
               "timeline": [{"s": "confirmed", "t": now}],
               "created_at": now}
        d.orders.insert_one(doc)
        d.otps.delete_one({"id": otp_id})
        return {"ok": True, "oid": doc["id"], "oid12": oid12}
    except Exception as e:
        print("otp_verify:", repr(e))
        return {"ok": False, "err": "Server busy — thodi der baad try karo"}


@app.post("/order")
def r_order():
    if session.get("uid") is None:
        return {"ok": False, "err": "Login zaroori hai — bina account ke order nahi"},401
    try:
        j = request.get_json(force=True, silent=True) or {}
        raw_items = j.get("items") or []
        clean = []
        for it in raw_items[:30]:
            try:
                clean.append({"name": str(it.get("name", ""))[:120],
                              "price": max(0, int(float(it.get("price") or 0))),
                              "qty": max(1, min(99, int(float(it.get("qty") or 1))))})
            except Exception:
                continue
        if not clean:
            return {"ok": False, "err": "empty"}
        addr = j.get("address") or {}
        a_clean = {k: str(addr.get(k, ""))[:200]
                   for k in ("name", "phone", "flat", "area", "pin", "post", "district", "state", "lat", "lng")}
        total = int(j.get("total") or sum(c["price"] * c["qty"] for c in clean))
        doc = {"id": uuid.uuid4().hex, "uid": session.get("uid"),
               "phone": re.sub(r"\D", "", a_clean.get("phone", ""))[:12],
               "name": a_clean.get("name", ""), "address": a_clean,
               "items": clean, "total": total, "status": "placed",
               "created_at": dt.datetime.utcnow()}
        db().orders.insert_one(doc)
        return {"ok": True, "oid": doc["id"]}
    except Exception as e:
        print("order:", repr(e))
        return {"ok": False}




ORDERD = """
<style>
.odwrap{padding-top:14px;padding-bottom:50px}
.backlnk{display:inline-flex;align-items:center;gap:6px;color:#2563eb;font-weight:700;text-decoration:none;font-size:15px;margin-bottom:12px}
.odcard{background:#fff;border-radius:14px;padding:16px;box-shadow:0 2px 10px rgba(0,0,0,.08);margin-bottom:14px}
.odrow{display:flex;gap:12px;align-items:center;padding:10px 0;border-bottom:1px dashed #eee}
.odrow:last-child{border-bottom:none}
.odimg{width:64px;height:64px;object-fit:cover;border-radius:10px;background:#f1f3f8;flex:none}
.odimgph{display:flex;align-items:center;justify-content:center;font-size:26px}
.odnm{font-weight:700;font-size:14.5px;color:#222}
.odpr{color:#666;font-size:13.5px;margin-top:3px}
.odeta{background:linear-gradient(135deg,#0d47a1,#1976d2);border:none;border-radius:14px;padding:15px 17px;font-size:15.5px;color:#fff;box-shadow:0 4px14px rgba(13,71,161,.28);letter-spacing:.2px;margin-bottom:14px}
.odeta b{font-size:17px;letter-spacing:.5px}
.odchip{display:inline-block;padding:5px 12px;border-radius:14px;font-size:13px;font-weight:bold;background:#e8f5e9;color:#2e7d32}
</style>
<div class="wrap odwrap">
 <a class="backlnk" href="/orders">&#8592; My Orders</a>
 <div class="odcard" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
  <div><b>#{{ o.oid }}</b><div style="color:#888;font-size:13px">Placed: {{ o.date }}</div></div>
  <span class="odchip" style="{{ 'background:#fdecea;color:#c62828' if o.status=='cancelled' else '' }}">{{ {'confirmed':'&#9989; Order Confirmed','shipped':'&#128666; Shipped','out':'&#128665; Out For Delivery','delivered':'&#128230; Delivered','cancelled':'&#10060; Cancelled'}.get(o.status, o.status) }}</span>
 </div>
{% if o.status == 'cancelled' %}
 <div class="odeta" style="background:linear-gradient(135deg,#b71c1c,#e53935);box-shadow:0 4px14px rgba(183,28,28,.3)">&#10060; Order Cancelled<div style="font-size:13.5px;font-weight:400;margin-top:5px;opacity:.95">{{ o.cancel_reason }}</div>{% if o.cancel_comment %}<div style="font-size:13px;font-weight:400;opacity:.9;margin-top:3px">{{ o.cancel_comment }}</div>{% endif %}</div>
{% else %}
 <div class="odeta">&#128230; Delivery by <b>{{ o.eta }}</b></div>
{% endif %}
 <div class="odcard">
  <b style="font-size:15px">Order Items</b>
  {% for it in o.prods %}
  <div class="odrow">
   {% if it.img %}<img class="odimg" src="{{ it.img }}" alt="">
   {% else %}<div class="odimg odimgph">&#128230;</div>{% endif %}
   <div style="flex:1;min-width:0">
    <div class="odnm">{{ it.name }}</div>
    <div class="odpr">&#8377;{{ it.price }} &times; {{ it.qty }} = <b>&#8377;{{ it.price * it.qty }}</b></div>
   </div>
  </div>
  {% endfor %}
 </div>
 <div class="odcard">
  <b style="font-size:15px">Payment Details</b>
  {% if o.subtotal is not none %}<div class="odpr">Items total: &#8377;{{ o.subtotal }}</div>{% endif %}
  <div class="odpr">Delivery Charge: &#8377;{{ o.delivery }}</div>
  <div style="font-size:17px;margin-top:6px"><b>Total: &#8377;{{ o.total }}</b></div>
  <div class="odpr">Payment: {{ 'Cash on Delivery' if o.payment == 'COD' else o.payment }}</div>
 </div>
 <div class="odcard">
  <b style="font-size:15px">Delivery Address</b>
  <div class="odpr" style="margin-top:6px">{{ o.address }}</div>
 </div>
{% if o.status == 'cancelled' %}
 <div class="odcard">
  <b style="font-size:15px">Order Status</b>
  <div style="margin-top:10px;color:#c62828;font-weight:800;font-size:15px">&#10060; Cancelled</div>
  <div class="odpr" style="margin-top:6px">Reason: {{ o.cancel_reason }}</div>
  {% if o.cancel_comment %}<div class="odpr">Comment: {{ o.cancel_comment }}</div>{% endif %}
  <div class="odpr" style="color:#999">Cancelled on: {{ o.cancelled_at }}</div>
 </div>
{% else %}
 <div class="odcard">
  <b style="font-size:15px">Order Status</b>
  <ul class="tl" style="margin-top:12px">
  {% for s in o.steps %}
   <li class="{{ 'done' if s.done }}"><span class="st">{{ s.label }}</span>
   {% if s.done and s.date %}<span class="sd">{{ s.date }}</span>{% endif %}</li>
  {% endfor %}
  </ul>
 </div>
{% endif %}
{% if o.status in ('confirmed', 'shipped') %}
 <div class="odcard" style="text-align:center">
  <button type="button" onclick="openCancel()" style="width:100%;padding:13px;border-radius:12px;border:2px solid #c62828;background:#fff;color:#c62828;font-weight:800;font-size:15px;cursor:pointer;font-family:inherit">&#10060; Cancel Order</button>
  <div style="font-size:12.5px;color:#999;margin-top:7px">You can cancel this order any time before Out for Delivery</div>
 </div>
 <div id="cxlBox" style="display:none;position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:400;align-items:center;justify-content:center;padding:16px">
  <div style="background:#fff;border-radius:16px;max-width:430px;width:100%;max-height:86vh;overflow:auto;padding:20px 18px;text-align:left">
   <b style="font-size:17px">Cancel Order</b>
   <p style="font-size:13.5px;color:#777;margin:6px 0 12px">Why do you want to cancel this order? Select a reason below and add a comment if you like.</p>
   <div id="cxlErr" style="display:none;background:#fdecea;color:#c62828;border:1px solid #ef9a9a;border-radius:8px;padding:8px 10px;font-size:13px;margin-bottom:10px"></div>
   <label style="display:flex;gap:9px;align-items:flex-start;padding:9px 10px;border:1.5px solid #e0e0e0;border-radius:10px;margin-bottom:8px;font-size:14px;cursor:pointer"><input type="radio" name="cxlR" value="Ordered by mistake" style="margin-top:3px"> <span>Ordered by mistake</span></label>
   <label style="display:flex;gap:9px;align-items:flex-start;padding:9px 10px;border:1.5px solid #e0e0e0;border-radius:10px;margin-bottom:8px;font-size:14px;cursor:pointer"><input type="radio" name="cxlR" value="Need to change delivery address or contact number" style="margin-top:3px"> <span>Need to change delivery address or contact number</span></label>
   <label style="display:flex;gap:9px;align-items:flex-start;padding:9px 10px;border:1.5px solid #e0e0e0;border-radius:10px;margin-bottom:8px;font-size:14px;cursor:pointer"><input type="radio" name="cxlR" value="Want to modify item quantity or product variant" style="margin-top:3px"> <span>Want to modify item quantity or product variant</span></label>
   <label style="display:flex;gap:9px;align-items:flex-start;padding:9px 10px;border:1.5px solid #e0e0e0;border-radius:10px;margin-bottom:8px;font-size:14px;cursor:pointer"><input type="radio" name="cxlR" value="Expected delivery time is too long" style="margin-top:3px"> <span>Expected delivery time is too long</span></label>
   <label style="display:flex;gap:9px;align-items:flex-start;padding:9px 10px;border:1.5px solid #e0e0e0;border-radius:10px;margin-bottom:8px;font-size:14px;cursor:pointer"><input type="radio" name="cxlR" value="Found a better price elsewhere / Changed my mind" style="margin-top:3px"> <span>Found a better price elsewhere / Changed my mind</span></label>
   <textarea id="cxlC" rows="3" placeholder="Comment (optional): why are you cancelling this order?" style="width:100%;border:1.5px solid #ddd;border-radius:10px;padding:10px;font-family:inherit;font-size:14px;margin-top:8px;box-sizing:border-box"></textarea>
   <div style="display:flex;gap:10px;margin-top:14px">
    <button type="button" onclick="closeCancel()" style="flex:1;padding:12px;border-radius:12px;border:1.5px solid #ccc;background:#fff;font-weight:700;cursor:pointer;font-family:inherit">Back</button>
    <button type="button" id="cxlGo" onclick="submitCancel()" style="flex:1.4;padding:12px;border-radius:12px;border:none;background:#c62828;color:#fff;font-weight:800;cursor:pointer;font-family:inherit">Submit &amp; Cancel</button>
   </div>
  </div>
 </div>
{% endif %}
</div>
"""

@app.get("/order/<oid>")
def r_order_detail(oid):
    user = current_user()
    if not user:
        return redirect("/register?next=" + quote("/orders"))
    try:
        o = db().orders.find_one({"$or": [{"id": str(oid)}, {"_id": str(oid)}]})
    except Exception:
        o = None
    if not o:
        return redirect("/orders?err=" + quote("Order nahi mila"))
    okown = str(o.get("uid", "")) == str(user.get("id", ""))
    if not okown:
        up = str(user.get("phone") or "")
        op = str(o.get("phone") or "")
        okown = bool(up) and up == op
    if not okown:
        return redirect("/orders?err=" + quote("Ye order aapka nahi hai"))
    prods = []
    for it in (o.get("items") or o.get("prods") or []):
        it2 = dict(it)
        if not it2.get("img"):
            try:
                p0 = db().products.find_one({"name": it2.get("name", "")})
                if p0:
                    im0 = norm(p0).get("imgs") or []
                    if im0:
                        it2["img"] = im0[0]
            except Exception:
                pass
        it2.setdefault("img", "")
        prods.append(it2)
    cur = str(o.get("status") or "confirmed")
    if cur == "placed":
        cur = "confirmed"
    step_keys = [s[0] for s in ORDER_STEPS]
    cur_idx = step_keys.index(cur) if cur in step_keys else 0
    created = o.get("created_at")
    if not isinstance(created, dt.datetime):
        try:
            created = dt.datetime.fromtimestamp(int(created or 0), dt.timezone.utc).replace(tzinfo=None)
        except Exception:
            created = dt.datetime.utcnow()
    tl_map = {}
    for t in (o.get("timeline") or []):
        if isinstance(t, dict) and t.get("s"):
            tl_map[t.get("s")] = t.get("t")
    if "confirmed" not in tl_map:
        tl_map["confirmed"] = created
    steps = []
    for i_s, (sk, sl) in enumerate(ORDER_STEPS):
        tt = tl_map.get(sk)
        if isinstance(tt, dt.datetime):
            ts = fmt_ist(tt, "%d %b %Y")
        else:
            ts = ""
        steps.append({"label": sl, "done": i_s <= cur_idx, "date": ts})
    _eta = to_ist(created) + dt.timedelta(days=ETA_DAYS)
    eta_s = f"{_eta.day} {_eta.strftime('%B %Y')}"
    ad = o.get("address") or {}
    if isinstance(ad, dict):
        addr_s = ", ".join(str(ad.get(k, "")) for k in
                           ("name", "phone", "flat", "area", "pin", "post", "district", "state") if ad.get(k))
    else:
        addr_s = str(ad)
    sub_v = o.get("subtotal")
    v = {"oid": (str(o.get("oid12") or "") or str(o.get("id") or o.get("_id") or "")[:8]),
         "date": fmt_ist(created, "%d %b %Y"),
         "status": cur, "prods": prods,
         "subtotal": int(sub_v) if sub_v is not None else None,
         "delivery": int(o.get("delivery")) if o.get("delivery") is not None else DELIVERY_FEE,
         "total": int(o.get("total") or 0),
         "payment": "COD" if str(o.get("payment") or "cod").lower() == "cod" else str(o.get("payment")),
         "address": addr_s, "eta": eta_s, "steps": steps,
         "cancel_reason": str(o.get("cancel_reason") or ""),
         "cancel_comment": str(o.get("cancel_comment") or ""),
         "cancelled_at": fmt_ist(o.get("cancelled_at"), "%d %b %Y, %I:%M %p")}
    return render_template_string(chrome(ORDERD, title="Order Details", user=user), o=v)


@app.post("/order/<oid>/cancel")
def r_order_cancel(oid):
    user = current_user()
    if not user:
        return {"ok": 0, "err": "Login required"}, 401
    try:
        o = db().orders.find_one({"$or": [{"id": str(oid)}, {"_id": str(oid)}]})
    except Exception:
        o = None
    if not o:
        return {"ok": 0, "err": "Order not found"}
    okown = str(o.get("uid", "")) == str(user.get("id", ""))
    if not okown:
        up = str(user.get("phone") or "")
        op = str(o.get("phone") or "")
        okown = bool(up) and up == op
    if not okown:
        return {"ok": 0, "err": "This order is not yours"}
    st = str(o.get("status") or "confirmed")
    if st not in ("placed", "confirmed", "shipped"):
        return {"ok": 0, "err": "This order can no longer be cancelled"}
    j = request.get_json(force=True, silent=True) or {}
    reason = str(j.get("reason") or "").strip()[:160]
    comment = str(j.get("comment") or "").strip()[:500]
    if not reason:
        return {"ok": 0, "err": "Please choose a reason"}
    now = dt.datetime.utcnow()
    upd = {"status": "cancelled", "cancel_reason": reason,
           "cancel_comment": comment, "cancelled_at": now}
    tl = [t for t in (o.get("timeline") or []) if isinstance(t, dict)]
    if not any(t.get("s") == "cancelled" for t in tl):
        tl.append({"s": "cancelled", "t": now})
    upd["timeline"] = tl
    try:
        db().orders.update_one({"_id": o["_id"]}, {"$set": upd})
    except Exception as e:
        print("order_cancel:", repr(e))
        return {"ok": 0, "err": "Server busy - try again"}
    return {"ok": 1}





WISH = """
<div class="wrap" style="padding-top:18px;padding-bottom:50px">
 <div class="sechead"><h2>&#9825; Wishlist</h2></div>
 <div id="wishList"></div>
</div>
"""

PROFILE = """
<div class="wrap" style="padding-top:18px;padding-bottom:50px;max-width:560px">
 <div class="sechead"><h2>&#128100; Manage Profile</h2></div>
 {% if aok %}<div class="ok" style="background:#e8f5e9;color:#2e7d32;border:1px solid #a5d6a7;margin-bottom:12px">{{ aok }}</div>{% endif %}
 {% if aerr %}<div class="ok" style="background:#fdecea;color:#c62828;border:1px solid #ef9a9a;margin-bottom:12px">{{ aerr }}</div>{% endif %}
 <div style="background:#fff;border-radius:14px;padding:18px;box-shadow:0 2px 8px rgba(0,0,0,.08)">
  <div style="display:flex;gap:14px;align-items:center;margin-bottom:16px">
   <div style="width:56px;height:56px;border-radius:50%;background:#e8462b;color:#fff;display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:bold;overflow:hidden;flex:none">{% if u.photo %}<img src="/tgimg/{{ u.photo }}" style="width:100%;height:100%;object-fit:cover" alt="">{% else %}{{ (u.name or '?')[:1]|upper }}{% endif %}</div>
   <div><b style="font-size:17px">{{ u.name }}</b><div style="color:#888;font-size:13.5px">{{ u.email }}</div></div>
  </div>
  <form method="post" action="/profile">
   <div class="field"><label>Naam</label><input type="text" name="name" value="{{ u.name }}" required minlength="2" maxlength="60"></div>
   <div class="field"><label>Mobile Number</label><input type="tel" name="phone" value="{{ u.phone }}" required pattern="[0-9]{10}" maxlength="10" title="10-digit mobile number"></div>
   <button type="submit" style="background:#e8462b;color:#fff;padding:12px 24px;border:0;border-radius:9px;font-weight:bold;font-size:15px;cursor:pointer;font-family:inherit">Save Changes &#10003;</button>
  </form>
  <form method="post" action="/profile/photo" enctype="multipart/form-data" style="margin-top:16px">
   <b style="font-size:15px">&#128247; Profile Photo</b>
   <div style="display:flex;gap:10px;align-items:center;margin-top:8px">
    <input type="file" name="photo" accept="image/png,image/jpeg" required style="flex:1;font-size:14px;font-family:inherit">
    <button type="submit" style="background:#2563eb;color:#fff;padding:9px 16px;border:0;border-radius:8px;font-weight:bold;font-size:14px;cursor:pointer;font-family:inherit">Upload</button>
   </div>
   <p style="color:#888;font-size:12.5px;margin-top:6px">JPG/PNG (max 4MB) &mdash; photo Telegram par save hoti hai</p>
  </form>
  <hr style="margin:18px 0;border:none;border-top:1px solid #eee">
  <b style="font-size:15px">&#128205; Delivery Address</b>
  <p style="color:#666;font-size:14px;margin:8px 0">{{ addr_text or 'Abhi koi address save nahi — Address Badlo se add karo' }}</p>
  <button class="btn2 ghost" onclick="openAddr(null)">Change Address</button>
  <hr style="margin:18px 0;border:none;border-top:1px solid #eee">
  <a href="/orders" style="display:block;padding:10px 0;color:#2563eb;font-weight:bold;text-decoration:none">&#128230; My Orders</a>
  <a href="/logout" style="display:block;padding:10px 0;color:#c62828;font-weight:bold;text-decoration:none">&#128682; Logout</a>
 </div>
</div>
"""

@app.get("/wishlist")
def r_wishlist():
    return chrome(WISH, title="Wishlist", user=current_user())


@app.get("/profile")
def r_profile():
    user = current_user()
    if not user:
        return redirect("/login?next=" + quote("/profile"))
    ad = user.get("address") or {}
    addr_text = ", ".join(str(ad.get(k, "")) for k in
                          ("flat", "area", "post", "district", "state", "pin") if ad.get(k))
    return render_template_string(
        chrome(PROFILE, title="Manage Profile", user=user),
        u=user, addr_text=addr_text,
        aok=request.args.get("ok") or "",
        aerr=request.args.get("err") or "")


@app.post("/profile")
def r_profile_save():
    user = current_user()
    if not user:
        return redirect("/login?next=" + quote("/profile"))
    name = re.sub(r"\s+", " ", (request.form.get("name") or "")).strip()
    phone = re.sub(r"\D", "", (request.form.get("phone") or ""))
    if not (2 <= len(name) <= 60):
        return redirect("/profile?err=" + quote("Naam 2-60 characters ka hona chahiye"))
    if len(phone) != 10:
        return redirect("/profile?err=" + quote("10-digit mobile number daalo"))
    try:
        db().users.update_one({"id": user["id"]},
                              {"$set": {"name": name, "phone": phone}})
        return redirect("/profile?ok=" + quote("Profile update ho gaya"))
    except Exception as e:
        print("profile_save:", repr(e))
        return redirect("/profile?err=" + quote("Save nahi hua — thodi der baad try karo"))


@app.post("/profile/photo")
def r_profile_photo():
    user = current_user()
    if not user:
        return redirect("/login?next=" + quote("/profile"))
    f = request.files.get("photo")
    if not f or not f.filename:
        return redirect("/profile?err=" + quote("Photo choose karo"))
    try:
        raw = f.read()
        if len(raw) > 4 * 1024 * 1024:
            return redirect("/profile?err=" + quote("Photo 4MB se chhoti honi chahiye"))
        ext = (f.filename.rsplit(".", 1)[-1] or "").lower()
        if ext not in ("png", "jpg", "jpeg"):
            return redirect("/profile?err=" + quote("Sirf JPG/PNG chalega"))
        ct = "image/png" if ext == "png" else "image/jpeg"
        uri = "data:%s;base64,%s" % (ct, base64.b64encode(raw).decode())
        oku, info = tg_upload_to_channel(
            uri, "profile photo — " + (user.get("name") or ""),
            fname="profile_%s.%s" % (re.sub(r"[^a-z0-9]", "", (user.get("email") or "user"))[:20],
                                     "png" if ext == "png" else "jpg"))
        if not oku or not isinstance(info, dict) or not info.get("file_id"):
            return redirect("/profile?err=" + quote("Upload fail: " + str(info)[:60]))
        db().users.update_one({"id": user["id"]},
                              {"$set": {"photo": info.get("file_id", "")}})
        return redirect("/profile?ok=" + quote("Photo lag gayi!"))
    except Exception as e:
        print("profile_photo:", repr(e))
        return redirect("/profile?err=" + quote("Upload fail — dobara try karo"))


@app.get("/orders")
def r_orders():
    user = current_user()
    if not user:
        return chrome(LPROMPT, title="My Orders", user=None)
    try:
        seed_if_needed()
        d = db()
        ph = re.sub(r"\D", "", user.get("phone") or "")
        if ph:
            q = {"$or": [{"uid": user["id"]}, {"phone": ph}]}
        else:
            q = {"uid": user["id"]}
        rows = list(d.orders.find(q).sort("created_at", -1).limit(50))
        orders = []
        for o in rows:
            a = o.get("address") or {}
            created = o.get("created_at")
            try:
                date_s = fmt_ist(created, "%d %b %Y, %I:%M %p")
            except Exception:
                date_s = ""
            st = str(o.get("status") or "confirmed")
            if st == "placed":
                st = "confirmed"
            step_keys = [s[0] for s in ORDER_STEPS]
            cur_idx = step_keys.index(st) if st in step_keys else 0
            tl_map = {}
            for t in (o.get("timeline") or []):
                if isinstance(t, dict) and t.get("s"):
                    tl_map[t.get("s")] = t.get("t")
            if "confirmed" not in tl_map:
                tl_map["confirmed"] = created
            steps = []
            for i_s, (sk, sl) in enumerate(ORDER_STEPS):
                tt = tl_map.get(sk)
                try:
                    ts = fmt_ist(tt, "%d %b %Y") if tt else ""
                except Exception:
                    ts = ""
                steps.append({"key": sk, "label": sl, "done": i_s <= cur_idx, "date": ts})
            try:
                _eta = to_ist(created) + dt.timedelta(days=ETA_DAYS)
                eta_s = f"{_eta.day} {_eta.strftime('%B %Y')}"
            except Exception:
                eta_s = ""
            sub_v = o.get("subtotal")
            dl_v = o.get("delivery")
            plist = o.get("items") or o.get("prods") or []
            enriched = []
            for it in plist:
                it2 = dict(it)
                if not it2.get("img"):
                    try:
                        p0 = d.products.find_one({"name": it2.get("name", "")})
                        if p0:
                            im0 = norm(p0).get("imgs") or []
                            if im0:
                                it2["img"] = im0[0]
                    except Exception:
                        pass
                it2.setdefault("img", "")
                enriched.append(it2)
            orders.append({
                "oid": (str(o.get("oid12") or "") or str(o.get("id") or "")[:8]),
                "oid_full": str(o.get("id") or o.get("_id") or ""),
                "date": date_s,
                "prods": enriched,
                "subtotal": int(sub_v) if sub_v is not None else None,
                "delivery": int(dl_v) if dl_v is not None else None,
                "total": int(o.get("total") or 0),
                "payment": "COD" if o.get("payment") == "cod" else "WhatsApp",
                "status": st, "steps": steps, "eta": eta_s,
                "name": a.get("name") or o.get("name") or "",
                "flat": a.get("flat", ""), "area": a.get("area", ""), "post": a.get("post", ""),
                "pin": a.get("pin", ""), "district": a.get("district", ""),
                "state": a.get("state", "")})
        fq = request.args.get("ok") or ""
        fe = request.args.get("err") or ""
        return render_template_string(chrome(ORDERS, title="My Orders", user=user),
                                      orders=orders, flash_ok=fq, flash_err=fe)
    except Exception as e:
        print("orders:", repr(e))
        return render_template_string(chrome(ORDERS, title="My Orders", user=user),
                                      orders=[], flash_ok="", flash_err="")


@app.post("/me/address")
def r_me_address():
    uid = session.get("uid")
    if not uid:
        return {"ok": False, "err": "login nahi"}
    try:
        j = request.get_json(force=True, silent=True) or {}
        clean = {k: str(j.get(k, ""))[:200]
                 for k in ("name", "phone", "flat", "area", "pin", "post", "district", "state", "lat", "lng")}
        db().users.update_one({"id": uid}, {"$set": {"address": clean}})
        return {"ok": True}
    except Exception as e:
        print("me_address:", repr(e))
        return {"ok": False}


_tg_ref_cache = {}


def _tg_placeholder():
    body = (b"<svg xmlns='http://www.w3.org/2000/svg' width='600' height='400'>"
            b"<rect width='100%' height='100%' fill='#f0f0f0'/>"
            b"<text x='50%' y='50%' text-anchor='middle' fill='#aaa' "
            b"font-family='Arial' font-size='28'>Photo</text></svg>")
    resp = make_response(body)
    resp.headers["Content-Type"] = "image/svg+xml"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/tgimg/<path:ref>")
def r_tgimg(ref):
    if (not TG_TOKEN or ".." in ref or len(ref) > 120
            or not re.fullmatch(r"[A-Za-z0-9_./-]+", ref)):
        return _tg_placeholder(),404
    try:
        import requests as _rq
        path = _tg_ref_cache.get(ref)
        fid = None
        if not path:
            if "/" in ref:
                path = ref
            else:
                fid = ref
                try:
                    doc = db().products.find_one({"tg.file_id": ref}, {"tg": 1})
                    for t in ((doc or {}).get("tg") or []):
                        if t.get("file_id") == ref:
                            path = t.get("path")
                            break
                except Exception:
                    path = None
        if not path and fid:
            ok, j = _tg_req("getFile", data={"file_id": fid}, timeout=(4, 8))
            path = ((j.get("result") or {}).get("file_path")) if ok else None
        if not path:
            return _tg_placeholder(),200
        r = _rq.get("https://api.telegram.org/file/bot" + TG_TOKEN + "/" + path,
                    timeout=(3, 10))
        if r.status_code != 200 or not r.content:
            if fid:
                ok, j = _tg_req("getFile", data={"file_id": fid}, timeout=(4, 8))
                np = ((j.get("result") or {}).get("file_path")) if ok else None
                if np:
                    r = _rq.get("https://api.telegram.org/file/bot" + TG_TOKEN + "/" + np,
                                timeout=(3, 10))
                    path = np
                    if r.status_code == 200 and r.content:
                        _tg_ref_cache[ref] = np
            if r.status_code != 200 or not r.content:
                return _tg_placeholder(),200
        _tg_ref_cache[ref] = path
        ct = r.headers.get("Content-Type", "")
        if not ct.startswith("image/"):
            ct = "image/png" if path.endswith(".png") else "image/jpeg"
        resp = make_response(r.content)
        resp.headers["Content-Type"] = ct
        resp.headers["Cache-Control"] = "public, max-age=604800"
        return resp
    except Exception as e:
        print("tgimg:", repr(e))
        return _tg_placeholder(),502


def _fetch_json(url, ua, timeout=6):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


@app.get("/pincode/<pin>")
def r_pincode(pin):
    if not re.fullmatch(r"\d{6}", pin or ""):
        return {"ok": False, "err": "bad pin"}
    try:
        data = _fetch_json("https://api.postalpincode.in/pincode/" + pin, "HarshElectricStore/1.0")
        if isinstance(data, list) and data and data[0].get("Status") == "Success":
            offices = data[0].get("PostOffice") or []
            names = [o.get("Name") for o in offices if o.get("Name")]
            first = offices[0] if offices else {}
            return {"ok": True, "posts": names[:25],
                    "district": first.get("District") or "", "state": first.get("State") or ""}
        return {"ok": False, "err": "not found"}
    except Exception as e:
        return {"ok": False, "err": str(e)[:100]}


@app.get("/reverse")
def r_reverse():
    try:
        la = float(request.args.get("lat") or "")
        lo = float(request.args.get("lon") or "")
        if not (-90 <= la <= 90 and -180 <= lo <= 180):
            raise ValueError("range")
    except Exception:
        return {"ok": False, "err": "bad coords"}
    try:
        j = _fetch_json(
            "https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=%s&lon=%s&zoom=18&addressdetails=1" % (la, lo),
            "HarshElectricStore/1.0 (delivery address form)", timeout=7)
        a = j.get("address", {})
        parts = [a.get("house_number"), a.get("road"), a.get("neighbourhood"), a.get("quarter")]
        flat = " ".join(x for x in parts if x) or (j.get("display_name") or "")[:90]
        return {"ok": True, "flat": flat,
                "pin": a.get("postcode") or "",
                "post": a.get("village") or a.get("town") or a.get("city") or a.get("suburb") or "",
                "district": a.get("state_district") or a.get("district") or a.get("county") or a.get("city") or a.get("town") or "",
                "area": a.get("hamlet") or a.get("village") or a.get("town") or a.get("city") or a.get("suburb") or "",
                "state": a.get("state") or ""}
    except Exception as e:
        return {"ok": False, "err": str(e)[:100]}


@app.get("/health")
def r_health():
    try:
        seed_if_needed()
        db().command("ping")
        return {"ok": True, "db": True}
    except Exception as e:
        return {"ok": False, "db": False, "error": str(e)[:120]}


@app.get("/__title__")
def r_title():
    return {"title": "Home", "shop": SHOP}



# ============================================================ STORE PANEL (multi-vendor)
STORE_LOGIN = """
<div class="authwrap"><div class="authcard">
 <div class="ah"><div class="lg">&#127978; Store Panel</div><p>{{ shop_name }} — Dukan wale ke liye</p></div>
 {% if ok %}<div class="flash" style="margin-bottom:14px">&#9989; {{ ok }}</div>{% endif %}
 {% if err %}<div class="err">&#9888; {{ err }}</div>{% endif %}
 <form method="post" action="/store/login">
  <div class="field"><label>Store Email</label><input type="email" name="email" value="{{ v_email }}" required></div>
  <div class="field"><label>Password</label><input type="password" name="password" required></div>
  <button class="subm" type="submit">Store Login &#10000;</button>
 </form>
 <div class="sw"><a href="/">&#8592; Website par wapas</a> &nbsp;|&nbsp; Customer login <a href="/login">yahan</a></div>
</div></div>
"""

ASTORES = """
<div class="wrap" style="padding-top:20px;padding-bottom:60px">
 <div class="flash">{% if aok %}&#9989; {{ aok }} &nbsp;|&nbsp; {% endif %}{% if aerr %}<span style="color:#c62828">&#9888; {{ aerr }}</span> &nbsp;|&nbsp; {% endif %}<a href="/admin" style="color:#1565c0;font-weight:bold">&#8592; Dashboard</a> &nbsp; <a href="/" style="color:#1565c0">View Site</a></div>
 <h2 style="font-size:19px;margin:14px 0 4px">&#127978; Add Store — Naya Store Account</h2>
 <p style="color:#666;font-size:13.5px;margin-bottom:14px">Har dukan ke liye ek account banao. Banate hi <b>email + password</b> neeche list me dikh jayega — wahi dukan wale ko do, wo <b>/store/login</b> par login karke apne products khud add karega aur apne orders dekhega.</p>
 <div class="form">
  <form method="post" action="/admin/stores">
   <div class="grid2">
    <div class="f"><label>Dukan ka Name *</label><input type="text" name="name" placeholder="jaise: Sharma Milk Center" required></div>
    <div class="f"><label>Dukan ka Malik (Owner) Name *</label><input type="text" name="owner" placeholder="jaise: Ramesh Sharma" required></div>
    <div class="f"><label>Contact Number *</label><input type="tel" name="phone" placeholder="10-digit mobile number" required></div>
    <div class="f"><label>Email (login ke liye) *</label><input type="email" name="email" placeholder="store@email.com" required></div>
   </div>
   <div class="f" style="margin-top:10px"><label>Dukan ka Current Address *</label><textarea name="address" rows="2" placeholder="gali/mohalla, post, district, state — pin ke saath" required></textarea></div>
   <button class="btn2" type="submit">&#128193; Store Account Banao</button>
  </form>
 </div>

 <h2 style="font-size:19px;margin:24px 0 10px">&#128188; Stores ({{ stores|length }})</h2>
 {% for s in stores %}
 <div class="addrbox" style="border-left-color:#00838f;padding:14px 16px;margin-bottom:12px">
  <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:flex-start">
   <div style="min-width:250px">
    <b style="font-size:16px">&#127978; {{ s.name }}</b><br>
    &#128100; Malik: <b>{{ s.owner }}</b><br>
    &#128222; <b>{{ s.phone }}</b> &nbsp;|&nbsp; &#128231; {{ s.email }}<br>
    &#128205; {{ s.address }}<br>
    &#128196; Login: <a href="/store/login" style="color:#1565c0">/store/login</a>
   </div>
   <div style="flex:1;min-width:230px;background:#f7f7fb;border-radius:8px;padding:10px 12px;font-size:13.5px;line-height:1.8">
    &#128273; Password: <b style="font-size:16px;letter-spacing:1px">{{ s.password }}</b><br>
    &#128230; Products: <b>{{ s.np }}</b> &nbsp;|&nbsp; Orders: <b>{{ s.no }}</b><br>
    <span style="color:#888">Ye password dukan wale ko bhejo — wo isi se login karega.</span>
   </div>
  </div>
 </div>
 {% else %}
 <p style="color:#888">Abhi koi store nahi. Upar wale form se pehla store banao.</p>
 {% endfor %}
</div>
"""

STORE = """
<div class="wrap" style="padding-top:20px;padding-bottom:60px">
 <div class="flash">{% if sok %}&#9989; {{ sok }} &nbsp;|&nbsp; {% endif %}{% if serr %}<span style="color:#c62828">&#9888; {{ serr }}</span> &nbsp;|&nbsp; {% endif %}Logged in as <b>&#127978; {{ s.name }}</b> ({{ s.owner }}) &nbsp; <a href="/logout" style="color:#c62828;font-weight:bold">Logout</a> &nbsp; <a href="/" style="color:#1565c0">View Site</a></div>

 <div class="addrbox" style="border-left-color:#00838f;padding:12px 16px;margin-top:14px;font-size:13.5px;line-height:1.8">
  &#127978; <b>{{ s.name }}</b> &nbsp;|&nbsp; &#128100; {{ s.owner }} &nbsp;|&nbsp; &#128222; <b>{{ s.phone }}</b> &nbsp;|&nbsp; &#128231; {{ s.email }}<br>
  &#128205; {{ s.address }}<br>
  <span style="color:#888">Aapke products par buyers ko yahi info dikhegi (product page par box me).</span>
 </div>

 <div style="margin-top:12px">
  <a class="btn2" href="/store/orders" style="text-decoration:none;display:inline-block;margin-top:0;background:#ef6c00">&#128230; User Orders{% if n_orders %} ({{ n_orders }}){% endif %} — Kitne order aaye, status update karo &#8594;</a>
 </div>

 <div class="stats">
  <div class="sc"><div class="n">{{ prods|length }}</div><div class="l">MY PRODUCTS</div></div>
  <div class="sc ok"><div class="n">{{ n_orders }}</div><div class="l">USER ORDERS</div></div>
 </div>

 <h2 style="font-size:20px;margin:24px 0 14px">{% if p.id %}&#9998; Edit Product: {{ p.name }}{% else %}&#10133; Add New Product (apna bechne ke liye){% endif %}</h2>
 <div class="form">
 <form method="post" action="/store/add" id="pform">
  <input type="hidden" name="id" value="{{ p.id }}">
  <div class="grid2">
   <div class="f"><label>Product Name *</label><input type="text" name="name" id="pname" value="{{ p.name }}" placeholder="jaise: Amul Butter1kg" required></div>
   <div class="f"><label>Category *</label>
    <select name="category" required style="width:100%;padding:12px;border:1.5px solid #ddd;border-radius:9px;font-size:15px;background:#fff;font-family:inherit;color:#222">
      <option value="" disabled {{ 'selected' if not p.category else '' }}>&#8212; Category select karo &#8212;</option>
      {% for c in cats %}<option value="{{ c.name }}" {{ 'selected' if p.category == c.name else '' }}>{{ c.emoji }} {{ c.name }}</option>{% endfor %}
      {% if p.category and p.category not in (cats | map(attribute='name') | list) %}<option value="{{ p.category }}" selected>{{ p.category }}</option>{% endif %}
    </select>
   </div>
   <div class="f"><label>Selling Price (Rs) *</label><input type="number" name="price" id="pprice" value="{{ p.price or '' }}" min="1" required></div>
   <div class="f"><label>MRP (Rs) — optional</label><input type="number" name="mrp" value="{{ p.mrp or '' }}" min="0" placeholder="jaise999"></div>
   <div class="f"><label>Star Rating</label>
    <select name="rating">
     <option value="">— koi stars nahi —</option>
     {% for r in [5,4,3,2,1] %}<option value="{{ r }}" {{ 'selected' if p.rating==r }}>{{ '★'*r }}</option>{% endfor %}
    </select>
   </div>
   <div class="f"><label>Status *</label>
    <select name="status"><option value="available" {{ 'selected' if p.status=='available' }}>&#9989; Available</option><option value="oos" {{ 'selected' if p.status=='oos' }}>&#10060; Out of Stock</option></select>
   </div>
  </div>
  <div class="f" style="margin-top:10px"><label>Description</label><textarea name="desc" rows="2" placeholder="chhota sa detail">{{ p.desc }}</textarea></div>
  <div class="f"><label>&#128247; Product Photos — ek saath5 tak</label>
   <input type="file" id="pimgs" name="imgs" accept="image/*" multiple>
   <input type="hidden" name="images" id="images_json">
   <div id="prevs" class="prevs"></div>
  </div>
  <button class="btn2" type="submit">&#128193; {{ 'Update' if p.id else 'Publish' }} Product</button>
  {% if p.id %}<a class="btn2 ghost" href="/store">&#10005; Cancel Edit</a>{% endif %}
 </form>
 </div>

 <h2 style="font-size:20px;margin:28px 0 12px">My Products ({{ prods|length }})</h2>
 {% if prods %}
 <table class="ptable">
  <tr><th>Photo</th><th>Name</th><th>Category</th><th>Price</th><th>Status</th><th style="text-align:center">Actions</th></tr>
  {% for x in prods %}
  <tr>
   <td class="thumbc">{% if x.imgs %}<img src="{{ x.imgs[0] }}">{% else %}&#128722;{% endif %}</td>
   <td><b>{{ x.name }}</b></td>
   <td>{{ x.category }}</td>
   <td><b>&#8377;{{ x.price }}</b>{% if x.mrp and x.mrp>x.price %} <s style="color:#999">&#8377;{{ x.mrp }}</s>{% endif %}</td>
   <td><span class="st {{ 'av' if x.status=='available' else 'oos' }}">{{ '✅ Available' if x.status=='available' else '❌ Out of Stock' }}</span></td>
   <td class="acts2">
    <form method="post" action="/store/edit/{{ x.id }}"><button class="sm e" type="submit">&#9998; Edit</button></form>
    <form method="post" action="/store/del" onsubmit="return confirm('Ye product delete kar dein?')"><input type="hidden" name="id" value="{{ x.id }}"><button class="sm d" type="submit">&#128465; Delete</button></form>
   </td>
  </tr>
  {% endfor %}
 </table>
 {% else %}<p style="color:#888">Abhi aapne koi product add nahi kiya. Upar wale form se pehla product publish karo.</p>{% endif %}
</div>
"""

SORDERS = """
<div class="wrap" style="padding-top:20px;padding-bottom:60px">
 <div class="flash">{% if aok %}&#9989; {{ aok }} &nbsp;|&nbsp; {% endif %}{% if aerr %}<span style="color:#c62828">&#9888; {{ aerr }}</span> &nbsp;|&nbsp; {% endif %}<a href="/store" style="color:#1565c0;font-weight:bold">&#8592; Store Panel</a> &nbsp; <a href="/" style="color:#1565c0">View Site</a></div>
 <h2 style="font-size:19px;margin:14px 0 4px">&#128230; User Orders ({{ orders|length }})</h2>
 <p style="color:#666;font-size:13.5px;margin-bottom:14px">Sirf <b>aapke store</b> ke products ke orders yahan dikhte hain. Status update karo — user <b>My Orders</b> me live dekh payega (Flipkart jaisa).</p>
 {% for o in orders %}
 <div style="background:#fff;border-radius:12px;padding:14px 16px;margin-bottom:14px;box-shadow:0 2px 8px rgba(0,0,0,.08)">
  <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:center">
   <b>#{{ o.oid }} &middot; {{ o.date }}</b>
   <span class="ostep" style="background:{{ o.chip_bg }}">{{ o.status_label }}</span>
  </div>
  <div style="font-size:13.5px;color:#555;margin:6px 0">{{ o.uname }} &middot; {{ o.uemail }} &nbsp;&#128222; {{ o.phone }}</div>
  {% for it in o.prods %}<div style="font-size:14px;color:#444;padding:2px 0">&#128230; {{ it.qty }} &times; {{ it.name }} &#8212; &#8377;{{ it.price * it.qty }}</div>{% endfor %}
  <div style="font-size:14px;margin-top:6px">{% if o.subtotal is not none %}Items &#8377;{{ o.subtotal }} + Delivery &#8377;{{ o.delivery }} = {% endif %}<b>Total &#8377;{{ o.total }}</b> &nbsp;|&nbsp; {{ o.payment }}</div>
  <div style="font-size:12.5px;color:#888;border-top:1px dashed #eee;margin-top:8px;padding-top:8px">&#128205; {{ o.name }}, {{ o.flat }}{% if o.area %}, {{ o.area }}{% endif %}, {{ o.post }} &#8212; Pin {{ o.pin }}, {{ o.district }}, {{ o.state }}</div>
  <div style="font-size:12.5px;color:#888;margin-top:4px">Timeline: {{ o.tl }}</div>
  <form method="post" action="/store/orderstatus" style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;align-items:center">
   <input type="hidden" name="id" value="{{ o.rid }}">
   <select name="status" style="padding:8px 10px;border-radius:8px;border:1.5px solid #ddd;font-family:inherit;font-size:14px">
    <option value="confirmed" {{ 'selected' if o.status=='confirmed' else '' }}>&#9989; Order Confirmed</option>
    <option value="shipped" {{ 'selected' if o.status=='shipped' else '' }}>&#128666; Shipped</option>
    <option value="out" {{ 'selected' if o.status=='out' else '' }}>&#128665; Out For Delivery</option>
    <option value="delivered" {{ 'selected' if o.status=='delivered' else '' }}>&#128230; Delivered</option>
    <option value="cancelled" {{ 'selected' if o.status=='cancelled' else '' }}>&#10060; Cancelled</option>
   </select>
   <button type="submit" style="background:#1565c0;color:#fff;padding:9px 16px;border:0;border-radius:8px;font-weight:bold;cursor:pointer;font-family:inherit">Status Update &#10003;</button>
  </form>
 </div>
 {% else %}
 <p style="color:#888">Abhi aapke store ke products ka koi order nahi aaya.</p>
 {% endfor %}
</div>
"""


def _gen_store_pw():
    return secrets.token_urlsafe(9).replace("-", "").replace("_", "")[:10]


@app.route("/store/login", methods=["GET", "POST"])
def r_store_login():
    if request.method == "GET":
        if current_store():
            return redirect("/store")
        return chrome(render_template_string(
            STORE_LOGIN, err="", ok=(request.args.get("ok") or ""),
            v_email="", shop_name=SHOP), title="Store Login")
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    s = db().stores.find_one({"email": email}) if email else None
    if s and str(s.get("password") or "") == password:
        session["store"] = s["_id"]
        return redirect("/store")
    return chrome(render_template_string(
        STORE_LOGIN, err="Galat email ya password!", ok="", v_email=email,
        shop_name=SHOP), title="Store Login")


@app.get("/store")
def r_store_home():
    s = current_store()
    if not s:
        return redirect("/store/login")
    try:
        seed_if_needed()
        d = db()
        ps = [norm(p) for p in d.products.find({"store_id": s["_id"]}).sort("created_at", -1)]
        n_orders = d.orders.count_documents({"stores": s["_id"]})
        cats = get_cats()
        blank = {"id": "", "name": "", "price": "", "mrp": "", "category": "",
                 "rating": 0, "status": "available", "desc": "", "imgs": []}
        html = render_template_string(
            ADMIN_CSS + STORE, s=s, p=blank, prods=ps, cats=cats, n_orders=n_orders,
            sok=(request.args.get("ok") or ""), serr=(request.args.get("err") or ""))
        return chrome(html, title="Store Panel", user=current_user())
    except Exception as e:
        print("store_home:", repr(e))
        return chrome("<div class='wrap' style='padding:40px0'><h2>Store panel load nahi hua — refresh karo</h2></div>",
                      title="Store Panel")


@app.post("/store/add")
def r_store_add():
    s = current_store()
    if not s:
        return redirect("/store/login")
    f = request.form
    name = (f.get("name") or "").strip()
    if not name:
        return redirect("/store?err=" + re.sub(r"\s+", "+", "Name zaroori hai"))
    try:
        price = int(float(f.get("price") or 0))
        mrp = int(float(f.get("mrp") or 0) or 0)
    except ValueError:
        return redirect("/store?err=" + re.sub(r"\s+", "+", "Price number me daalo"))
    if price <= 0:
        return redirect("/store?err=" + re.sub(r"\s+", "+", "Selling price zaroori hai"))
    status = f.get("status") if f.get("status") in ("available", "oos") else "available"
    desc = (f.get("desc") or "").strip()
    category = (f.get("category") or "").strip() or "General"
    try:
        rating = int(f.get("rating") or 0)
    except ValueError:
        rating = 0
    if rating < 0 or rating > 5:
        rating = 0
    raw = f.get("images") or "[]"
    try:
        imgs = [u for u in json.loads(raw) if isinstance(u, str) and u.startswith("data:image/")][:5]
    except Exception:
        imgs = []
    pid = (f.get("id") or "").strip()
    if pid:
        upd = {"name": name, "price": price, "mrp": mrp,
               "category": category, "rating": rating, "status": status, "desc": desc}
        unset = {}
        if imgs:
            tg_files, tg_warn = tg_store_and_notify(name, price, mrp, category, status, imgs, "update")
            if tg_files:
                upd["tg"] = tg_files
                unset = {"images": "", "image": ""}
            else:
                upd["images"] = imgs
                upd["image"] = imgs[0]
        try:
            q = {"$and": [_pid_q(pid), {"store_id": s["_id"]}]}
            if unset:
                res = db().products.update_one(q, {"$set": upd, "$unset": unset})
            else:
                res = db().products.update_one(q, {"$set": upd})
            if not res.matched_count:
                return redirect("/store?err=" + re.sub(r"\s+", "+", "Product nahi mila"))
            return redirect("/store?ok=" + re.sub(r"\s+", "+", f"{name} update ho gaya"))
        except Exception:
            return redirect("/store?err=" + re.sub(r"\s+", "+", "Update fail — try again"))
    tg_files, tg_warn = tg_store_and_notify(name, price, mrp, category, status, imgs, "add")
    doc = {"id": uuid.uuid4().hex, "name": name, "price": price, "mrp": mrp,
           "category": category, "rating": rating, "status": status, "desc": desc,
           "store_id": s["_id"], "created_at": dt.datetime.utcnow()}
    if tg_files:
        doc["tg"] = tg_files
    elif imgs:
        doc["images"] = imgs
        doc["image"] = imgs[0]
    db().products.insert_one(doc)
    return redirect("/store?ok=" + re.sub(r"\s+", "+", f"{name} publish ho gaya — {status}"))


@app.post("/store/del")
def r_store_del():
    s = current_store()
    if not s:
        return redirect("/store/login")
    pid = (request.form.get("id") or "").strip()
    try:
        db().products.delete_one({"$and": [_pid_q(pid), {"store_id": s["_id"]}]})
        return redirect("/store?ok=" + re.sub(r"\s+", "+", "Product delete ho gaya"))
    except Exception:
        return redirect("/store?err=" + re.sub(r"\s+", "+", "Delete fail — try again"))


@app.post("/store/edit/<pid>")
def r_store_edit(pid):
    s = current_store()
    if not s:
        return redirect("/store/login")
    try:
        p = db().products.find_one({"$and": [_pid_q(pid), {"store_id": s["_id"]}]})
        if not p:
            return redirect("/store?err=" + re.sub(r"\s+", "+", "Product nahi mila"))
        np = norm(p)
        ps = [norm(x) for x in db().products.find({"store_id": s["_id"]}).sort("created_at", -1)]
        n_orders = db().orders.count_documents({"stores": s["_id"]})
        cats = get_cats()
        html = render_template_string(
            ADMIN_CSS + STORE, s=s, p=np, prods=ps, cats=cats, n_orders=n_orders,
            sok="", serr="")
        return chrome(html, title="Store Panel", user=current_user())
    except Exception as e:
        print("store_edit:", repr(e))
        return redirect("/store?err=" + re.sub(r"\s+", "+", "Edit load nahi hua"))


@app.get("/store/orders")
def r_store_orders():
    s = current_store()
    if not s:
        return redirect("/store/login")
    try:
        seed_if_needed()
        d = db()
        own_pids = {str(p.get("id") or "") for p in d.products.find({"store_id": s["_id"]}, {"id": 1})}
        rows = list(d.orders.find({"stores": s["_id"]}).sort("created_at", -1).limit(200))
        labels = {"confirmed": "&#9989; Order Confirmed", "shipped": "&#128666; Shipped",
                  "out": "&#128665; Out For Delivery", "delivered": "&#128230; Delivered", "cancelled": "&#10060; Cancelled"}
        orders = []
        for o in rows:
            st = str(o.get("status") or "confirmed")
            if st == "placed":
                st = "confirmed"
            tl = [t.get("s", "") for t in (o.get("timeline") or []) if isinstance(t, dict)]
            tl_s = " &#8594; ".join(tl) if tl else "confirmed"
            created = o.get("created_at")
            try:
                date_s = fmt_ist(created, "%d %b %Y, %I:%M %p")
            except Exception:
                date_s = "—"
            a = o.get("address") or {}
            items = o.get("items") or []
            stores = [str(x) for x in (o.get("stores") or [])]
            if len(stores) > 1:
                items = [it for it in items if str(it.get("pid") or "") in own_pids]
            orders.append({
                "rid": str(o.get("id") or o.get("_id")),
                "oid": (str(o.get("oid12") or "") or str(o.get("id") or "")[:8]),
                "date": date_s,
                "uname": o.get("uname") or "—",
                "uemail": o.get("uemail") or "—",
                "phone": o.get("phone") or a.get("phone") or "—",
                "prods": items,
                "subtotal": o.get("subtotal"), "delivery": o.get("delivery"),
                "total": int(o.get("total") or 0),
                "payment": "&#128176; Cash on Delivery" if o.get("payment") == "cod" else "&#128172; WhatsApp",
                "name": a.get("name") or o.get("name") or "",
                "flat": a.get("flat", ""), "area": a.get("area", ""), "post": a.get("post", ""),
                "pin": a.get("pin", ""), "district": a.get("district", ""),
                "state": a.get("state", ""),
                "status": st, "status_label": labels.get(st, st),
                "chip_bg": "#fdecea" if st == "cancelled" else ("#e8f5e9" if st in ("confirmed", "delivered") else "#e3f2fd"),
                "tl": tl_s})
        html = render_template_string(
            chrome(ADMIN_CSS + SORDERS, title="Store Orders", user=current_user()),
            orders=orders,
            aok=(request.args.get("ok") or ""),
            aerr=(request.args.get("err") or ""))
        return html
    except Exception as e:
        print("store_orders:", repr(e))
        return redirect("/store?err=" + re.sub(r"\s+", "+", "Orders load nahi hue"))


@app.post("/store/orderstatus")
def r_store_orderstatus():
    s = current_store()
    if not s:
        return redirect("/store/login")
    oid = (request.form.get("id") or "").strip()
    st = request.form.get("status") or ""
    if st not in ("confirmed", "shipped", "out", "delivered", "cancelled"):
        return redirect("/store/orders?err=" + re.sub(r"\s+", "+", "Status galat hai"))
    try:
        d = db()
        q = {"$or": [{"id": oid}, {"_id": oid}]}
        o = d.orders.find_one(q)
        if not o or s["_id"] not in [str(x) for x in (o.get("stores") or [])]:
            return redirect("/store/orders?err=" + re.sub(r"\s+", "+", "Ye order aapke store ka nahi hai"))
        upd = {"status": st}
        cur = str(o.get("status") or "confirmed")
        if st != cur:
            tl = [t for t in (o.get("timeline") or []) if isinstance(t, dict)]
            if not any(t.get("s") == st for t in tl):
                tl.append({"s": st, "t": dt.datetime.utcnow()})
            upd["timeline"] = tl
        d.orders.update_one(q, {"$set": upd})
        return redirect("/store/orders?ok=" + re.sub(r"\s+", "+", f"Status update ho gaya: {st}"))
    except Exception as e:
        print("store_orderstatus:", repr(e))
        return redirect("/store/orders?err=" + re.sub(r"\s+", "+", "Update fail — try again"))


@app.route("/admin/stores", methods=["GET", "POST"])
def r_admin_stores():
    if not admin_logged():
        return redirect("/admin")
    if request.method == "POST":
        f = request.form
        name = (f.get("name") or "").strip()
        owner = (f.get("owner") or "").strip()
        phone = re.sub(r"\D", "", f.get("phone") or "")[:12]
        email = (f.get("email") or "").strip().lower()
        address = (f.get("address") or "").strip()
        if not (name and owner and address and "@" in email):
            return redirect("/admin/stores?err=" + re.sub(r"\s+", "+", "Saari field bharo (name, malik, phone, email, address)"))
        if len(phone) < 10:
            return redirect("/admin/stores?err=" + re.sub(r"\s+", "+", "Phone me10-digit number daalo"))
        d = db()
        if d.stores.find_one({"email": email}):
            return redirect("/admin/stores?err=" + re.sub(r"\s+", "+", "Ye email pehle se store me hai"))
        sid = uuid.uuid4().hex
        d.stores.insert_one({"_id": sid, "name": name, "owner": owner, "phone": phone,
                             "email": email, "address": address,
                             "password": _gen_store_pw(), "created_at": dt.datetime.utcnow()})
        return redirect("/admin/stores?ok=" + re.sub(r"\s", "+", f"Store ban gaya: {name} — password list me niche hai"))
    try:
        seed_if_needed()
        d = db()
        stores = []
        for s in d.stores.find().sort("created_at", -1):
            stores.append({
                "_id": s["_id"], "name": s.get("name", ""), "owner": s.get("owner", ""),
                "phone": s.get("phone", ""), "email": s.get("email", ""),
                "address": s.get("address", ""), "password": s.get("password", ""),
                "np": d.products.count_documents({"store_id": s["_id"]}),
                "no": d.orders.count_documents({"stores": s["_id"]})})
        html = render_template_string(
            chrome(ADMIN_CSS + ASTORES, title="Stores", user=current_user()),
            stores=stores,
            aok=(request.args.get("ok") or ""),
            aerr=(request.args.get("err") or ""))
        return html
    except Exception as e:
        print("admin_stores:", repr(e))
        return redirect("/admin?err=" + re.sub(r"\s+", "+", "Stores load nahi hue"))



# ============================================================ ORDER TRACKING (admin)
ATRACK = """
<div class="wrap" style="padding-top:20px;padding-bottom:60px">
 <div class="flash">{% if aok %}&#9989; {{ aok }} &nbsp;|&nbsp; {% endif %}{% if err %}<span style="color:#c62828">&#9888; {{ err }}</span> &nbsp;|&nbsp; {% endif %}<a href="/admin" style="color:#1565c0;font-weight:bold">&#8592; Dashboard</a> &nbsp; <a href="/admin/orders" style="color:#1565c0">All Orders</a> &nbsp; <a href="/" style="color:#1565c0">View Site</a></div>

 <h2 style="font-size:19px;margin:14px 0 4px">&#128269; Order Tracking</h2>
 <p style="color:#666;font-size:13.5px;margin-bottom:14px">Customer ko jo <b>12-digit Order ID</b> mili hai (order confirm waqt + order detail page par), wo yahan daalo — <b>pura order data</b> mil jayega: kisne order kiya, kya-kya manga, kitne ka, <b>kaun sa seller/store</b>, address, status sab kuch. (Purane orders me order ki ID wahan se copy karo jo pehle dikhti thi.)</p>

 <div class="form" style="max-width:560px">
  <form method="get" action="/admin/track" style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">
   <div class="f" style="flex:1;min-width:220px">
    <label>Order ID (12-digit)</label>
    <input type="text" name="q" value="{{ q }}" placeholder="jaise: 482917365024" inputmode="numeric" autocomplete="off" style="letter-spacing:2px;font-size:18px">
   </div>
   <button class="btn2" type="submit" style="margin-top:0">&#128269; Track Karo</button>
  </form>
 </div>

 {% if v %}
 <div style="background:#fff;border-radius:14px;padding:18px;margin-top:20px;box-shadow:0 2px 10px rgba(0,0,0,.08)">
  <div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center;border-bottom:1px solid #eee;padding-bottom:12px">
   <div>
    <div style="font-size:12px;color:#888">ORDER ID</div>
    <div style="font-size:26px;font-weight:bold;letter-spacing:2px">{{ v.oid }}</div>
   </div>
   <span class="ostep" style="background:{{ v.chip_bg }};padding:7px 14px;border-radius:14px;font-weight:bold">{{ v.status_label }}</span>
  </div>
  <div style="display:flex;gap:26px;flex-wrap:wrap;margin-top:12px;font-size:14px;color:#444">
   <div>&#128197; Placed: <b>{{ v.date }}</b></div>
   <div>&#128176; Payment: <b>{{ v.payment }}</b></div>
   <div>&#128230; Timeline: <b>{{ v.tl }}</b></div>
  </div>

  <div style="margin-top:14px;background:#f7f7fb;border-radius:10px;padding:12px 14px;font-size:14px;line-height:1.8">
   <b style="font-size:15px">&#128100; KISNE ORDER KIYA</b><br>
   {{ v.uname }} &nbsp;&#128222; <b>{{ v.phone }}</b> &nbsp;|&nbsp; &#128231; {{ v.uemail }}<br>
   &#128205; {{ v.addr }}
  </div>

  <div style="margin-top:14px">
   <b style="font-size:15px">&#128722; ITEMS + SELLER ({{ v.its|length }})</b>
   {% for it in v.its %}
   <div style="display:flex;gap:12px;align-items:flex-start;border:1px solid #eee;border-radius:10px;padding:10px 12px;margin-top:10px">
    {% if it.img %}<img src="{{ it.img }}" style="width:56px;height:56px;object-fit:cover;border-radius:8px;flex:none" alt="">
    {% else %}<div style="width:56px;height:56px;display:flex;align-items:center;justify-content:center;font-size:24px;flex:none">&#128722;</div>{% endif %}
    <div style="flex:1;min-width:0">
     <b>{{ it.name }}</b> &nbsp;&#8377;{{ it.price }} &times; {{ it.qty }} = <b>&#8377;{{ it.price * it.qty }}</b>
     <div style="margin-top:6px;background:#fff8e1;border:1.5px solid #ffb300;border-radius:8px;padding:8px 10px;font-size:13px;line-height:1.7">
      &#127978; Seller: <b>{{ it.seller.n }}</b>{% if it.seller.o %} &nbsp;({{ it.seller.o }}){% endif %}<br>
      &#128222; <a href="tel:{{ it.seller.p }}" style="color:#1565c0;font-weight:bold">{{ it.seller.p or "—" }}</a><br>
      &#128205; {{ it.seller.a }}
     </div>
    </div>
   </div>
   {% endfor %}
  </div>

  <div style="margin-top:14px;background:#eef4ff;border-radius:10px;padding:12px 14px;font-size:14.5px">
   Items &#8377;{{ v.subtotal }} + Delivery &#8377;{{ v.delivery }} = <b style="font-size:17px">TOTAL &#8377;{{ v.total }}</b>
  </div>

  <form method="post" action="/admin/orderstatus" style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap;align-items:center">
   <input type="hidden" name="id" value="{{ v.rid }}">
   <select name="status" style="padding:9px 11px;border-radius:8px;border:1.5px solid #ddd;font-family:inherit;font-size:14px">
    <option value="confirmed" {{ 'selected' if v.status=='confirmed' else '' }}>&#9989; Order Confirmed</option>
    <option value="shipped" {{ 'selected' if v.status=='shipped' else '' }}>&#128666; Shipped</option>
    <option value="out" {{ 'selected' if v.status=='out' else '' }}>&#128665; Out For Delivery</option>
    <option value="delivered" {{ 'selected' if v.status=='delivered' else '' }}>&#128230; Delivered</option>
    <option value="cancelled" {{ 'selected' if v.status=='cancelled' else '' }}>&#10060; Cancelled</option>
   </select>
   <button type="submit" style="background:#1565c0;color:#fff;padding:10px 18px;border:0;border-radius:8px;font-weight:bold;cursor:pointer;font-family:inherit">Status Update &#10003;</button>
  </form>
 </div>
 {% endif %}
</div>
"""


@app.get("/admin/track")
def r_admin_track():
    if not admin_logged():
        return redirect("/admin")
    qraw = (request.args.get("q") or "").strip()
    order = None
    err = ""
    if qraw:
        try:
            d = db()
            digits = re.sub(r"\D", "", qraw)
            if len(digits) == 12:
                order = d.orders.find_one({"oid12": digits})
            if not order:
                key = re.sub(r"[^0-9a-fA-F]", "", qraw).lower()
                if len(key) >= 6:
                    order = d.orders.find_one({"id": {"$regex": "^" + re.escape(key)}})
            if not order:
                err = "'" + qraw[:20] + "' se koi order nahi mili — 12-digit Order ID daalo"
        except Exception as e:
            print("track:", repr(e))
            err = "Search fail — thodi der baad try karo"
    v = None
    if order:
        try:
            d = db()
            st = str(order.get("status") or "confirmed")
            if st == "placed":
                st = "confirmed"
            labels = {"confirmed": "&#9989; Order Confirmed", "shipped": "&#128666; Shipped",
                      "out": "&#128665; Out For Delivery", "delivered": "&#128230; Delivered", "cancelled": "&#10060; Cancelled"}
            tl = [t.get("s", "") for t in (order.get("timeline") or []) if isinstance(t, dict)]
            tl_s = " &#8594; ".join(tl) if tl else "confirmed"
            created = order.get("created_at")
            try:
                date_s = fmt_ist(created, "%d %b %Y, %I:%M %p")
            except Exception:
                date_s = "—"
            a = order.get("address") or {}
            addr_s = ", ".join(str(x) for x in
                               (a.get("name"), a.get("phone"), a.get("flat"), a.get("area"), a.get("post"),
                                a.get("pin"), a.get("district"), a.get("state")) if x)
            # items + seller (snapshot first, warna live join, warna main shop)
            pids = [str(it.get("pid") or "") for it in (order.get("items") or []) if it.get("pid")]
            pmap = {}
            if pids:
                for pr in d.products.find({"id": {"$in": pids}}):
                    pmap[str(pr.get("id") or "")] = pr
            sids = {str(pr.get("store_id") or "") for pr in pmap.values() if pr.get("store_id")}
            smap = {}
            if sids:
                smap = {x["_id"]: x for x in d.stores.find({"_id": {"$in": list(sids)}})}
            items = []
            for it in (order.get("items") or []):
                sel = it.get("seller")
                if not isinstance(sel, dict) or not sel.get("n"):
                    pr = pmap.get(str(it.get("pid") or ""))
                    sd = smap.get(str((pr or {}).get("store_id") or ""))
                    if sd:
                        sel = {"n": sd.get("name", ""), "p": sd.get("phone", ""),
                               "a": sd.get("address", ""), "o": sd.get("owner", "")}
                    else:
                        sel = {"n": SHOP, "p": WA_PRETTY, "a": ADDR, "o": ""}
                img = str(it.get("img") or "")
                items.append({"name": it.get("name", ""), "price": int(it.get("price") or 0),
                              "qty": int(it.get("qty") or 1),
                              "img": img if img.startswith(("data:image/", "http")) else "",
                              "seller": sel})
            v = {"oid": str(order.get("oid12") or order.get("id") or "")[:12],
                 "rid": str(order.get("id") or order.get("_id")),
                 "date": date_s, "status": st, "status_label": labels.get(st, st),
                 "chip_bg": "#fdecea" if st == "cancelled" else ("#e8f5e9" if st in ("confirmed", "delivered") else "#e3f2fd"),
                 "tl": tl_s, "uname": order.get("uname") or "—",
                 "uemail": order.get("uemail") or "—",
                 "phone": order.get("phone") or a.get("phone") or "—",
                 "addr": addr_s, "its": items,
                 "subtotal": order.get("subtotal"), "delivery": order.get("delivery"),
                 "total": int(order.get("total") or 0),
                 "payment": "&#128176; Cash on Delivery" if str(order.get("payment") or "cod").lower() == "cod" else str(order.get("payment") or "—")}
        except Exception as e:
            print("track_view:", repr(e))
            err = "Order data load nahi hua — try again"
            v = None
    html = render_template_string(
        chrome(ADMIN_CSS + ATRACK, title="Order Tracking", user=current_user()),
        q=qraw, v=v, err=err, aok=(request.args.get("ok") or ""))
    return html



# ============================================================ CHECKOUT PAGES (alag web page)
CHECKOUT = """
<div class="wrap" style="max-width:640px;margin:0 auto;padding-top:18px;padding-bottom:60px">
 <div class="sechead"><h2>&#128722; Order Review &amp; Payment</h2></div>

 <div id="coItems" style="margin-top:6px"><div style="color:#888;padding:10px">Loading…</div></div>

 <div style="background:#fff;border-radius:12px;padding:14px 16px;box-shadow:0 2px 8px rgba(0,0,0,.08);margin-top:6px;font-size:15px">
  <div style="display:flex;justify-content:space-between;padding:5px 0;color:#444"><span>Items total</span><b id="coSub">&#8377;0</b></div>
  <div style="display:flex;justify-content:space-between;padding:5px 0;color:#444"><span>Delivery Charge</span><b>&#8377;40</b></div>
  <div style="border-top:1px dashed #ddd;margin-top:6px;padding-top:10px;display:flex;justify-content:space-between;font-size:17px"><b>Total Payable</b><b id="coTot">&#8377;0</b></div>
 </div>

 <div style="background:linear-gradient(135deg,#0d47a1,#1976d2);border:none;border-radius:14px;padding:15px 17px;margin-top:12px;font-size:15.5px;color:#fff;box-shadow:0 4px14px rgba(13,71,161,.28);letter-spacing:.2px">&#128230; Delivery by <b id="coEta" style="font-size:17px;letter-spacing:.5px">—</b></div>

 <!-- =====3 LINE ADDRESS BUTTON ===== -->
 <button type="button" id="addrBtn3" onclick="openAddr(null)"
  style="display:block;width:100%;text-align:left;border:2px solid #90caf9;background:#e3f2fd;border-radius:12px;padding:13px 15px;margin-top:14px;cursor:pointer;font-family:inherit">
  <span style="display:flex;justify-content:space-between;align-items:center;font-weight:bold;font-size:14.5px;color:#0d47a1">
    <span>&#128205; Delivery Address</span><span>&#9998; Change / Add</span>
  </span>
  <span id="addrL2" style="display:block;font-size:14.5px;color:#222;margin-top:7px;font-weight:600">…</span>
  <span id="addrL3" style="display:block;font-size:13px;color:#555;margin-top:4px">…</span>
 </button>
 <div id="coAddrNote" style="display:none;font-size:13px;color:#c62828;margin-top:6px;font-weight:600">&#9888; Order ke liye address zaroori hai — upar wale button se add ya update karo.</div>

 <h3 style="font-size:17px;margin:20px 0 10px">Payment Option choose karo</h3>
 <div style="border:1.5px solid #e0e0e0;border-radius:12px;padding:14px;display:flex;gap:12px;align-items:center;opacity:.75;background:#fafafa">
  <span style="font-size:18px">&#128179;</span>
  <div style="flex:1"><b style="font-size:15px">Online Payment (UPI / Card)</b><div style="font-size:13px;color:#888">Jald aa raha hai — abhi unavailable</div></div>
  <input type="radio" disabled>
 </div>
 <div style="border:2px solid #2e7d32;border-radius:12px;padding:14px;display:flex;gap:12px;align-items:center;margin-top:10px;background:#e8f5e9">
  <span style="font-size:18px">&#128176;</span>
  <div style="flex:1"><b style="font-size:15px">Cash on Delivery</b><div style="font-size:13px;color:#555">Email OTP verify karke order confirm hoga</div></div>
  <input type="radio" checked>
 </div>

 <button id="coPlace" type="button" style="display:block;width:100%;margin-top:16px;background:linear-gradient(90deg,#6a1b9a,#c2185b);color:#fff;border:none;padding:16px;border-radius:10px;font-size:16.5px;font-weight:bold;cursor:pointer;font-family:inherit">&#128274; Place Order — Email OTP Verify</button>
 <p style="font-size:13px;color:#777;margin-top:10px;text-align:center">Order par aapke <b>account email</b> par OTP jayega — wahi daal kar confirm karna hoga.</p>
</div>
"""

CHECKOTP = """
<div class="wrap" id="otpPage" style="max-width:520px;margin:0 auto;padding-top:26px;padding-bottom:60px">
 <div style="background:#fff;border-radius:14px;padding:22px 20px;box-shadow:0 2px 12px rgba(0,0,0,.1)">
  <h2 style="font-size:20px;margin:0 0 6px">&#9993; Email OTP Verify</h2>
  <p style="font-size:14.5px;color:#555;margin:6px 0 14px">Order confirm karne ka OTP bheja gaya hai:<br><b id="coOtpEmail" style="color:#222">…</b></p>
  <div id="coDemo" style="display:none;background:#fff3cd;color:#8a6d00;border:1px solid #ffe08a;border-radius:8px;padding:10px 12px;font-size:14px;margin-bottom:12px"></div>
  <input id="coOtpIn" type="text" inputmode="numeric" maxlength="6" placeholder="6-digit OTP"
    style="width:100%;padding:15px;border:2px solid #ddd;border-radius:10px;font-size:22px;letter-spacing:8px;text-align:center;font-family:inherit;outline:none">
  <div id="coOtpErr" style="display:none;background:#fdecea;color:#c62828;border-radius:8px;padding:10px 12px;font-size:14px;margin-top:10px"></div>
  <button id="coVerify" type="button" style="display:block;width:100%;margin-top:14px;background:linear-gradient(90deg,#6a1b9a,#c2185b);color:#fff;border:none;padding:15px;border-radius:10px;font-size:16px;font-weight:bold;cursor:pointer;font-family:inherit">&#9989; Verify &amp; Order Confirm</button>
  <button id="coResend" type="button" style="display:block;width:100%;margin-top:10px;background:#fff;color:#2563eb;border:1.5px solid #2563eb;padding:12px;border-radius:10px;font-size:14.5px;font-weight:bold;cursor:pointer;font-family:inherit">OTP Dobara Bhejo</button>
  <div style="text-align:center;margin-top:14px"><a href="/checkout" style="color:#1565c0;font-weight:bold;text-decoration:none">&#8592; Order Review par wapas</a></div>
  <p style="font-size:12.5px;color:#999;margin-top:14px;text-align:center">OTP5 minute ke liye valid hai.</p>
 </div>
</div>
"""

CHECKJS = r"""
/* ================= /checkout page ================= */
(function(){
  var root = document.getElementById('coItems');
  if(!root) return;
  var items = [], fromCart = false;
  try{
    var b = sessionStorage.getItem('harsh_buy');
    if(b){ items = [JSON.parse(b)]; sessionStorage.removeItem('harsh_buy'); }
    else { items = readCart().map(function(it){ return {id: it.id||'', name: it.name, price: it.price, qty: it.qty, img: it.img||''}; }); fromCart = true; }
  }catch(e){}
  if(!items.length){
    root.innerHTML = '<div style="background:#fdecea;color:#c62828;border-radius:10px;padding:14px;font-weight:bold">Cart khaali hai — pehle kuch add karo. <a href="/" style="color:#1565c0">Shopping karo &#8594;</a></div>';
    var pb0 = document.getElementById('coPlace'); if(pb0) pb0.style.display = 'none';
    return;
  }
  window._coItems = items; window._coFromCart = fromCart;
  var sub = items.reduce(function(s,it){ return s + it.price*it.qty; }, 0);
  root.innerHTML = items.map(function(it,i){
    return '<div style="display:flex;gap:10px;align-items:center;background:#f7f7fb;border-radius:10px;padding:10px 12px;margin-bottom:8px">'+
      (it.img ? '<img src="'+esc(it.img)+'" alt="" style="width:48px;height:48px;border-radius:8px;object-fit:cover;flex:none">' :
                '<div style="width:48px;height:48px;display:flex;align-items:center;justify-content:center;font-size:22px;flex:none">&#128722;</div>')+
      '<div style="flex:1;min-width:0"><b>'+(i+1)+'. '+esc(it.name)+'</b>'+
      '<div style="font-size:13px;color:#666;margin-top:2px">&#8377;'+it.price+' &times; '+it.qty+' = <b>&#8377;'+(it.price*it.qty)+'</b></div></div></div>';
  }).join('');
  var el;
  el = document.getElementById('coSub'); if(el) el.textContent = '\u20b9'+sub;
  el = document.getElementById('coTot'); if(el) el.textContent = '\u20b9'+(sub+40);
  el = document.getElementById('coEta'); if(el) el.textContent = new Date(Date.now()+5*86400000).toLocaleDateString('en-GB', {day:'numeric', month:'long', year:'numeric', timeZone:'Asia/Kolkata'});
  window._paintAddr = function(){
    var a = readAddr() || {};
    var l2 = document.getElementById('addrL2'), l3 = document.getElementById('addrL3');
    if(!l2) return;
    if(a.name){
      l2.textContent = a.name + ' \u00b7 ' + (a.phone || '');
      l3.textContent = (a.flat||'') + (a.area ? ', '+a.area : '') + (a.post ? ', '+a.post : '') + ' \u2014 Pin '+(a.pin||'')+', '+(a.district||'')+(a.state ? ', '+a.state : '');
      var note = document.getElementById('coAddrNote'); if(note) note.style.display = 'none';
    } else {
      l2.textContent = 'Abhi koi address nahi hai';
      l3.textContent = 'Address add karo \u2014 ye button dabao';
      var note2 = document.getElementById('coAddrNote'); if(note2) note2.style.display = 'block';
    }
  };
  window._paintAddr();
  if(!(readAddr()||{}).name){ setTimeout(function(){ try{ openAddr(null); }catch(e){} }, 400); }
  var pb = document.getElementById('coPlace');
  if(pb) pb.addEventListener('click', function(){
    var a = readAddr() || {};
    if(!a.name || !a.flat || !a.area || !a.pin){ try{ openAddr(null); }catch(e){} return; }
    if(String(a.phone||'').replace(/\D/g,'').length !== 10){ try{ openAddr(null); }catch(e){} return; }
    pb.disabled = true; pb.style.opacity = 0.7;
    fetch('/otp/new', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({items: window._coItems, address: a})})
    .then(function(r){ return r.json(); })
    .then(function(j){
      pb.disabled = false; pb.style.opacity = 1;
      if(!j.ok){ alert(j.err || 'OTP nahi bhej paya — dobara try karo'); return; }
      try{
        sessionStorage.setItem('harsh_otp_id', j.otp_id || '');
        sessionStorage.setItem('harsh_otp_email', j.email || '');
        sessionStorage.setItem('harsh_otp_from', window._coFromCart ? 'cart' : 'buy');
        sessionStorage.setItem('harsh_otp_payload', JSON.stringify({items: window._coItems, address: a}));
        if(j.demo && j.demo_code) sessionStorage.setItem('harsh_otp_demo', j.demo_code);
        else sessionStorage.removeItem('harsh_otp_demo');
      }catch(e){}
      location.href = '/checkout/otp';
    })
    .catch(function(){ pb.disabled = false; pb.style.opacity = 1; alert('Network error — dobara try karo'); });
  });
})();

/* ================= /checkout/otp page ================= */
(function(){
  var page = document.getElementById('otpPage');
  if(!page) return;
  var otpId = '';
  try{ otpId = sessionStorage.getItem('harsh_otp_id') || ''; }catch(e){}
  if(!otpId){ location.href = '/checkout'; return; }
  var em = document.getElementById('coOtpEmail');
  try{ if(em) em.textContent = sessionStorage.getItem('harsh_otp_email') || ''; }catch(e){}
  function paintDemo(code){
    var d = document.getElementById('coDemo');
    if(!d) return;
    if(code){ d.style.display = 'block'; d.textContent = 'Demo mode (email abhi configured nahi): OTP = ' + code; }
    else d.style.display = 'none';
  }
  try{ paintDemo(sessionStorage.getItem('harsh_otp_demo') || ''); }catch(e){}
  function showErr(m){
    var e2 = document.getElementById('coOtpErr');
    if(e2){ e2.style.display = 'block'; e2.style.background = '#fdecea'; e2.style.color = '#c62828'; e2.textContent = '\u274c ' + m; }
  }
  var vb = document.getElementById('coVerify');
  if(vb) vb.addEventListener('click', function(){
    var code = (document.getElementById('coOtpIn').value || '').replace(/\D/g, '');
    if(code.length !== 6){ showErr('6-digit OTP daalo'); return; }
    var errEl = document.getElementById('coOtpErr'); if(errEl) errEl.style.display = 'none';
    vb.disabled = true;
    fetch('/otp/verify', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({otp_id: otpId, code: code})})
    .then(function(r){ return r.json(); })
    .then(function(j){
      vb.disabled = false;
      if(!j.ok){ showErr(j.err || 'Galat OTP — dobara try karo'); return; }
      try{
        if((sessionStorage.getItem('harsh_otp_from') || '') === 'cart') writeCart([]);
        paintBadge();
        ['harsh_otp_id','harsh_otp_email','harsh_otp_demo','harsh_otp_from','harsh_otp_payload','harsh_buy'].forEach(function(k){ sessionStorage.removeItem(k); });
      }catch(e){}
      location.href = '/order/' + (j.oid || '');
    })
    .catch(function(){ vb.disabled = false; showErr('Network error — dobara try karo'); });
  });
  var rb = document.getElementById('coResend');
  if(rb) rb.addEventListener('click', function(){
    var payload = null;
    try{ payload = JSON.parse(sessionStorage.getItem('harsh_otp_payload') || 'null'); }catch(e){}
    if(!payload){ location.href = '/checkout'; return; }
    rb.disabled = true;
    fetch('/otp/new', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(payload)})
    .then(function(r){ return r.json(); })
    .then(function(j){
      rb.disabled = false;
      if(!j.ok){ showErr(j.err || 'OTP dobara nahi bhej paya'); return; }
      try{
        sessionStorage.setItem('harsh_otp_id', j.otp_id || '');
        if(j.demo && j.demo_code) sessionStorage.setItem('harsh_otp_demo', j.demo_code);
        else sessionStorage.removeItem('harsh_otp_demo');
        paintDemo(j.demo && j.demo_code ? j.demo_code : '');
      }catch(e){}
      var e2 = document.getElementById('coOtpErr');
      if(e2){ e2.style.display = 'block'; e2.style.background = '#e8f5e9'; e2.style.color = '#2e7d32'; e2.textContent = '\u2705 Naya OTP email par bhej diya gaya'; }
      var inp = document.getElementById('coOtpIn'); if(inp) inp.value = '';
    })
    .catch(function(){ rb.disabled = false; showErr('Network error'); });
  });
})();
"""


@app.get("/checkout")
def r_checkout():
    if not session.get("uid"):
        return redirect("/login?next=/checkout&err=" +
                        re.sub(r"\s+", "+", "Checkout ke liye login zaroori hai — bina account ke order nahi"))
    return chrome(CHECKOUT, title="Order Review & Payment", user=current_user())


@app.get("/checkout/otp")
def r_checkout_otp():
    if not session.get("uid"):
        return redirect("/login?next=/checkout/otp&err=" +
                        re.sub(r"\s+", "+", "OTP verify ke liye login zaroori hai"))
    return chrome(CHECKOTP, title="Email OTP Verify", user=current_user())


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
