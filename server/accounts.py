# -*- coding: utf-8 -*-
"""Multi-user portal accounts: users, login sessions, per-user API keys, device tokens.

Pure stdlib (SQLite). The portal (portal.py) owns auth; each user gets an
isolated data directory and a worker brain.py that reads its own keys from here.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("QIANQIAN_ACCOUNTS_DB") or (SERVER_DIR / "accounts.db"))
USERS_DIR = Path(os.environ.get("QIANQIAN_USERS_DIR") or (SERVER_DIR / "users"))
LEGACY_DIR = Path(os.environ.get("QIANQIAN_LEGACY_DIR") or SERVER_DIR)

USERNAME_RE = re.compile(r"^[a-z\u4e00-\u9fff][a-z0-9_\u4e00-\u9fff]{1,19}$")
SESSION_TTL = 30 * 24 * 3600
PBKDF2_ROUNDS = 150000

# Keys a user can fill in on the account page. Secrets are masked when shown.
KEY_FIELDS = ("DASHSCOPE_API_KEY", "AMAP_KEY", "QWEN_URL", "QWEN_MODEL", "TTS_MODEL")
SECRET_FIELDS = ("DASHSCOPE_API_KEY", "AMAP_KEY")
KEY_MAX_LEN = 400

_lock = threading.RLock()


class AccountError(Exception):
    pass


def _db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(DB_PATH), timeout=10)
    c.row_factory = sqlite3.Row
    return c


def init():
    with _lock:
        c = _db()
        try:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL DEFAULT '',
                pw_salt TEXT NOT NULL,
                pw_hash TEXT NOT NULL,
                is_owner INTEGER NOT NULL DEFAULT 0,
                data_dir TEXT NOT NULL,
                keys_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS devices (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                last_seen REAL NOT NULL DEFAULT 0
            );
            """)
            c.commit()
        finally:
            c.close()


def normalize_username(username):
    return unicodedata.normalize("NFKC", username or "").strip().lower()


def _hash_pw(password, salt_hex):
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                             bytes.fromhex(salt_hex), PBKDF2_ROUNDS)
    return dk.hex()


def _public(row):
    d = {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "is_owner": bool(row["is_owner"]),
        "data_dir": row["data_dir"],
        "created_at": row["created_at"],
    }
    return d


def _legacy_keys():
    out = {}
    env = LEGACY_DIR / ".env"
    if not env.is_file():
        return out
    try:
        lines = env.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k in KEY_FIELDS:
            v = v.strip().strip('"').strip("'").strip()
            if v:
                out[k] = v[:KEY_MAX_LEN]
    return out


def register(username, password, display_name=""):
    username = normalize_username(username)
    if not USERNAME_RE.match(username):
        raise AccountError("用户名需为 2–20 位中文/字母/数字/下划线，且以中文或字母开头")
    if not password or len(password) < 6:
        raise AccountError("密码至少 6 位")
    if len(password) > 128:
        raise AccountError("密码太长了")
    with _lock:
        c = _db()
        try:
            if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise AccountError("这个用户名已经被注册了")
            first = c.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 0
            if first:
                data_dir = str(LEGACY_DIR)
                keys = _legacy_keys()
            else:
                data_dir = str(USERS_DIR / username)
                keys = {}
            Path(data_dir).mkdir(parents=True, exist_ok=True)
            (USERS_DIR / username).mkdir(parents=True, exist_ok=True)
            salt = secrets.token_hex(16)
            pw_hash = _hash_pw(password, salt)
            cur = c.execute(
                "INSERT INTO users(username, display_name, pw_salt, pw_hash, is_owner, data_dir, keys_json, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (username, (display_name or "").strip()[:30], salt, pw_hash,
                 1 if first else 0, data_dir,
                 json.dumps(keys, ensure_ascii=False), time.time()))
            c.commit()
            row = c.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
            return _public(row)
        finally:
            c.close()


def login(username, password):
    username = normalize_username(username)
    with _lock:
        c = _db()
        try:
            row = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            if not row:
                return None
            if not hmac.compare_digest(row["pw_hash"], _hash_pw(password or "", row["pw_salt"])):
                return None
            return _public(row)
        finally:
            c.close()


