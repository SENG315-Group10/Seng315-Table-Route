"""Account and session data live with the order service. Platform administrators require the CLI or private deployment settings."""
import hashlib
import json
import os
import re
import secrets
import time
import unicodedata

from flask import jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from common.platform import WRITE_LOCK, Problem, body, database

AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, username TEXT NOT NULL, name_key TEXT UNIQUE NOT NULL,
 password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','admin')), restaurant_id TEXT,
 platform_access INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions (
 digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
CREATE TABLE IF NOT EXISTS auth_attempts (source TEXT NOT NULL, stamp INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS auth_window ON auth_attempts(stamp);
"""
SESSION_TTL = 12 * 60 * 60


def password_hash(value):
    if not isinstance(value, str) or not 3 <= len(value) <= 128 or not value.strip():
        raise Problem(400, "invalid_password", "Use a password with 3 to 128 characters.")
    return generate_password_hash(value, method="scrypt:32768:8:3")


def username(value):
    name = unicodedata.normalize("NFKC", value.strip()) if isinstance(value, str) else ""
    if not re.fullmatch(r"[\w.-]{3,32}", name) or not any(c.isalnum() for c in name):
        raise Problem(400, "invalid_username", "Use 3–32 letters, numbers, dots, hyphens or underscores.")
    return name


def insert_user(db, name, hashed, role, restaurant_id=None):
    if role == "admin" and not re.fullmatch(r"r[1-9][0-9]{0,12}", restaurant_id or ""):
        raise Problem(400, "invalid_assignment", "Select a restaurant for the administrator.")
    if role != "admin":
        restaurant_id = None
    user = {"id": secrets.token_hex(16), "username": name, "role": role, "restaurant_id": restaurant_id}
    # Keep the two-value role CHECK and store the privileged grant separately.
    cursor = db.execute("INSERT INTO users "
                        "(id,username,name_key,password_hash,role,restaurant_id,platform_access) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (user["id"], name, name.casefold(), hashed, "admin" if role == "platform" else role,
                         restaurant_id, int(role == "platform")))
    if not cursor.rowcount:
        raise Problem(409, "username_taken", "That username is taken. Try a different one.")
    return user


def bootstrap_admins(app):
    """Create missing accounts from private Order settings without resetting existing passwords."""
    accounts = []
    for prefix, role, rid in [("ADMIN", "admin", os.getenv("ADMIN_RESTAURANT", "r1")),
                              ("PLATFORM", "platform", None)]:
        name, secret = os.getenv(prefix + "_USERNAME"), os.getenv(prefix + "_PASSWORD")
        if name or secret:
            if not name or not secret:
                raise RuntimeError(f"Supply both {prefix}_USERNAME and {prefix}_PASSWORD.")
            accounts.append((name, secret, role, rid))

    # Optional, Order-only seed for the classroom demo. Never expose these values via the API.
    try:
        extra = json.loads(os.getenv("DEMO_ACCOUNTS_JSON") or "{}")
    except ValueError:
        raise RuntimeError("DEMO_ACCOUNTS_JSON must be valid JSON.") from None
    if not isinstance(extra, dict):
        raise RuntimeError("DEMO_ACCOUNTS_JSON must be an object.")
    for key, pair in extra.items():
        if not re.fullmatch(r"r[1-8]|customer", key) or not isinstance(pair, list) or len(pair) != 2:
            raise RuntimeError("Expected r1 through r8 or customer mapped to a username/password pair.")
        role, rid = ("customer", None) if key == "customer" else ("admin", key)
        accounts.append((*pair, role, rid))
    if not accounts:
        return
    with database(app) as db:
        db.execute(WRITE_LOCK)
        seen = set()
        for raw, secret, role, rid in accounts:
            name = username(raw)
            key = name.casefold()
            if key in seen:
                raise RuntimeError("Duplicate configured account name.")
            seen.add(key)
            row = db.execute("SELECT role,restaurant_id,platform_access FROM users WHERE name_key=%s",
                             (key,)).fetchone()
            if row is None:
                insert_user(db, name, password_hash(secret), role, rid)
            elif tuple(row) != ("admin" if role == "platform" else role, rid, int(role == "platform")):
                raise RuntimeError("Configured account already has a different role or restaurant.")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def session_key():
    return digest(request.headers.get("X-Session", ""))


def identity(row):
    user = {key: row[key] for key in ("id", "username", "role", "restaurant_id")}
    if row["role"] == "admin" and row["platform_access"] and row["restaurant_id"] is None:
        user["role"] = "platform"
    elif row["role"] == "admin" and not row["restaurant_id"]:
        raise Problem(403, "unassigned", "An owner needs a restaurant assignment.")
    return user


def current_user(app):
    with database(app) as db:
        row = db.execute("SELECT u.id, u.username, u.role, u.restaurant_id, u.platform_access FROM sessions s JOIN users u ON u.id=s.user_id "
                         "WHERE u.enabled=1 AND s.digest=%s AND s.expires>%s", (session_key(), int(time.time()))).fetchone()
    if not row:
        raise Problem(401, "login_required", "Please sign in to continue.")
    return identity(row)


def start_session(db, user):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE expires<=%s OR digest=%s", (now, session_key()))
    db.execute("INSERT INTO sessions (digest,user_id,expires) VALUES (%s,%s,%s)", (digest(token), user["id"], now + SESSION_TTL))
    return jsonify(user=user, token=token, max_age=SESSION_TTL)


def install_auth(app):
    dummy = password_hash(secrets.token_hex(16))

    def limit():
        source = digest(request.headers.get("X-Client-IP", "local"))
        now = int(time.time())
        with database(app) as db:
            db.execute("DELETE FROM auth_attempts WHERE stamp<=%s", (now - 300,))
            attempts = db.execute("SELECT count(*) FROM auth_attempts WHERE source=%s", (source,)).fetchone()[0]
            if attempts >= 20:
                raise Problem(429, "rate_limited", "Too many attempts. Try again in five minutes.")
            db.execute("INSERT INTO auth_attempts (source,stamp) VALUES (%s,%s)", (source, now))

    @app.get("/auth/me")
    def me():
        return jsonify(user=current_user(app))

    @app.post("/auth/register")
    def register():
        limit()
        data = body()
        if any(key in data for key in ("role", "is_admin", "restaurant_id", "platform_access", "enabled")):
            raise Problem(403, "forbidden", "Account permissions cannot be selected.")
        name = username(data.get("username"))
        hashed = password_hash(data.get("password"))
        with database(app) as db:
            user = insert_user(db, name, hashed, "customer")
            return start_session(db, user), 201

    @app.post("/auth/login")
    def login():
        limit()
        data = body()
        name = username(data.get("username"))
        password = data.get("password")
        with database(app) as db:
            row = db.execute("SELECT * FROM users WHERE name_key=%s", (name.casefold(),)).fetchone()
            if (not isinstance(password, str) or len(password) > 128 or
                    not check_password_hash(row["password_hash"] if row else dummy, password) or not row or not row["enabled"]):
                raise Problem(401, "invalid_credentials", "Incorrect username or password.")
            db.execute(WRITE_LOCK)
            if not db.execute("SELECT 1 FROM users WHERE id=%s AND password_hash=%s AND enabled=1",
                              (row["id"], row["password_hash"])).fetchone():
                raise Problem(401, "credentials_changed", "Please sign in again.")
            return start_session(db, identity(row))

    @app.post("/auth/password")
    def change_password():
        user = current_user(app)
        limit()
        data = body()
        current = data.get("current")
        with database(app) as db:
            row = db.execute("SELECT password_hash FROM users WHERE id=%s", (user["id"],)).fetchone()
            if not isinstance(current, str) or not check_password_hash(row[0], current):
                raise Problem(400, "invalid_password", "Your current password is incorrect.")
            if current == data.get("password"):
                raise Problem(400, "unchanged_password", "Choose a different password.")
            updated = db.execute("UPDATE users SET password_hash=%s WHERE id=%s AND password_hash=%s",
                                 (password_hash(data.get("password")), user["id"], row[0]))
            if not updated.rowcount:
                raise Problem(409, "credentials_changed", "Please sign in again.")
            db.execute("DELETE FROM sessions WHERE user_id=%s", (user["id"],))
            return start_session(db, user)

    @app.post("/auth/logout")
    def logout():
        with database(app) as db:
            db.execute("DELETE FROM sessions WHERE digest=%s", (session_key(),))
        return jsonify(user=None)


if __name__ == "__main__":
    import argparse
    import getpass
    from common.platform import open_schema, schema_name

    parser = argparse.ArgumentParser(description="Create an administrator in the Order database (needs DATABASE_URL)")
    parser.add_argument("username")
    access = parser.add_mutually_exclusive_group(required=True)
    access.add_argument("--restaurant", help="Owner restaurant ID, for example r1")
    access.add_argument("--platform", action="store_true", help="Create a platform administrator")
    args = parser.parse_args()
    try:
        admin = username(args.username)
        password = getpass.getpass("New admin password (3–128 characters): ")
        if password != getpass.getpass("Repeat password: "):
            raise SystemExit("Passwords did not match.")
        with open_schema(schema_name("order")) as conn:
            conn.execute(AUTH_SCHEMA)
            insert_user(conn, admin, password_hash(password), "platform" if args.platform else "admin", args.restaurant)
    except Problem as error:
        raise SystemExit(error.message) from error
    print("Administrator created.")
