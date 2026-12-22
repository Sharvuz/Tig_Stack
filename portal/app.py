from contextlib import contextmanager
from functools import wraps
import gzip
import io
import json
import os
from pathlib import Path
import re
import time

import secrets
import sqlite3
import zlib
from urllib.parse import urlencode, urlsplit

import requests
import cloud
import tenants
from flask import Flask, Response, abort, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=8 * 1024 * 1024, SESSION_COOKIE_SAMESITE="Lax")
data = Path(os.environ.get("PORTAL_DATA_DIR", "/app/data"))
data.mkdir(parents=True, exist_ok=True)
plugins = ("cpu", "mem", "disk", "net")
device_types = {"esxi_vm": "Máy ảo ESXi", "external_client": "Thiết bị bên ngoài"}


def admin_url(name):
    value = os.getenv(name, "").strip().rstrip("/")
    pattern = r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?(?:/ui)?" if name == "ESXI_URL" else r"https?://[a-zA-Z0-9.-]+(?::[0-9]+)?"
    return value if re.fullmatch(pattern, value) else None


@contextmanager
def db():
    conn = sqlite3.connect(data / "portal.db", timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


with db() as conn:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL, token TEXT UNIQUE NOT NULL,
        hostname TEXT NOT NULL, interval_sec INTEGER NOT NULL DEFAULT 5,
        enable_cpu INTEGER NOT NULL DEFAULT 1, enable_mem INTEGER NOT NULL DEFAULT 1,
        enable_disk INTEGER NOT NULL DEFAULT 1, enable_net INTEGER NOT NULL DEFAULT 0,
        config_version INTEGER NOT NULL DEFAULT 1
    )""")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
    required = {"username", "password_hash", "token"}
    if not required <= columns:
        raise RuntimeError("Existing portal users schema needs migration; database retained.")
    defaults = {"hostname": "TEXT", "interval_sec": "INTEGER NOT NULL DEFAULT 5",
                "config_version": "INTEGER NOT NULL DEFAULT 1"}
    defaults.update({f"enable_{key}": f"INTEGER NOT NULL DEFAULT {int(key != 'net')}"
                     for key in plugins})
    for key, definition in defaults.items():
        if key not in columns:
            conn.execute(f"ALTER TABLE users ADD COLUMN {key} {definition}")
    if "device_type" not in columns:
        conn.execute("""ALTER TABLE users ADD COLUMN device_type TEXT NOT NULL
                     DEFAULT 'external_client' CHECK(device_type IN ('esxi_vm','external_client'))""")
        conn.execute("UPDATE users SET config_version=config_version+1")
    conn.execute("UPDATE users SET hostname = username || '-pc' WHERE hostname IS NULL")
    conn.execute("CREATE TABLE IF NOT EXISTS portal_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT OR IGNORE INTO portal_meta VALUES ('session_secret', ?)",
                 (secrets.token_hex(32),))
    app.secret_key = conn.execute(
        "SELECT value FROM portal_meta WHERE key = 'session_secret'"
    ).fetchone()["value"]


def find_user(column, value):
    with db() as conn:
        return conn.execute(f"SELECT * FROM users WHERE {column} = ?", (value,)).fetchone()


def csrf_check():
    supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
    expected = session.get("csrf")
    if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
        abort(403)


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(32)
    return session["csrf"]


@app.get("/")
def index():
    user = find_user("username", session.get("username"))
    if user is None:
        return redirect(url_for("login"))
    base = public_origin()
    args = {"token": user["token"], "base": base}
    return render_template("dashboard.html", user=user, plugins=plugins, is_admin=cloud.admin(user),
                           device_types=device_types, esxi_url=admin_url("ESXI_URL"),
                           grafana_url=admin_url("GRAFANA_URL"), csrf=csrf_token(),
                           config=url_for("agent_config", **args),
                           linux=url_for("script_sh", **args),
                           windows=url_for("script_ps1", **args))


@app.route("/register", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    register = request.path == "/register"
    error = None
    if request.method == "POST":
        csrf_check()
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        if register:
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", username):
                error = "Tên tài khoản phải có 1–48 ký tự ASCII hợp lệ."
            elif not 8 <= len(password) <= 256:
                error = "Mật khẩu phải có 8–256 ký tự."
            else:
                try:
                    with db() as conn:
                        conn.execute("BEGIN IMMEDIATE")
                        if conn.execute("SELECT 1 FROM users WHERE lower(hostname)=?", (username+"-pc",)).fetchone():
                            abort(409, "Hostname mặc định đã có người sử dụng.")
                        conn.execute("""INSERT INTO users (username, password_hash, token, hostname)
                                        VALUES (?, ?, ?, ?)""",
                                     (username, generate_password_hash(password),
                                      secrets.token_urlsafe(32), f"{username}-pc"))
                except sqlite3.IntegrityError:
                    error = "Tên tài khoản đã được sử dụng."
        else:
            user = find_user("username", username)
            if not user or len(password) > 256 or not check_password_hash(user["password_hash"], password):
                error = "Tên tài khoản hoặc mật khẩu không đúng."
        if not error:
            cloud.forget()
            session.clear()
            session["username"] = username
            return redirect(url_for("index"))
    return render_template("auth.html", register=register, error=error, csrf=csrf_token()), 400 if error else 200


@app.post("/logout")
def logout():
    csrf_check()
    cloud.forget()
    session.clear()
    return redirect(url_for("login"))


@app.post("/api/settings")
def settings():
    username = session.get("username")
    if not username:
        abort(401)
    csrf_check()
    values = request.get_json() if request.is_json else request.form
    if not hasattr(values, "get"):
        abort(400)
    hostname = values.get("hostname")
    interval = values.get("interval_sec")
    device = values.get("device_type")
    if "device_type" in values and (not isinstance(device, str) or device not in device_types):
        abort(400, "Loại thiết bị không hợp lệ.")
    if (not isinstance(hostname, str)
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}", hostname)
            or str(interval) not in {"2", "5", "10", "30"}):
        abort(400, "Hostname hoặc chu kỳ thu thập không hợp lệ.")
    flags = [int(str(values.get(f"enable_{key}", "")).lower() in {"1", "true", "on"})
             for key in plugins]
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM users WHERE lower(hostname)=lower(?) AND username<>?",
                        (hostname, username)).fetchone():
            abort(409, "Hostname đã được dùng. Hãy chọn tên khác.")
        row = conn.execute("""UPDATE users SET hostname=?, device_type=coalesce(?,device_type), interval_sec=?, enable_cpu=?,
                           enable_mem=?, enable_disk=?, enable_net=?, config_version=config_version+1
                           WHERE username=? RETURNING config_version""",
                           (hostname, device, int(interval), *flags, username)).fetchone()
        if row is None:
            abort(401)
    if request.is_json:
        return {"version": row["config_version"], "hostname": hostname}
    return redirect(url_for("index"), code=303)


def agent_required(view):
    @wraps(view)
    def authorized(*args, **kwargs):
        token = request.args.get("token")
        g.agent = find_user("token", token) if token else None
        if g.agent is None:
            abort(401)
        return view(*args, **kwargs)
    return authorized


def public_origin():
    # TLS terminates at Nginx or Cloudflare. Keep the original Host and port.
    if request.headers.get("X-Forwarded-Proto") == "https":
        return "https://" + request.host
    return request.host_url.rstrip("/")


def origin():
    raw = request.args.get("base", public_origin()).rstrip("/")
    try:
        if not re.fullmatch(r"https?://[a-zA-Z0-9.\[\]:-]+", raw):
            abort(400)
        url = urlsplit(raw)
        if (url.scheme in {"http", "https"} and url.hostname and not url.username
                and not url.password and not url.path and not url.query and not url.fragment
                and re.fullmatch(r"[a-zA-Z0-9.:\[\]-]+", url.netloc)):
            port = url.port
            if port is None or port > 0:
                return raw
    except ValueError:
        pass
    abort(400, "base phải là địa chỉ gốc HTTP hoặc HTTPS của portal.")


@app.after_request
def private_responses(response):
    response.headers["X-Frame-Options"]="DENY"
    response.headers["X-Content-Type-Options"]="nosniff"
    if not request.path.startswith("/influx/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/api/agent/version")
@agent_required
def agent_version():
    return {"version": g.agent["config_version"], "hostname": g.agent["hostname"]}


@app.get("/api/agent/config")
@agent_required
def agent_config():
    user = g.agent
    quote = json.dumps
    config = [
        "[global_tags]", f"  owner = {quote(user['username'])}",
        f"  device_type = {quote(user['device_type'])}",
        "", "[agent]", f'  interval = "{user["interval_sec"]}s"',
        f'  flush_interval = "{user["interval_sec"]}s"',
        f"  hostname = {quote(user['hostname'])}", "", "[[inputs.system]]",
    ]
    for plugin in plugins:
        if user[f"enable_{plugin}"]:
            config.extend(["", f"[[inputs.{plugin}]]"])
            if plugin == "cpu":
                config.extend(["  percpu = false", "  totalcpu = true"])
    config.extend([
        "", "[[outputs.influxdb]]", f'  urls = [{quote(origin() + "/influx")}]',
        '  database = "telegraf"', "  skip_database_creation = true",
        '  content_encoding = "identity"', '  username = "telegraf"',
        f"  password = {quote(user['token'])}", "",
    ])
    return attachment("\n".join(config), "telegraf.conf")


def attachment(body, filename):
    return Response(body, mimetype="text/plain",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def script_context():
    base = origin()
    return {
        "version_url": f"{base}/api/agent/version?" + urlencode({"token": g.agent["token"]}),
        "config_url": f"{base}/api/agent/config?" + urlencode({"token": g.agent["token"], "base": base}),
    }


@app.get("/api/agent/script.sh")
@agent_required
def script_sh():
    return attachment(render_template("agent.sh", **script_context()), "install-telegraf.sh")


@app.get("/api/agent/script.ps1")
@agent_required
def script_ps1():
    return attachment(render_template("agent.ps1", **script_context()), "install-telegraf.ps1")


# Split only on unescaped delimiters in the measurement/tag portion.
series_pattern = re.compile(rb"^(?:\\.|[^\\ \r\n])+")
separator = re.compile(rb"\\.|,")


def owned_points(payload, owner, hostname, device):
    for line in payload.split(b"\n"):
        line = line.rstrip(b"\r")
        if not line or line.startswith(b"#"):
            continue
        series = series_pattern.match(line)
        if not series:
            return False
        key = series.group()
        parts = []
        start = 0
        for match in separator.finditer(key):
            if match.group() == b",":
                parts.append(key[start:match.start()])
                start = match.end()
        parts.append(key[start:])
        owners = [tag for tag in parts[1:] if tag.split(b"=", 1)[0].replace(b"\\", b"") == b"owner"]
        hosts = [tag for tag in parts[1:] if tag.split(b"=", 1)[0].replace(b"\\", b"") == b"host"]
        types = [tag for tag in parts[1:] if tag.split(b"=", 1)[0].replace(b"\\", b"") == b"device_type"]
        if types and types != [b"device_type=" + device.encode()]:
            return False
        if hosts != [b"host=" + hostname.encode()]:
            return False
        if owners != [b"owner=" + owner.encode()]:
            return False
    return True


@app.route("/influx/<path:subpath>", methods=["GET", "HEAD", "POST"])
def influx(subpath):
    if subpath == "ping" and request.method in {"GET", "HEAD"}:
        try:
            upstream = requests.request(request.method, "http://influxdb:8086/ping", timeout=5)
        except requests.RequestException:
            abort(502)
        return Response(status=upstream.status_code, headers={
            key: value for key, value in upstream.headers.items()
            if key.lower() in {"x-influxdb-version", "x-influxdb-build"}
        })
    if subpath != "write" or request.method != "POST":
        abort(404)
    auth = request.authorization
    user = find_user("token", auth.password) if auth and auth.type == "basic" and auth.username == "telegraf" else None
    if not user:
        abort(401)
    encoding = request.headers.get("Content-Encoding", "")
    body = request.get_data()
    if encoding.lower() == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as compressed:
                payload = compressed.read(app.config["MAX_CONTENT_LENGTH"] + 1)
        except (OSError, EOFError, ValueError, zlib.error):
            abort(400, "Dữ liệu gzip không hợp lệ.")
    elif encoding.lower() in {"", "identity"}:
        payload = body
    else:
        abort(415)
    if len(payload) > app.config["MAX_CONTENT_LENGTH"]:
        abort(413)
    if not owned_points(payload, user["username"], user["hostname"], user["device_type"]):
        abort(403, "Tag owner không khớp tài khoản.")
    params = {"db": "telegraf"}
    for key in ("precision", "rp"):
        if key in request.args:
            params[key] = request.args[key]
    headers = {"Content-Type": request.content_type or "text/plain"}
    if encoding:
        headers["Content-Encoding"] = encoding
    try:
        upstream = requests.post("http://influxdb:8086/write", params=params, data=body,
                                 headers=headers, timeout=(3, 15))
    except requests.RequestException:
        abort(502)
    return Response(upstream.content, status=upstream.status_code,
                    content_type=upstream.headers.get("Content-Type", "text/plain"))

@app.get("/api/metrics")
def metrics():
    user = find_user("username", session.get("username"))
    if not user:
        abort(401)
    owner, host = user["username"], user["hostname"]
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]+", name) for name in (owner, host)):
        abort(400)
    where = f""""owner"='{owner}' AND "host"='{host}'"""
    # Identity and hostname come exclusively from the authenticated SQLite row.
    selected = request.args.get("device_type", "")
    if selected:
        if selected != user["device_type"]:
            abort(403)
        where += f""" AND "device_type"='{selected}'"""
    interval = user["interval_sec"]
    bucket = max(5, interval)
    queries = {"system": f'SELECT last("uptime") FROM "system" WHERE {where}'}
    expressions = {
        "cpu": '100-mean("usage_idle")',
        "mem": 'mean("used_percent")',
        "disk": 'max("used_percent")',
        "net": 'non_negative_derivative(mean("bytes_recv"),1s),non_negative_derivative(mean("bytes_sent"),1s)',
    }
    for key, expr in expressions.items():
        if user["enable_" + key]:
            extra = ' AND "cpu"=\'cpu-total\'' if key == "cpu" else ""
            groups = f"time({bucket}s)"
            if key == "disk":
                extra = ' AND "fstype" !~ /^(?i:cdfs|udf)$/'
                groups += ', "device", "path"'
            queries[key] = (f'SELECT {expr} FROM "{key}" WHERE {where}{extra} '
                            f'AND time > now()-10m GROUP BY {groups} fill(none)')
    try:
        response = requests.get("http://influxdb:8086/query",
                                params={"db":"telegraf","epoch":"s","q":";".join(queries.values())},
                                timeout=4)
        response.raise_for_status()
        results = response.json()["results"]
        if len(results) != len(queries) or any("error" in r for r in results):
            abort(502)
        series = {key: result.get("series", [{}])[0].get("values", [])
                  for key, result in zip(queries, results)}
    except (requests.RequestException, KeyError, ValueError, IndexError):
        abort(502)
    disks = []
    if "disk" in queries:
        # Keep the per-bucket maximum for clients using the original API.
        maxima = {}
        for item in results[list(queries).index("disk")].get("series", []):
            tags = item.get("tags", {})
            device, path = tags.get("device", ""), tags.get("path", "")
            label = device if re.fullmatch(r"[A-Za-z]:", device) else path or device or "Disk"
            rows = item.get("values", [])
            disks.append({"label": label, "values": rows})
            for stamp, value in rows:
                maxima[stamp] = max(value, maxima.get(stamp, value))
        disks.sort(key=lambda d: d["label"])
        series["disk"] = sorted(maxima.items())
    system = series.pop("system")
    last, uptime = system[0] if system else (None, None)
    return {"device_type": user["device_type"], "hostname":host, "version":user["config_version"], "series":series, "disks":disks,
            "last":last, "uptime":uptime, "online":bool(last and time.time()-last <= max(20,interval*3+5))}



cloud.install(app, db, find_user, csrf_check)

tenants.install(app, db, find_user, csrf_check)
