#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 caddaric <https://github.com/caddaric9527>
"""
lanlog - iStoreOS / OpenWrt 设备连接与断开时间记录

只记录：谁在什么时间连上、什么时间断开、在线多久。
不采集任何流量数据。

纯标准库实现，无第三方依赖。
采集：iw station dump（无线客户端在线判定）、dnsmasq lease、ip neigh（有线）
存储：SQLite（devices / sessions）
服务：内置 HTTP API + 单页前端

环境变量：
  LANLOG_DB            数据库路径，默认 /etc/lanlog/lanlog.db
  LANLOG_HOST          监听地址，默认 0.0.0.0
  LANLOG_PORT          监听端口，默认 8765
  LANLOG_LAN           LAN 网桥，默认 br-lan
  LANLOG_INTERVAL      采集周期（秒），默认 10
  LANLOG_OFFLINE_GRACE 离线判定宽限（秒），默认 60
  LANLOG_SESSION_RETENTION 会话保留（天），默认 90
  LANLOG_PASS           访问密码（可选）。设了就要求先在网页上输密码登录，
                        不设则局域网内任何人都能打开。没有用户名，只要密码
  LANLOG_SESSION_DAYS   登录有效期（天），默认 30
  LANLOG_TOKEN          只读令牌：?t=<token> 可读数据（LuCI 状态页用），
                        不能用于 POST
  LANLOG_MOCK=1        模拟数据源，用于本地调试
"""

import errno
import glob
import hashlib
import hmac
import json
import os
import re
import signal
import socket
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

VERSION = "2.1.0"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")


def env_int(name, default):
    try:
        return int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


DB_PATH = os.environ.get("LANLOG_DB") or "/etc/lanlog/lanlog.db"
HOST = os.environ.get("LANLOG_HOST", "0.0.0.0")
PORT = env_int("LANLOG_PORT", 8765)
LAN_IFACE = os.environ.get("LANLOG_LAN", "br-lan")
INTERVAL = max(3, env_int("LANLOG_INTERVAL", 10))
OFFLINE_GRACE = max(0, env_int("LANLOG_OFFLINE_GRACE", 60))
SESSION_RETENTION_D = env_int("LANLOG_SESSION_RETENTION", 90)
MOCK = os.environ.get("LANLOG_MOCK", "") == "1"
# 反向代理挂载前缀。外部用 HTTPS 域名访问 LuCI 时，浏览器不允许页面去取
# 另一个端口的 http 接口（混合内容），只能让反代把 /lanlog/ 转到本服务。
# nginx 的 proxy_pass 末尾不带斜杠时会把前缀原样传给上游，所以在这里剥掉，
# 两种写法都能用。设成空串可关闭。
URL_PREFIX = os.environ.get("LANLOG_PREFIX", "/lanlog").rstrip("/")
# 访问密码：留空 = 不认证。没有用户名，登录页只要密码。
AUTH_PASS = os.environ.get("LANLOG_PASS", "")
# 只读令牌：给 LuCI 状态页用。页面跑在 http://<路由器>/ 上，去取
# http://<路由器>:8765/ 的数据属于跨源请求，浏览器不会带上 Cookie，
# 也没有 LuCI 的会话可用，所以用一个只存在路由器 uci 里的令牌替代：
# 能读 uci 的只有登录 LuCI 的人，权限面没有扩大。
# 令牌仅放行 GET，改数据仍必须登录。
AUTH_TOKEN = os.environ.get("LANLOG_TOKEN", "")
COOKIE_NAME = "lanlog_sid"
SESSION_DAYS = max(1, env_int("LANLOG_SESSION_DAYS", 30))
# 会话票据的签名密钥由密码派生：改一次密码，所有旧 Cookie 立刻失效，
# 不用额外维护一张会话表（路由器上没有 redis，也不值得为它建表）。
_SESSION_KEY = hashlib.sha256(
    ("lanlog-session\0%s\0%s\0%s" % (AUTH_PASS, AUTH_TOKEN, VERSION)).encode("utf-8")
).digest()


MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")
RE_STATION = re.compile(r"^Station\s+([0-9a-fA-F:]{17})")
RE_SIG = re.compile(r"^\s*signal:\s*(-?\d+)")

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    mac         TEXT PRIMARY KEY,
    ip          TEXT,
    hostname    TEXT,
    alias       TEXT,
    iface       TEXT,
    wireless    INTEGER DEFAULT 0,
    online      INTEGER DEFAULT 0,
    signal      INTEGER,
    first_seen  INTEGER,
    last_seen   INTEGER
);
CREATE TABLE IF NOT EXISTS sessions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    mac           TEXT NOT NULL,
    ip            TEXT,
    hostname      TEXT,
    iface         TEXT,
    wireless      INTEGER DEFAULT 0,
    connect_ts    INTEGER,
    disconnect_ts INTEGER
);
CREATE INDEX IF NOT EXISTS idx_sessions_mac ON sessions(mac, connect_ts);
CREATE INDEX IF NOT EXISTS idx_sessions_disc ON sessions(disconnect_ts);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


# ---------------------------------------------------------------- 工具函数

_LOG_LOCK = threading.Lock()


def log(msg):
    """每行都带 [lanlog] 前缀。

    procd 把 stdout 记成 python3[pid]，`logread -e lanlog` 只保留消息里
    出现 lanlog 的行 —— 不带前缀时 traceback 的 "File ... lanlog.py"
    会打出来，但真正的异常类型和原因那一行会被过滤掉，排查时只能看到
    一堆没有原因的堆栈。
    """
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    lines = str(msg).splitlines() or [""]
    try:
        with _LOG_LOCK:
            sys.stdout.write(
                "".join("[lanlog] %s %s\n" % (ts, ln) for ln in lines))
            sys.stdout.flush()
    except (OSError, ValueError):
        pass


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def run(cmd, timeout=5):
    """执行 shell 命令，失败返回空串"""
    try:
        out = subprocess.check_output(
            cmd, shell=True, stderr=subprocess.DEVNULL, timeout=timeout)
        return out.decode("utf-8", "replace")
    except Exception:
        return ""


def migrate(conn):
    """把早期含流量统计的数据库迁移为纯上下线记录，丢弃流量字段"""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(devices)")]
    if "rx_total" not in cols:
        return
    log("检测到旧版数据库，迁移为仅记录上下线（流量数据不再保留）")
    conn.executescript("""
        DROP TABLE IF EXISTS samples;
        ALTER TABLE devices RENAME TO devices_old;
        CREATE TABLE devices (
            mac TEXT PRIMARY KEY, ip TEXT, hostname TEXT, alias TEXT, iface TEXT,
            wireless INTEGER DEFAULT 0, online INTEGER DEFAULT 0, signal INTEGER,
            first_seen INTEGER, last_seen INTEGER
        );
        INSERT INTO devices(mac, ip, hostname, alias, iface, wireless, online, signal, first_seen, last_seen)
            SELECT mac, ip, hostname, alias, iface, wireless, 0, signal, first_seen, last_seen
            FROM devices_old;
        DROP TABLE devices_old;
        ALTER TABLE sessions RENAME TO sessions_old;
        CREATE TABLE sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, mac TEXT NOT NULL, ip TEXT, hostname TEXT,
            iface TEXT, wireless INTEGER DEFAULT 0, connect_ts INTEGER, disconnect_ts INTEGER
        );
        INSERT INTO sessions(mac, ip, hostname, iface, wireless, connect_ts, disconnect_ts)
            SELECT mac, ip, hostname, iface, wireless, connect_ts, disconnect_ts FROM sessions_old;
        DROP TABLE sessions_old;
    """)
    conn.commit()


def init_db():
    d = os.path.dirname(DB_PATH)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    conn = get_db()
    try:
        conn.executescript(SCHEMA)
        migrate(conn)
        conn.executescript(SCHEMA)          # 迁移后补齐索引
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('version',?)", (VERSION,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- 数据源

def wireless_ifaces():
    """枚举无线接口（AP/STA 均会列出）"""
    ifs = []
    for p in glob.glob("/sys/class/net/*/wireless"):
        ifs.append(os.path.basename(os.path.dirname(p)))
    if not ifs:
        for line in run("iw dev").splitlines():
            line = line.strip()
            if line.startswith("Interface "):
                ifs.append(line.split()[1])
    return sorted(set(ifs))