def create_session(user_id):
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _lock:
        c = _db()
        try:
            c.execute("INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                      (token, int(user_id), now, now + SESSION_TTL))
            c.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            c.commit()
        finally:
            c.close()
    return token


def session_user(token):
    if not token:
        return None
    with _lock:
        c = _db()
        try:
            row = c.execute(
                "SELECT u.*, s.expires_at AS s_exp FROM sessions s JOIN users u ON u.id=s.user_id"
                " WHERE s.token=?", (token,)).fetchone()
            if not row:
                return None
            if row["s_exp"] < time.time():
                c.execute("DELETE FROM sessions WHERE token=?", (token,))
                c.commit()
                return None
            return _public(row)
        finally:
            c.close()


def delete_session(token):
    if not token:
        return
    with _lock:
        c = _db()
        try:
            c.execute("DELETE FROM sessions WHERE token=?", (token,))
            c.commit()
        finally:
            c.close()


def get_user(user_id):
    with _lock:
        c = _db()
        try:
            row = c.execute("SELECT * FROM users WHERE id=?", (int(user_id),)).fetchone()
            return _public(row) if row else None
        finally:
            c.close()


def get_by_username(username):
    username = normalize_username(username)
    with _lock:
        c = _db()
        try:
            row = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            return _public(row) if row else None
        finally:
            c.close()


def owner():
    with _lock:
        c = _db()
        try:
            row = c.execute(
                "SELECT * FROM users ORDER BY is_owner DESC, id ASC LIMIT 1").fetchone()
            return _public(row) if row else None
        finally:
            c.close()


def list_users():
    with _lock:
        c = _db()
        try:
            rows = c.execute("SELECT * FROM users ORDER BY id").fetchall()
            return [_public(r) for r in rows]
        finally:
            c.close()


def _load_keys(c, user_id):
    row = c.execute("SELECT keys_json FROM users WHERE id=?", (int(user_id),)).fetchone()
    if not row:
        return {}
    try:
        obj = json.loads(row["keys_json"] or "{}")
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def keys_for(user_id):
    with _lock:
        c = _db()
        try:
            return _load_keys(c, user_id)
        finally:
            c.close()


def update_keys(user_id, updates, clear_secrets=False):
    with _lock:
        c = _db()
        try:
            keys = _load_keys(c, user_id)
            if clear_secrets:
                for f in SECRET_FIELDS:
                    keys.pop(f, None)
            for k, v in (updates or {}).items():
                if k not in KEY_FIELDS:
                    continue
                v = str(v if v is not None else "").strip()
                if not v:
                    continue                      # blank leaves the saved value untouched
                keys[k] = v[:KEY_MAX_LEN]
            c.execute("UPDATE users SET keys_json=? WHERE id=?",
                      (json.dumps(keys, ensure_ascii=False), int(user_id)))
            c.commit()
            return keys
        finally:
            c.close()


def clear_keys(user_id, fields):
    """Remove only the named saved fields (e.g. DashScope key) for one user."""
    fields = [f for f in (fields or []) if f in KEY_FIELDS]
    if not fields:
        return
    with _lock:
        c = _db()
        try:
            keys = _load_keys(c, user_id)
            for f in fields:
                keys.pop(f, None)
            c.execute("UPDATE users SET keys_json=? WHERE id=?",
                      (json.dumps(keys, ensure_ascii=False), int(user_id)))
            c.commit()
        finally:
            c.close()


def key_status(user_id):
    """Safe-to-render view of saved keys: no full secret ever leaves the server."""
    keys = keys_for(user_id)
    out = {}
    for f in KEY_FIELDS:
        v = keys.get(f) or ""
        if not v:
            out[f] = {"set": False, "hint": "", "value": ""}
        elif f in SECRET_FIELDS:
            tail = v[-4:] if len(v) >= 4 else "****"
            out[f] = {"set": True, "hint": "已保存（尾号 " + tail + "）", "value": ""}
        else:
            out[f] = {"set": True, "hint": "", "value": v}
    return out


def create_device(user_id, name="", max_devices=8):
    with _lock:
        c = _db()
        try:
            n = c.execute("SELECT COUNT(*) AS n FROM devices WHERE user_id=?",
                          (int(user_id),)).fetchone()["n"]
            if n >= max_devices:
                raise AccountError("设备令牌最多 %d 个，先撤销不用的" % max_devices)
            token = secrets.token_urlsafe(18)
            c.execute("INSERT INTO devices(token, user_id, name, created_at, last_seen) VALUES (?,?,?,?,0)",
                      (token, int(user_id), (name or "").strip()[:30], time.time()))
            c.commit()
            return token
        finally:
            c.close()


def list_devices(user_id):
    with _lock:
        c = _db()
        try:
            rows = c.execute("SELECT * FROM devices WHERE user_id=? ORDER BY created_at",
                             (int(user_id),)).fetchall()
            return [{"token": r["token"], "name": r["name"],
                     "created_at": r["created_at"], "last_seen": r["last_seen"]}
                    for r in rows]
        finally:
            c.close()


def revoke_device(user_id, token):
    with _lock:
        c = _db()
        try:
            cur = c.execute("DELETE FROM devices WHERE token=? AND user_id=?",
                            (str(token or "").strip(), int(user_id)))
            c.commit()
            return cur.rowcount > 0
        finally:
            c.close()


def device_user(token):
    token = str(token or "").strip()
    if not token:
        return None, None
    with _lock:
        c = _db()
        try:
            row = c.execute(
                "SELECT d.token AS dtok, d.name AS dname, d.last_seen AS dseen, u.*"
                " FROM devices d JOIN users u ON u.id=d.user_id WHERE d.token=?",
                (token,)).fetchone()
            if not row:
                return None, None
            dev = {"token": row["dtok"], "name": row["dname"], "last_seen": row["dseen"]}
            return _public(row), dev
        finally:
            c.close()


def touch_device(token, now=None):
    token = str(token or "").strip()
    if not token:
        return
    with _lock:
        c = _db()
        try:
            c.execute("UPDATE devices SET last_seen=? WHERE token=?",
                      (now if now is not None else time.time(), token))
            c.commit()
        finally:
            c.close()


init()
