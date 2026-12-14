"""Runtime AI settings saved next to the database (so the admin can switch provider / set a key from Telegram, no terminal)."""
import json
import os
import threading

_lock = threading.Lock()


def _path(db_path):
    return os.path.join(os.path.dirname(db_path) or ".", "ai_settings.json")


def load(db_path):
    try:
        with open(_path(db_path), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save(db_path, **kw):
    with _lock:
        data = load(db_path)
        data.update({k: v for k, v in kw.items()})
        p = _path(db_path)
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        tmp = p + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, p)
