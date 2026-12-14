"""SQLite store: conversation memory, customer facts, human handoff, document chunks, media ids."""
import os
import re
import sqlite3
import threading
import time

from .deps import cfg

_lock = threading.RLock()
_conn = {}


def db():
    path = cfg().db_path
    with _lock:
        c = _conn.get(path)
        if c is None:
            if path != ":memory:":
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            c = sqlite3.connect(path, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.executescript("""
            CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, chat_id INTEGER, role TEXT, text TEXT, ts REAL);
            CREATE INDEX IF NOT EXISTS ix_msg ON messages(chat_id, id);
            CREATE TABLE IF NOT EXISTS facts(chat_id INTEGER, k TEXT, v TEXT, ts REAL, PRIMARY KEY(chat_id,k));
            CREATE TABLE IF NOT EXISTS handoff(chat_id INTEGER PRIMARY KEY, reason TEXT, ts REAL, acked REAL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, ts REAL);
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(text, doc_id UNINDEXED, tokenize='trigram');
            CREATE TABLE IF NOT EXISTS catalogs(name TEXT PRIMARY KEY, file_id TEXT, ts REAL);
            CREATE TABLE IF NOT EXISTS photos(no TEXT PRIMARY KEY, file_id TEXT, ts REAL);
            """)
            _conn[path] = c
        return c


def reset_for_tests():
    with _lock:
        for c in _conn.values():
            c.close()
        _conn.clear()
    import os
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(cfg().db_path + suffix)
        except OSError:
            pass


# ---- conversation ----
def add_message(chat_id, role, text):
    with _lock:
        db().execute("INSERT INTO messages(chat_id,role,text,ts) VALUES(?,?,?,?)", (chat_id, role, text[:4000], time.time()))
        db().commit()


def history(chat_id, n=16):
    with _lock:
        rows = db().execute("SELECT role,text FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?", (chat_id, n)).fetchall()
    return [(r["role"], r["text"]) for r in reversed(rows)]


def forget_chat(chat_id):
    with _lock:
        for t in ("messages", "facts", "handoff"):
            db().execute(f"DELETE FROM {t} WHERE chat_id=?", (chat_id,))
        db().commit()


# ---- customer facts ----
def set_fact(chat_id, k, v):
    with _lock:
        db().execute("INSERT OR REPLACE INTO facts VALUES(?,?,?,?)", (chat_id, k, str(v)[:300], time.time()))
        db().commit()


def facts(chat_id):
    with _lock:
        return {r["k"]: r["v"] for r in db().execute("SELECT k,v FROM facts WHERE chat_id=?", (chat_id,))}


# ---- human handoff ----
def set_handoff(chat_id, reason):
    with _lock:
        db().execute("INSERT OR REPLACE INTO handoff(chat_id,reason,ts,acked) VALUES(?,?,?,0)", (chat_id, reason[:500], time.time()))
        db().commit()


def clear_handoff(chat_id):
    with _lock:
        cur = db().execute("DELETE FROM handoff WHERE chat_id=?", (chat_id,))
        db().commit()
        return cur.rowcount > 0


def in_handoff(chat_id):
    with _lock:
        return db().execute("SELECT * FROM handoff WHERE chat_id=?", (chat_id,)).fetchone()


def handoff_should_ack(chat_id, every=1800):
    with _lock:
        r = db().execute("SELECT acked FROM handoff WHERE chat_id=?", (chat_id,)).fetchone()
        if r and time.time() - (r["acked"] or 0) > every:
            db().execute("UPDATE handoff SET acked=? WHERE chat_id=?", (time.time(), chat_id))
            db().commit()
            return True
        return False


def handoffs():
    with _lock:
        return [dict(r) for r in db().execute("SELECT chat_id,reason,ts FROM handoff ORDER BY ts")]


# ---- documents (full-text search) ----
def add_doc(name, kind, chunks):
    with _lock:
        d = db()
        old = d.execute("SELECT id FROM docs WHERE name=?", (name,)).fetchall()
        for r in old:  # re-uploading the same name replaces it
            d.execute("DELETE FROM chunks WHERE doc_id=?", (r["id"],))
            d.execute("DELETE FROM docs WHERE id=?", (r["id"],))
        cur = d.execute("INSERT INTO docs(name,kind,ts) VALUES(?,?,?)", (name, kind, time.time()))
        did = cur.lastrowid
        d.executemany("INSERT INTO chunks(text,doc_id) VALUES(?,?)", [(c, did) for c in chunks])
        d.commit()
        return did


def list_docs():
    with _lock:
        return [dict(r) for r in db().execute(
            "SELECT d.id,d.name,d.kind,(SELECT COUNT(*) FROM chunks c WHERE c.doc_id=d.id) AS chunks FROM docs d ORDER BY d.id")]


def delete_doc(name):
    with _lock:
        d = db()
        ids = [r["id"] for r in d.execute("SELECT id FROM docs WHERE name=?", (name,))]
        for i in ids:
            d.execute("DELETE FROM chunks WHERE doc_id=?", (i,))
            d.execute("DELETE FROM docs WHERE id=?", (i,))
        d.commit()
        return len(ids)


def search_chunks(query, limit=4):
    toks = [t for t in re.split(r"\s+", query.strip()) if t]
    long_t = [t.replace('"', "") for t in toks if len(t) >= 3]
    with _lock:
        d = db()
        if long_t:  # trigram index: works for Burmese (no spaces) and English
            expr = " OR ".join(f'"{t}"' for t in long_t)
            rows = d.execute(
                "SELECT c.text, d.name, bm25(chunks) AS s FROM chunks c JOIN docs d ON d.id=c.doc_id "
                "WHERE chunks MATCH ? ORDER BY s LIMIT ?", (expr, limit)).fetchall()
        else:
            like = f"%{query.strip()}%"
            rows = d.execute("SELECT c.text, d.name FROM chunks c JOIN docs d ON d.id=c.doc_id WHERE c.text LIKE ? LIMIT ?",
                             (like, limit)).fetchall() if query.strip() else []
    return [{"doc": r["name"], "text": r["text"]} for r in rows]


# ---- media ids ----
def set_catalog(name, file_id):
    with _lock:
        db().execute("INSERT OR REPLACE INTO catalogs VALUES(?,?,?)", (name, file_id, time.time()))
        db().commit()


def get_catalog(name=None):
    with _lock:
        if name:
            r = db().execute("SELECT * FROM catalogs WHERE lower(name) LIKE ? ORDER BY ts DESC", (f"%{name.lower()}%",)).fetchone()
        else:
            r = db().execute("SELECT * FROM catalogs ORDER BY ts DESC").fetchone()
        return dict(r) if r else None


def list_catalogs():
    with _lock:
        return [r["name"] for r in db().execute("SELECT name FROM catalogs ORDER BY ts DESC")]


def set_photo(no, file_id):
    with _lock:
        db().execute("INSERT OR REPLACE INTO photos VALUES(?,?,?)", (str(no), file_id, time.time()))
        db().commit()


def get_photo(no):
    with _lock:
        r = db().execute("SELECT file_id FROM photos WHERE no=?", (str(no),)).fetchone()
        return r["file_id"] if r else None