def station_clients(iface):
    """iw dev <iface> station dump -> {mac: signal}，只判断在线与否并取信号强度"""
    res = {}
    mac = None
    for line in run("iw dev %s station dump" % iface).splitlines():
        m = RE_STATION.match(line.strip())
        if m:
            mac = m.group(1).lower()
            res[mac] = None
            continue
        if mac is None:
            continue
        m = RE_SIG.match(line)
        if m and res[mac] is None:
            res[mac] = int(m.group(1))
    return res


LEASE_FILES = ("/tmp/dhcp.leases", "/var/dhcp.leases", "/tmp/hosts/dhcp.leases", "/tmp/dnsmasq.leases")


def read_leases():
    """解析 dnsmasq lease -> {mac: {ip, hostname, expires}}"""
    res = {}
    for path in LEASE_FILES:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", errors="replace") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) < 3:
                        continue
                    try:
                        expires = int(parts[0])
                    except ValueError:
                        continue
                    mac = parts[1].lower()
                    if not MAC_RE.match(mac):
                        continue
                    host = parts[3] if len(parts) > 3 else ""
                    if host in ("*", "-"):
                        host = ""
                    res[mac] = {"ip": parts[2], "hostname": host, "expires": expires}
        except OSError:
            continue
        if res:
            break
    return res


def read_neigh(iface):
    """解析 ip neigh -> {ip: state}"""
    res = {}
    for line in run("ip neigh show dev %s" % iface).splitlines():
        parts = line.split()
        if not parts:
            continue
        res[parts[0]] = parts[-1].upper()
    return res


# ---------------------------------------------------------------- Mock 数据源

class MockSource(object):
    """本地调试用：模拟设备的周期性上下线"""

    NAMES = [
        ("aa:11:22:33:44:01", "iPhone-15-Pro", "192.168.1.101", "wlan0", 1),
        ("aa:11:22:33:44:02", "MacBook-Air", "192.168.1.102", "wlan0", 1),
        ("aa:11:22:33:44:03", "Xiaomi-TV", "192.168.1.103", "wlan1", 1),
        ("aa:11:22:33:44:04", "ESP32-Sensor", "192.168.1.104", "wlan1", 1),
        ("aa:11:22:33:44:05", "NAS-4Bay", "192.168.1.105", "eth0", 0),
        ("aa:11:22:33:44:06", "Desktop-Win11", "192.168.1.106", "eth0", 0),
        ("aa:11:22:33:44:07", "iPad-mini", "192.168.1.107", "wlan0", 1),
        ("aa:11:22:33:44:08", "Printer-HP", "192.168.1.108", "eth0", 0),
    ]

    def __init__(self):
        self.t0 = time.time()

    def snapshot(self):
        elapsed = time.time() - self.t0
        res = {}
        for idx, (mac, host, ip, iface, wireless) in enumerate(self.NAMES):
            phase = (int(elapsed) + idx * 37) % 180
            if idx in (3, 5) and phase > 140:
                continue
            res[mac] = {
                "mac": mac, "ip": ip, "hostname": host, "iface": iface,
                "wireless": wireless,
                "signal": -45 - idx * 3 if wireless else None,
            }
        return res


# ---------------------------------------------------------------- 采集器

