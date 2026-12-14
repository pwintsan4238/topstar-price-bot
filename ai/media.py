"""Product photos and PDF catalogs sent through Telegram."""
import csv
import io
import json
import os
import re
import time

import requests

from . import memory as mem
from .deps import B, cfg

_photo_cache = {"map": {}, "at": 0.0}


def _norm(s):
    return re.sub(r"[^a-z0-9+]", "", (s or "").lower())


def _sheet_photo_urls():
    """Photo URL per row number, read from the sheet's 11th column ('Product Photo') when it holds a real link."""
    if time.time() - _photo_cache["at"] < 300 and _photo_cache["map"]:
        return _photo_cache["map"]
    m = {}
    try:
        r = requests.get(B.csv_url, timeout=20)
        for rec in csv.reader(io.StringIO(r.content.decode("utf-8"))):
            if len(rec) > 10 and rec[0].strip().isdigit() and rec[10].strip().lower().startswith("http"):
                m[rec[0].strip()] = rec[10].strip()
    except Exception:
        pass
    try:
        with open(cfg().photos_json, encoding="utf-8") as f:  # optional {model: url} file
            for k, v in json.load(f).items():
                m.setdefault("model:" + _norm(k), v)
    except Exception:
        pass
    _photo_cache.update(map=m, at=time.time())
    return m


def photo_for(row):
    """Return a Telegram file_id (uploaded by admin) or an https URL, or None."""
    fid = mem.get_photo(row["no"])
    if fid:
        return fid
    m = _sheet_photo_urls()
    return m.get(str(row["no"])) or m.get("model:" + _norm(row["model"]))


def send_photo(chat_id, photo, caption=""):
    r = B.tg("sendPhoto", chat_id=chat_id, photo=photo, caption=caption[:1000], parse_mode="HTML")
    return bool(r is not None and getattr(r, "ok", False))


def send_catalog(chat_id, name=None):
    """Send a catalog PDF: admin-uploaded (Telegram file_id) first, then ./catalog/*.pdf, then CATALOG_URL."""
    rec = mem.get_catalog(name)
    if rec:
        r = B.tg("sendDocument", chat_id=chat_id, document=rec["file_id"], caption=rec["name"][:200])
        return bool(r is not None and getattr(r, "ok", False)), rec["name"]
    d = cfg().catalog_dir
    if os.path.isdir(d):
        files = sorted(f for f in os.listdir(d) if f.lower().endswith(".pdf") and (not name or name.lower() in f.lower()))
        if files:
            with open(os.path.join(d, files[0]), "rb") as fh:
                r = requests.post(f"{B.api}/sendDocument", data={"chat_id": chat_id}, files={"document": (files[0], fh)}, timeout=60)
            return bool(r.ok), files[0]
    url = os.environ.get("CATALOG_URL")
    if url:
        r = B.tg("sendDocument", chat_id=chat_id, document=url)
        return bool(r is not None and getattr(r, "ok", False)), "catalog"
    return False, None