class Collector(threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)
        self.daemon = True
        self.stop_flag = threading.Event()
        self.online = {}        # mac -> session_id
        self.missed = {}        # mac -> 首次未出现的 ts
        self.last_cleanup = 0
        self.mock = MockSource() if MOCK else None
        self._restore()

    def _restore(self):
        """进程重启后接管仍未关闭的会话，避免把同一段在线拆成两条"""
        conn = get_db()
        try:
            rows = conn.execute(
                "SELECT id, mac FROM sessions WHERE disconnect_ts IS NULL").fetchall()
            for r in rows:
                self.online[r["mac"]] = r["id"]
            conn.execute("UPDATE devices SET online=0")
            conn.commit()
            if rows:
                log("接管未关闭会话 %d 条" % len(rows))
        finally:
            conn.close()

    def snapshot(self):
        if self.mock:
            return self.mock.snapshot()
        now = time.time()
        res = {}
        for iface in wireless_ifaces():
            for mac, sig in station_clients(iface).items():
                res[mac] = {"mac": mac, "iface": iface, "wireless": 1, "signal": sig}
        leases = read_leases()
        neigh = read_neigh(LAN_IFACE)
        use_neigh = len(neigh) > 0
        for mac, l in leases.items():
            if mac in res:
                res[mac]["ip"] = l["ip"]
                res[mac]["hostname"] = l["hostname"]
                continue
            if l["expires"] and l["expires"] < now - 60:
                continue
            if use_neigh:
                state = neigh.get(l["ip"])
                if state is None or state in ("FAILED", "INCOMPLETE"):
                    continue
            res[mac] = {"mac": mac, "ip": l["ip"], "hostname": l["hostname"],
                        "iface": LAN_IFACE, "wireless": 0, "signal": None}
        # 无线设备补全 IP / 主机名
        for mac, info in res.items():
            if info.get("wireless") and mac in leases and not info.get("ip"):
                info["ip"] = leases[mac]["ip"]
                info["hostname"] = leases[mac]["hostname"]
        return res

    def run(self):
        log("采集线程启动，周期 %ds，LAN=%s%s" % (INTERVAL, LAN_IFACE, "（MOCK）" if MOCK else ""))
        while not self.stop_flag.is_set():
            started = time.time()
            try:
                self.tick()
            except Exception as e:  # 单次失败不影响循环
                log("采集异常: %r" % (e,))
            self.stop_flag.wait(max(1.0, INTERVAL - (time.time() - started)))

    def stop(self):
        self.stop_flag.set()

    def tick(self):
        snap = self.snapshot()
        now = int(time.time())
        conn = get_db()
        try:
            for mac, info in snap.items():
                self._online(conn, mac, info, now)
            for mac in list(self.online.keys()):
                if mac in snap:
                    self.missed.pop(mac, None)
                    continue
                first_miss = self.missed.setdefault(mac, now)
                if now - first_miss >= OFFLINE_GRACE:
                    self._offline(conn, mac, now)
            conn.commit()
            if now - self.last_cleanup >= 3600:
                self._cleanup(conn, now)
                self.last_cleanup = now
        finally:
            conn.close()

    def _online(self, conn, mac, info, now):
        row = conn.execute("SELECT online FROM devices WHERE mac=?", (mac,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO devices(mac, ip, hostname, iface, wireless, online, signal,"
                " first_seen, last_seen) VALUES(?,?,?,?,?,1,?,?,?)",
                (mac, info.get("ip"), info.get("hostname"), info.get("iface"),
                 1 if info.get("wireless") else 0, info.get("signal"), now, now))
        else:
            conn.execute(
                "UPDATE devices SET ip=COALESCE(?, ip), hostname=COALESCE(?, hostname),"
                " iface=?, wireless=?, online=1, signal=COALESCE(?, signal), last_seen=?"
                " WHERE mac=?",
                (info.get("ip"), info.get("hostname"), info.get("iface"),
                 1 if info.get("wireless") else 0, info.get("signal"), now, mac))
        if mac not in self.online:
            cur = conn.execute(
                "INSERT INTO sessions(mac, ip, hostname, iface, wireless, connect_ts)"
                " VALUES(?,?,?,?,?,?)",
                (mac, info.get("ip"), info.get("hostname"), info.get("iface"),
                 1 if info.get("wireless") else 0, now))
            self.online[mac] = cur.lastrowid
            self.missed.pop(mac, None)
            log("上线 %s %s (%s)" % (info.get("hostname") or "-", mac, info.get("ip") or "-"))

    def _offline(self, conn, mac, now):
        sid = self.online.pop(mac, None)
        self.missed.pop(mac, None)
        conn.execute("UPDATE devices SET online=0 WHERE mac=?", (mac,))
        if sid is None:
            return
        conn.execute("UPDATE sessions SET disconnect_ts=? WHERE id=?", (now, sid))
        row = conn.execute("SELECT hostname, ip, connect_ts FROM sessions WHERE id=?",
                           (sid,)).fetchone()
        if row:
            log("离线 %s %s (%s) 在线 %d 分钟" % (
                row["hostname"] or "-", mac, row["ip"] or "-", (now - row["connect_ts"]) // 60))

    def _cleanup(self, conn, now):
        removed = conn.execute(
            "DELETE FROM sessions WHERE disconnect_ts IS NOT NULL AND disconnect_ts < ?",
            (now - SESSION_RETENTION_D * 86400,)).rowcount
        conn.commit()
        if removed:
            log("清理历史会话 %d 条" % removed)


# ---------------------------------------------------------------- 会话票据
# 格式：<过期时间戳>.<HMAC>。无状态、可自校验，重启服务不影响已发的票；
# 只有改密码或改令牌会让它们全部失效（签名密钥由这两者派生）。

def new_session(ttl):
    exp = "%d" % (int(time.time()) + ttl)
    sig = hmac.new(_SESSION_KEY, exp.encode("ascii"), hashlib.sha256).hexdigest()
    return "%s.%s" % (exp, sig)


def session_ok(value):
    if not value or "." not in value:
        return False
    exp, sig = value.split(".", 1)
    try:
        if int(exp) < time.time():
            return False
    except ValueError:
        return False
    want = hmac.new(_SESSION_KEY, exp.encode("ascii"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig)


def set_cookie(value, max_age):
    return {"Set-Cookie": "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax"
            % (COOKIE_NAME, value, max_age)}


# ---------------------------------------------------------------- HTTP 服务

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "lanlog/" + VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # ---- 基础响应
    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # 令牌走查询串，别让它透过 Referer 漏到别处
        self.send_header("Referrer-Policy", "no-referrer")
        if getattr(self, "_via_token", False) or getattr(self, "_cors", False):
            # LuCI 状态页是跨源 fetch（:80 → :8765），必须显式放行。
            # _cors 用于公开接口（health）：状态页要用它探测哪条路径通得过去，
            # 拿不到响应头就没法判断，而这接口本来就不含任何设备数据。
            self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=float))

    def _token_ok(self):
        if not AUTH_TOKEN:
            return False
        try:
            t = (parse_qs(urlparse(self.path).query).get("t") or [""])[0]
        except Exception:
            return False
        if not t:
            return False
        try:
            return hmac.compare_digest(t, AUTH_TOKEN)
        except TypeError:
            return False

    def _cookie_sid(self):
        """从 Cookie 头里取会话票据。不引 http.cookies：精简固件未必带那个模块，
        而这里的格式是固定的 name=value，手解更省事。"""
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE_NAME:
                return v.strip()
        return ""

    def _auth_ok(self, allow_token=True):
        self._via_token = False
        if allow_token and self._token_ok():
            self._via_token = True
            return True
        # 没设密码 = 不认证。只设了密码而没有用户名，是因为登录页只要密码：
        # HTTP Basic 的账号框删不掉，浏览器原生弹框又丑又会被记住，
        # 所以改用「一个密码 + 签名 Cookie」。
        if not AUTH_PASS:
            return True
        return session_ok(self._cookie_sid())

    def _deny(self):
        # 不要回 WWW-Authenticate：带了它浏览器就会弹原生登录框，
        # 前端自绘的密码页就没机会出现。
        self._send(401, json.dumps({"error": "unauthorized"}))

    def _login(self, body):
        pw = str(body.get("password") or "")
        if not AUTH_PASS:
            return self._json({"ok": True, "auth": False})
        try:
            good = hmac.compare_digest(pw, AUTH_PASS)
        except TypeError:
            good = False
        if not good:
            # 明文 HTTP 上挡不住嗅探，但至少别让脚本每秒试上千次
            time.sleep(0.8)
            return self._json({"error": "bad password"}, 401)
        ttl = SESSION_DAYS * 86400
        log("密码登录成功 %s" % self.client_peer())
        return self._send(200, json.dumps({"ok": True, "days": SESSION_DAYS}),
                          extra=set_cookie(new_session(ttl), ttl))

    def _logout(self):
        return self._send(200, json.dumps({"ok": True}),
                          extra=set_cookie("", 0))

    def client_peer(self):
        try:
            return self.client_address[0]
        except Exception:
            return "?"

    def do_OPTIONS(self):
        # 预检请求不带凭据，直接放行 OPTIONS 本身，真正的关卡在 GET / POST
        self._via_token = True
        self._send(204, b"", "text/plain",
                   extra={"Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                          "Access-Control-Allow-Headers": "Authorization, Content-Type"})

    # ---- 路由
    def _local_path(self, path):
        # 反代把 /lanlog/xxx 原样转上来时剥掉前缀，内部路由只认 /api/ 与静态路径
        if URL_PREFIX:
            if path == URL_PREFIX:
                return "/"
            if path.startswith(URL_PREFIX + "/"):
                return path[len(URL_PREFIX):]
        return path

    def do_GET(self):
        u = urlparse(self.path)
        # /lanlog 少了尾斜杠时页面里的相对路径 api/x 会解析到 /api/x，先纠正
        if URL_PREFIX and u.path == URL_PREFIX:
            loc = URL_PREFIX + "/" + (("?" + u.query) if u.query else "")
            return self._send(302, b"", "text/plain", extra={"Location": loc})
        path = self._local_path(u.path)
        q = parse_qs(u.query)
        try:
            # 健康检查公开：只回版本与开关，不含任何设备数据。装/排障时不必
            # 先登录（install.sh 的探活、LuCI 页面判断是否要登录都用它）。
            if path == "/api/health":
                self._cors = True
                return self._json(self.health())
            if path.startswith("/api/") and not self._auth_ok():
                return self._deny()
            if path.startswith("/api/"):
                return self._api(path, q)
            # 静态资源不设防：前端要先把密码页本身取下来，才能让用户输密码。
            # 页面里没有任何数据，数据全在 /api/ 后面。
            return self._static(path)
        except Exception as e:
            log("请求异常 %s: %r" % (path, e))
            return self._json({"error": str(e)}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        path = self._local_path(u.path)
        q = parse_qs(u.query)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 65536:
                return self._json({"error": "body too large"}, 413)
            raw = self.rfile.read(length) if length else b""
            body = {}
            if raw:
                try:
                    body = json.loads(raw.decode("utf-8"))
                except ValueError:
                    body = {}
            body.update({k: v[0] for k, v in q.items()})
            if path == "/api/login":
                return self._login(body)
            if path == "/api/logout":
                return self._logout()
            # 令牌只读：写操作必须用密码登录过（Cookie）
            if not self._auth_ok(allow_token=False):
                return self._deny()
            return self._post(path, body)
        except Exception as e:
            return self._json({"error": str(e)}, 500)

    # ---- 静态资源
    def _static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        rel = unquote(rel)
        if ".." in rel or rel.startswith("/"):
            return self._send(403, "forbidden", "text/plain")
        full = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not full.startswith(os.path.normpath(WEB_DIR)) or not os.path.isfile(full):
            return self._send(404, "not found", "text/plain")
        ext = os.path.splitext(full)[1].lower()
        with open(full, "rb") as f:
            data = f.read()
        return self._send(200, data, MIME.get(ext, "application/octet-stream"))

    # ---- API
    def health(self):
        return {"ok": True, "version": VERSION, "mock": MOCK,
                "lan": LAN_IFACE, "interval": INTERVAL, "grace": OFFLINE_GRACE,
                "auth": bool(AUTH_PASS), "session_days": SESSION_DAYS}

    def _api(self, path, q):
        if path == "/api/summary":
            return self._json(self.api_summary())
        if path == "/api/devices":
            return self._json({"devices": self.api_devices()})
        if path == "/api/events":
            limit = min(500, int(q.get("limit", ["60"])[0]))
            return self._json({"events": self.api_events(limit)})
        if path == "/api/sessions":
            mac = (q.get("mac") or [""])[0].lower()
            if not MAC_RE.match(mac):
                return self._json({"error": "bad mac"}, 400)
            return self._json({"sessions": self.api_sessions(mac)})
        return self._json({"error": "not found"}, 404)

    def _post(self, path, body):
        mac = (body.get("mac") or "").lower()
        if not MAC_RE.match(mac):
            return self._json({"error": "bad mac"}, 400)
        conn = get_db()
        try:
            if path == "/api/alias":
                alias = (body.get("alias") or "").strip()[:40]
                conn.execute("UPDATE devices SET alias=? WHERE mac=?", (alias or None, mac))
                conn.commit()
                return self._json({"ok": True})
            if path == "/api/forget":
                conn.execute("DELETE FROM devices WHERE mac=?", (mac,))
                conn.execute("DELETE FROM sessions WHERE mac=?", (mac,))
                conn.commit()
                return self._json({"ok": True})
        finally:
            conn.close()
        return self._json({"error": "not found"}, 404)

    # ---- 数据组装
    def api_summary(self):
        conn = get_db()
        try:
            now = int(time.time())
            lt = time.localtime()
            today = int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1)))
            row = conn.execute(
                "SELECT COUNT(*) n, SUM(online) onl FROM devices").fetchone()
            connects = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE connect_ts>=?", (today,)).fetchone()[0]
            disconnects = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE disconnect_ts>=?", (today,)).fetchone()[0]
            new_dev = conn.execute(
                "SELECT COUNT(*) FROM devices WHERE first_seen>=?", (today,)).fetchone()[0]
            total_sess = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            last = conn.execute(
                "SELECT MAX(ts) FROM (SELECT connect_ts ts FROM sessions"
                " UNION ALL SELECT disconnect_ts FROM sessions)").fetchone()[0]
            return {
                "version": VERSION,
                "now": now,
                "online": row["onl"] or 0,
                "devices": row["n"] or 0,
                "today_connects": connects,
                "today_disconnects": disconnects,
                "today_new_devices": new_dev,
                "total_sessions": total_sess,
                "last_event": last,
                "mock": MOCK,
            }
        finally:
            conn.close()

    def api_devices(self):
        conn = get_db()
        try:
            rows = conn.execute(
                "SELECT d.*,"
                " (SELECT COUNT(*) FROM sessions s WHERE s.mac=d.mac) sess_count,"
                " (SELECT connect_ts FROM sessions s WHERE s.mac=d.mac"
                "  ORDER BY connect_ts DESC LIMIT 1) sess_start,"
                " (SELECT disconnect_ts FROM sessions s WHERE s.mac=d.mac"
                "  ORDER BY connect_ts DESC LIMIT 1) sess_end"
                " FROM devices d ORDER BY d.online DESC, d.last_seen DESC").fetchall()
            out = []
            for r in rows:
                out.append({
                    "mac": r["mac"],
                    "ip": r["ip"],
                    "hostname": r["hostname"],
                    "alias": r["alias"],
                    "name": r["alias"] or r["hostname"] or r["mac"],
                    "iface": r["iface"],
                    "wireless": bool(r["wireless"]),
                    "online": bool(r["online"]),
                    "signal": r["signal"],
                    "first_seen": r["first_seen"],
                    "last_seen": r["last_seen"],
                    "sessions": r["sess_count"],
                    "sess_start": r["sess_start"],
                    "sess_end": r["sess_end"],
                })
            return out
        finally:
            conn.close()

    def api_events(self, limit):
        conn = get_db()
        try:
            rows = conn.execute(
                "SELECT 'connect' AS type, connect_ts AS ts, mac, hostname, ip, iface,"
                " wireless, 0 AS dur, id FROM sessions WHERE connect_ts IS NOT NULL"
                " UNION ALL "
                "SELECT 'disconnect', disconnect_ts, mac, hostname, ip, iface, wireless,"
                " disconnect_ts - connect_ts, id FROM sessions WHERE disconnect_ts IS NOT NULL"
                " ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
            return [{
                "type": r["type"], "ts": r["ts"], "mac": r["mac"],
                "name": r["hostname"] or r["mac"], "ip": r["ip"],
                "iface": r["iface"], "wireless": bool(r["wireless"]),
                "duration": r["dur"], "session": r["id"],
            } for r in rows]
        finally:
            conn.close()

    def api_sessions(self, mac):
        conn = get_db()
        try:
            now = int(time.time())
            rows = conn.execute(
                "SELECT * FROM sessions WHERE mac=? ORDER BY connect_ts DESC LIMIT 100",
                (mac,)).fetchall()
            return [{
                "id": r["id"],
                "connect_ts": r["connect_ts"],
                "disconnect_ts": r["disconnect_ts"],
                "duration": (r["disconnect_ts"] or now) - r["connect_ts"],
                "iface": r["iface"],
                "wireless": bool(r["wireless"]),
                "online": r["disconnect_ts"] is None,
            } for r in rows]
        finally:
            conn.close()


# ---------------------------------------------------------------- 入口

class LanlogHTTPServer(ThreadingHTTPServer):
    """绕开 http.server 的 socket.getfqdn()。

    HTTPServer.server_bind() 末尾会执行 server_name = socket.getfqdn(host)，
    而 socket.getfqdn("0.0.0.0") 会把 gethostname() 丢给
    socket.gethostbyaddr()。CPython 用 "idna" codec 解析这个参数，
    OpenWrt 的 python3-light 把 encodings.idna 拆出去了，于是：

        LookupError: unknown encoding: idna

    这既不是 OSError（getfqdn 内部的 except error 抓不到），也和端口无关，
    表现就是 bind 阶段崩溃。server_name 只用于生成 URL / CGI 变量，
    这里用监听地址或主机名代替即可，不触发任何编码器。
    """

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        if host and host not in ("0.0.0.0", "::"):
            self.server_name = host
        else:
            try:
                self.server_name = socket.gethostname()
            except Exception:
                self.server_name = "localhost"
        self.server_port = port


def listening_inodes(port):
    """从 /proc/net/tcp{,6} 里找出监听该端口的 socket inode（0A = LISTEN）"""
    inodes = set()
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(path, "r") as f:
                next(f, None)
                for line in f:
                    parts = line.split()
                    if len(parts) < 10 or parts[3] != "0A":
                        continue
                    try:
                        if int(parts[1].rsplit(":", 1)[1], 16) != port:
                            continue
                    except (IndexError, ValueError):
                        continue
                    inodes.add(parts[9])
        except (OSError, StopIteration):
            continue
    return inodes


def port_holders(port):
    """谁占着这个端口。路由器上没有 lsof / ss，直接扫 /proc 的 fd 链接。"""
    inodes = listening_inodes(port)
    if not inodes:
        return []
    want = set("socket:[%s]" % i for i in inodes)
    out = []
    try:
        pids = [d for d in os.listdir("/proc") if d.isdigit()]
    except OSError:
        return out
    for pid in pids:
        fddir = "/proc/%s/fd" % pid
        try:
            fds = os.listdir(fddir)
        except OSError:
            continue
        for fd in fds:
            try:
                if os.readlink(os.path.join(fddir, fd)) not in want:
                    continue
            except OSError:
                continue
            try:
                with open("/proc/%s/cmdline" % pid, "rb") as f:
                    cmd = f.read().replace(b"\x00", b" ").decode(
                        "utf-8", "replace").strip()
            except OSError:
                cmd = ""
            out.append((pid, cmd or "?"))
            break
    return out


def bind_server(attempts=3, delay=2):
    """监听失败要说清原因，别只留一行 traceback。"""
    for i in range(attempts):
        try:
            return LanlogHTTPServer((HOST, PORT), Handler)
        except Exception as e:
            busy = isinstance(e, OSError) and e.errno in (errno.EADDRINUSE, 48, 98)
            if i == attempts - 1:
                log("启动失败：无法监听 %s:%d —— %s: %s"
                    % (HOST, PORT, type(e).__name__, e))
                if busy:
                    holders = port_holders(PORT)
                    for pid, cmd in holders:
                        log("    端口 %d 被占用：pid %s  %s" % (PORT, pid, cmd))
                    if not holders:
                        log("    端口 %d 已被占用（查不到占用者，可能属于其它 netns）" % PORT)
                    log("    处理：kill 掉占用进程，或"
                        " uci set lanlog.main.port=<其它端口>"
                        " && uci commit lanlog && /etc/init.d/lanlog restart")
                raise
            log("端口 %d 暂不可用（%s: %s），%d 秒后重试（%d/%d）"
                % (PORT, type(e).__name__, e, delay, i + 1, attempts - 1))
            time.sleep(delay)


def main():
    init_db()
    collector = Collector()
    collector.start()
    httpd = bind_server()
    httpd.daemon_threads = True

    def shutdown(signum, frame):
        log("收到信号 %d，退出" % signum)
        collector.stop()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    log("lanlog %s 已启动 http://%s:%d  (DB=%s)" % (VERSION, HOST, PORT, DB_PATH))
    try:
        httpd.serve_forever()
    finally:
        collector.stop()
        httpd.server_close()
        log("已停止")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except SystemExit:
        raise
    except BaseException:
        log(traceback.format_exc().rstrip())
        log("lanlog 异常退出")
        sys.exit(1)
