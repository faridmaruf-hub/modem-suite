"""Modem Suite - server lokal + pemantau latar belakang.

Menjalankan:
  * HTTP server di 127.0.0.1 (hanya bisa diakses dari komputer ini) untuk antarmuka aplikasi
  * thread pemantau: status modem, SMS baru, panggilan masuk (AT+CLCC)
  * notifikasi Windows untuk SMS baru, panggilan masuk, dan panggilan tak terjawab
"""
import json
import mimetypes
import os
import sqlite3
import subprocess
import socket
import sys
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import re
import urllib.request

from . import __version__
from .modem import Modem, ModemError, password_hash, sms_parts, TAG_UNREAD

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(APP_DIR)
UI_DIR = os.path.join(APP_DIR, "web")
# Aplikasi desktop mengisi MODEM_SUITE_DATA (%LOCALAPPDATA%\Modem Suite\data); saat
# dijalankan langsung dari folder kode, data ada di <repo>/data.
DATA_DIR = os.environ.get("MODEM_SUITE_DATA") or os.path.join(REPO_DIR, "data")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
DB_PATH = os.path.join(DATA_DIR, "suite.db")
PORT = int(os.environ.get("MODEM_SUITE_PORT") or 8765)
# Diisi aplikasi desktop: exe-nya (untuk membuka jendela dari ikon taskbar dan autostart)
# dan alamat layar pembuka (tombol "Perbarui sekarang" di dialog Tentang kembali ke sana).
DESKTOP_EXE = os.environ.get("MODEM_SUITE_EXE", "")
LAYAR_PEMBUKA = os.environ.get("MODEM_SUITE_LAYAR_PEMBUKA", "")
REPO_GH = "faridmaruf-hub/modem-suite"
HALAMAN_RILIS = "https://github.com/%s/releases/latest" % REPO_GH
# Sama dengan endpoint pembaru aplikasi desktop (tauri.conf.json); bisa diganti untuk uji.
PEMBARUAN_URL = os.environ.get("MODEM_SUITE_PEMBARUAN_URL",
                               "https://github.com/%s/releases/latest/download/latest.json" % REPO_GH)

os.makedirs(DATA_DIR, exist_ok=True)

DEFAULT_CONFIG = {
    "host": "192.168.0.1",
    "username": "admin",
    "pass_hash": "",
    "call_poll_seconds": 2,
    "sms_poll_seconds": 5,
    "notify": True,
}


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


# ---------------- konfigurasi ----------------
def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


# ---------------- database lokal (log panggilan) ----------------
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


with db() as _c:
    _c.execute("""CREATE TABLE IF NOT EXISTS calls(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        number TEXT, direction TEXT, status TEXT,
        started TEXT, answered TEXT, ended TEXT, duration INTEGER DEFAULT 0, seen INTEGER DEFAULT 0)""")


# ---------------- notifikasi Windows ----------------
def notify(title, body):
    if not CONFIG.get("notify", True) or sys.platform != "win32":
        return

    def esc(s):
        return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace("'", "''"))

    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument;"
        "$x.LoadXml('<toast><visual><binding template=\"ToastGeneric\"><text>%s</text><text>%s</text></binding></visual></toast>');"
        "$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show("
        "[Windows.UI.Notifications.ToastNotification]::new($x))" % (esc(title), esc(body))
    )
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as e:
        log("notifikasi gagal:", e)


# ---------------- keadaan aplikasi ----------------
CONFIG = load_config()
MODEM = Modem(CONFIG["host"])
MODEM.username = CONFIG["username"]
MODEM.pass_hash = CONFIG["pass_hash"] or None

STATE = {
    "status": {},
    "error": "",
    "active_calls": [],
    "events": [],  # [{seq, type, ...}]
    "seq": 0,
    "contacts_by_number": {},
}
STATE_LOCK = threading.Lock()


def push_event(kind, **data):
    with STATE_LOCK:
        STATE["seq"] += 1
        STATE["events"].append(dict(seq=STATE["seq"], type=kind, at=time.time(), **data))
        STATE["events"] = STATE["events"][-50:]


def norm_number(n):
    d = "".join(ch for ch in (n or "") if ch.isdigit())
    if d.startswith("62"):
        d = "0" + d[2:]
    return d


def contact_name(number):
    return STATE["contacts_by_number"].get(norm_number(number)) or ""


def refresh_contacts():
    try:
        cs = MODEM.list_contacts()
        STATE["contacts_by_number"] = {norm_number(c["number"]): c["name"] for c in cs if c["number"]}
        return cs
    except Exception as e:
        log("kontak:", e)
        return []


def who(number):
    name = contact_name(number)
    return "%s (%s)" % (name, number) if name else (number or "Nomor tidak dikenal")


# ---------------- pemantau ----------------
class Watcher(threading.Thread):
    daemon = True

    def __init__(self):
        super().__init__(name="watcher")
        self.known_unread = None
        self.calls = {}  # id -> {row_id, number, incoming, answered_at}
        self.last_sms = 0
        self.last_contacts = 0

    def run(self):
        while True:
            try:
                self.tick()
                STATE["error"] = ""
            except ModemError as e:
                STATE["error"] = str(e)
            except Exception as e:
                STATE["error"] = "Modem tidak terjangkau: %s" % e
                log("watcher:", repr(e))
            time.sleep(max(1, float(CONFIG.get("call_poll_seconds", 2))))

    def tick(self):
        st = MODEM.status()
        if not st["logged_in"] and MODEM.pass_hash:
            MODEM.login()
            st["logged_in"] = True
        if STATE.get("unread") is not None:
            st["unread"] = STATE["unread"]
        STATE["status"] = st
        TRAY.update()
        if not st["logged_in"]:
            raise ModemError("Belum login ke modem. Isi password di Pengaturan.")

        now = time.time()
        if now - self.last_contacts > 300:
            refresh_contacts()
            self.last_contacts = now
        if now - self.last_sms >= float(CONFIG.get("sms_poll_seconds", 5)):
            self.check_sms()
            self.last_sms = now
        self.check_calls()

    def check_sms(self):
        msgs = MODEM.list_sms()
        unread = {m["id"]: m for m in msgs if m["tag"] == TAG_UNREAD}
        # Penghitung bawaan modem (sms_dev_unread_num) sering kosong; hitung sendiri
        STATE["unread"] = len(unread)
        if self.known_unread is None:
            self.known_unread = set(unread)
            return
        new = [m for i, m in unread.items() if i not in self.known_unread]
        self.known_unread = set(unread)
        for m in sorted(new, key=lambda x: int(x["id"])):
            log("SMS baru dari", m["number"])
            push_event("sms", number=m["number"], name=contact_name(m["number"]), text=m["text"][:200], id=m["id"])
            notify("SMS dari " + who(m["number"]), m["text"][:200])

    def check_calls(self):
        current = MODEM.calls()
        STATE["active_calls"] = [dict(c, name=contact_name(c["number"])) for c in current]
        seen_ids = set()
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for c in current:
            seen_ids.add(c["id"])
            rec = self.calls.get(c["id"])
            if rec is None:
                direction = "masuk" if c["incoming"] else "keluar"
                with db() as con:
                    cur = con.execute("INSERT INTO calls(number,direction,status,started) VALUES(?,?,?,?)",
                                      (c["number"], direction, "berdering" if c["incoming"] else "memanggil", stamp))
                    row_id = cur.lastrowid
                rec = self.calls[c["id"]] = {"row": row_id, "number": c["number"], "incoming": c["incoming"],
                                             "answered": None}
                if c["incoming"]:
                    log("Panggilan masuk dari", c["number"])
                    push_event("call_incoming", number=c["number"], name=contact_name(c["number"]))
                    notify("Panggilan masuk", who(c["number"]))
            if c["state"] == "active" and rec["answered"] is None:
                rec["answered"] = time.time()
                with db() as con:
                    con.execute("UPDATE calls SET status='tersambung', answered=? WHERE id=?", (stamp, rec["row"]))
        for cid in [k for k in self.calls if k not in seen_ids]:
            rec = self.calls.pop(cid)
            if rec["answered"]:
                status, dur = ("diterima" if rec["incoming"] else "keluar"), int(time.time() - rec["answered"])
            else:
                status, dur = ("tak terjawab" if rec["incoming"] else "tidak tersambung"), 0
            with db() as con:
                con.execute("UPDATE calls SET status=?, ended=?, duration=? WHERE id=?",
                            (status, stamp, dur, rec["row"]))
            push_event("call_ended", number=rec["number"], name=contact_name(rec["number"]), status=status)
            if status == "tak terjawab":
                notify("Panggilan tak terjawab", who(rec["number"]))


# ---------------- HTTP ----------------
class Handler(BaseHTTPRequestHandler):
    server_version = "ModemSuite/1.0"

    def log_message(self, *a):
        pass

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            return self.api("GET", u.path[5:], {k: v[0] for k, v in parse_qs(u.query).items()})
        path = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
        full = os.path.normpath(os.path.join(UI_DIR, path))
        if not full.startswith(UI_DIR) or not os.path.isfile(full):
            return self._send(404, {"error": "not found"})
        with open(full, "rb") as f:
            self._send(200, f.read(), mimetypes.guess_type(full)[0] or "application/octet-stream")

    def do_POST(self):
        # Header khusus wajib: halaman web lain tidak bisa mengirimnya tanpa izin CORS (yang tidak kita beri)
        if not self._host_ok() or self.headers.get("X-Suite") != "1":
            return self._send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._send(404, {"error": "not found"})
        try:
            body = self._json_body()
        except ValueError:
            return self._send(400, {"error": "JSON tidak valid"})
        return self.api("POST", u.path[5:], body)

    def api(self, method, name, p):
        try:
            fn = ROUTES.get((method, name))
            if not fn:
                return self._send(404, {"error": "tidak ada endpoint " + name})
            res = fn(p)
            if isinstance(res, tuple):  # (bytes, content-type, nama file) -> unduhan
                data, ctype, fname = res
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % fname)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            self._send(200, res)
        except ModemError as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"error": "Kesalahan: %s" % e})


def api_state(p):
    since = int(p.get("since", 0))
    with STATE_LOCK:
        events = [e for e in STATE["events"] if e["seq"] > since]
        seq = STATE["seq"]
    missed = missed_count()
    return {"status": STATE["status"], "error": STATE["error"], "calls": STATE["active_calls"],
            "events": events, "seq": seq, "missed": missed, "configured": bool(MODEM.pass_hash)}


def api_sms(p):
    msgs = MODEM.list_sms()
    for m in msgs:
        m["name"] = contact_name(m["number"])
    return {"messages": msgs}


def api_sms_send(p):
    MODEM.send_sms(p.get("number", ""), p.get("text", ""))
    return {"ok": True}


def api_sms_delete(p):
    MODEM.delete_sms(p.get("ids", []))
    return {"ok": True}


def api_sms_read(p):
    ids = p.get("ids", [])
    MODEM.mark_read(ids)
    if WATCHER.known_unread is not None:
        WATCHER.known_unread -= set(ids)
        STATE["unread"] = len(WATCHER.known_unread)
        if STATE["status"]:
            STATE["status"]["unread"] = STATE["unread"]
    return {"ok": True}


def api_sms_count(p):
    return {"parts": sms_parts(p.get("text", ""))}


def api_contacts(p):
    return {"contacts": refresh_contacts()}


def api_contact_save(p):
    MODEM.save_contact(p.get("name", ""), p.get("number", ""), int(p.get("location", 1)),
                       p.get("id") or None, p.get("home", ""), p.get("office", ""), p.get("email", ""),
                       p.get("group") or "common", p.get("old_location"))
    refresh_contacts()
    return {"ok": True}


def api_contact_delete(p):
    MODEM.delete_contacts(p.get("ids", []))
    refresh_contacts()
    return {"ok": True}


def api_calls(p):
    with db() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM calls ORDER BY id DESC LIMIT 500")]
        con.execute("UPDATE calls SET seen=1 WHERE seen=0")
    for r in rows:
        r["name"] = contact_name(r["number"])
    return {"calls": rows}


def api_calls_clear(p):
    with db() as con:
        con.execute("DELETE FROM calls")
    return {"ok": True}


def api_call_hangup(p):
    return {"result": MODEM.hangup()}


def api_call_answer(p):
    return {"result": MODEM.answer()}


def api_settings(p):
    return {k: CONFIG.get(k) for k in ("host", "username", "call_poll_seconds", "sms_poll_seconds", "notify")} | {
        "has_password": bool(CONFIG.get("pass_hash")), "autostart": autostart_aktif()}


def api_settings_save(p):
    for k in ("host", "username"):
        if p.get(k):
            CONFIG[k] = str(p[k]).strip()
    for k in ("call_poll_seconds", "sms_poll_seconds"):
        if p.get(k):
            CONFIG[k] = max(1, float(p[k]))
    if "notify" in p:
        CONFIG["notify"] = bool(p["notify"])
    if "autostart" in p and sys.platform == "win32":
        set_autostart(bool(p["autostart"]))
    MODEM.base = "http://%s" % CONFIG["host"]
    MODEM.username = CONFIG["username"]
    if p.get("password"):
        old = MODEM.pass_hash
        MODEM.pass_hash = password_hash(p["password"])
        try:
            MODEM.login()
        except ModemError:
            MODEM.pass_hash = old
            raise
        CONFIG["pass_hash"] = MODEM.pass_hash
    save_config(CONFIG)
    return {"ok": True}


def api_at(p):
    cmd = (p.get("command") or "").strip()
    if not cmd.upper().startswith("AT"):
        raise ModemError("Perintah harus diawali AT")
    return {"result": MODEM.at(cmd)}


def api_notify_test(p):
    notify("Modem Suite", "Notifikasi berfungsi.")
    return {"ok": True}


def api_ussd_send(p):
    return MODEM.ussd_send(p.get("code", ""))


def api_ussd_reply(p):
    return MODEM.ussd_reply(p.get("text", ""))


def api_ussd_cancel(p):
    MODEM.ussd_cancel()
    return {"ok": True}


# ---------------- ekspor ----------------
SMS_STATUS = {"0": "masuk (dibaca)", "1": "masuk (belum dibaca)", "2": "terkirim", "3": "gagal kirim", "4": "draf"}


def export_rows(kind):
    if kind == "sms":
        head = ["Waktu", "Nomor", "Nama kontak", "Status", "Isi pesan"]
        rows = [[m["time"], m["number"], contact_name(m["number"]), SMS_STATUS.get(m["tag"], m["tag"]), m["text"]]
                for m in MODEM.list_sms()]
    elif kind == "calls":
        head = ["Mulai", "Nomor", "Nama kontak", "Arah", "Status", "Diangkat", "Selesai", "Durasi (detik)"]
        with db() as con:
            rows = [[r["started"], r["number"], contact_name(r["number"]), r["direction"], r["status"],
                     r["answered"] or "", r["ended"] or "", r["duration"]]
                    for r in con.execute("SELECT * FROM calls ORDER BY id DESC")]
    else:
        head = ["Nama", "Nomor ponsel", "Telepon rumah", "Telepon kantor", "Email", "Lokasi"]
        rows = [[c["name"], c["number"], c["home"], c["office"], c["email"], "SIM" if c["location"] == 0 else "Modem"]
                for c in refresh_contacts()]
    return head, rows


EXPORT_TITLES = {"sms": "SMS", "calls": "Panggilan", "contacts": "Kontak"}


def _export_csv(kind):
    import csv, io
    head, rows = export_rows(kind)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")  # ';' agar langsung terbaca Excel berbahasa Indonesia
    w.writerow(head)
    w.writerows(rows)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return (("\ufeff" + buf.getvalue()).encode("utf-8"), "text/csv; charset=utf-8",
            "modem-%s-%s.csv" % (kind, stamp))


def api_export_xlsx(p):
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = Workbook()
    wb.remove(wb.active)
    widths = {"sms": [19, 16, 20, 18, 80], "calls": [19, 16, 20, 8, 16, 19, 19, 14], "contacts": [28, 18, 16, 16, 28, 8]}
    for kind in ("sms", "calls", "contacts"):
        head, rows = export_rows(kind)
        ws = wb.create_sheet(EXPORT_TITLES[kind])
        ws.append(head)
        for r in rows:
            ws.append(r)
        for i, cell in enumerate(ws[1]):
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F6FB2")
            ws.column_dimensions[cell.column_letter].width = widths[kind][i]
        if kind == "sms":
            for row in ws.iter_rows(min_row=2, min_col=5, max_col=5):
                row[0].alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return (buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "modem-ekspor-%s.xlsx" % datetime.now().strftime("%Y%m%d-%H%M"))


# ---------------- Tentang & pembaruan ----------------
def api_tentang(p):
    return {"version": __version__, "desktop": bool(DESKTOP_EXE)}


_PEMBARUAN = {"t": 0.0, "data": None}


def _versi(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def api_pembaruan(p):
    """Apakah ada versi baru di rilis GitHub? Hanya membaca latest.json (tanpa data apa pun
    dari komputer ini). Hasil disimpan sejam agar pengecekan berkala tidak membebani."""
    paksa = str(p.get("paksa", "")).lower() in ("1", "true")
    if paksa or time.time() - _PEMBARUAN["t"] > 3600 or _PEMBARUAN["data"] is None:
        try:
            req = urllib.request.Request(PEMBARUAN_URL, headers={"User-Agent": "Modem-Suite"})
            with urllib.request.urlopen(req, timeout=6) as r:
                rilis = json.loads(r.read())
            _PEMBARUAN["data"] = {"terbaru": str(rilis["version"]), "catatan": rilis.get("notes", "")}
            _PEMBARUAN["t"] = time.time()
        except Exception:  # noqa: BLE001
            return {"sekarang": __version__, "ada": False,
                    "galat": "Tidak bisa menghubungi server pembaruan. Periksa sambungan internet."}
    d = _PEMBARUAN["data"]
    ada = _versi(d["terbaru"]) > _versi(__version__)
    return {"sekarang": __version__, "terbaru": d["terbaru"], "ada": ada,
            "catatan": d["catatan"] if ada else "",
            "perbarui_url": ("%s?perbarui=1" % LAYAR_PEMBUKA) if ada and LAYAR_PEMBUKA else None,
            "halaman": HALAMAN_RILIS}


# ---------------- autostart (HKCU\...\Run) ----------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Modem Suite"


def _autostart_cmd():
    if DESKTOP_EXE:
        return '"%s" --service' % DESKTOP_EXE
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return '"%s" "%s" --service' % (pyw, os.path.join(REPO_DIR, "ModemSuite.pyw"))


def autostart_aktif():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, _autostart_cmd())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass


ROUTES = {
    ("GET", "tentang"): api_tentang,
    ("GET", "pembaruan"): api_pembaruan,
    ("POST", "ussd/send"): api_ussd_send,
    ("POST", "ussd/reply"): api_ussd_reply,
    ("POST", "ussd/cancel"): api_ussd_cancel,
    ("GET", "export/sms.csv"): lambda p: _export_csv("sms"),
    ("GET", "export/calls.csv"): lambda p: _export_csv("calls"),
    ("GET", "export/contacts.csv"): lambda p: _export_csv("contacts"),
    ("GET", "export/all.xlsx"): api_export_xlsx,
    ("GET", "state"): api_state,
    ("GET", "sms"): api_sms,
    ("POST", "sms/send"): api_sms_send,
    ("POST", "sms/delete"): api_sms_delete,
    ("POST", "sms/read"): api_sms_read,
    ("POST", "sms/count"): api_sms_count,
    ("GET", "contacts"): api_contacts,
    ("POST", "contacts/save"): api_contact_save,
    ("POST", "contacts/delete"): api_contact_delete,
    ("GET", "calls"): api_calls,
    ("POST", "calls/clear"): api_calls_clear,
    ("POST", "call/hangup"): api_call_hangup,
    ("POST", "call/answer"): api_call_answer,
    ("GET", "settings"): api_settings,
    ("POST", "settings"): api_settings_save,
    ("POST", "at"): api_at,
    ("POST", "notify/test"): api_notify_test,
}

# ---------------- jendela aplikasi & ikon taskbar ----------------
def open_app(view=""):
    if DESKTOP_EXE and os.path.exists(DESKTOP_EXE):
        # Aplikasi desktop: satu instans; peluncuran kedua memunculkan jendela yang ada.
        subprocess.Popen([DESKTOP_EXE, "--buka", view or "home"])
        return
    url = "http://127.0.0.1:%d/%s" % (PORT, ("#" + view) if view else "")
    for b in (os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
              os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
              os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe")):
        if os.path.exists(b):
            subprocess.Popen([b, "--app=" + url, "--window-size=1180,780"])
            return
    import webbrowser
    webbrowser.open(url)


class Tray:
    """Ikon di pojok taskbar (system tray). Tanpa pystray, aplikasi tetap jalan tanpa ikon."""

    def __init__(self):
        self.icon = None
        self.badge = None
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            log("pystray/Pillow tidak ada: ikon taskbar dinonaktifkan")
            return
        self.pystray, self.Image, self.ImageDraw = pystray, Image, ImageDraw
        M = pystray.MenuItem
        self.icon = pystray.Icon("ModemSuite", self._image(False), "Modem Suite", pystray.Menu(
            M("Buka Modem Suite", lambda: open_app(), default=True),
            M(lambda i: "Pesan (%d belum dibaca)" % STATE["status"].get("unread", 0), lambda: open_app("messages")),
            M("Tulis SMS baru", lambda: open_app("compose")),
            M(lambda i: "Panggilan (%d tak terjawab)" % missed_count(), lambda: open_app("calls")),
            M("Kontak", lambda: open_app("contacts")),
            M("Cek pulsa && kuota", lambda: open_app("ussd")),
            pystray.Menu.SEPARATOR,
            M("Keluar (hentikan pemantauan)", self._quit),
        ))

    def _image(self, badge):
        img = self.Image.open(os.path.join(UI_DIR, "ikon.png")).convert("RGBA").resize((64, 64), self.Image.LANCZOS)
        if badge:
            d = self.ImageDraw.Draw(img)
            d.ellipse((38, 0, 63, 25), fill=(208, 65, 47, 255), outline=(255, 255, 255, 255), width=3)
        return img

    def update(self):
        if not self.icon:
            return
        st = STATE["status"]
        unread, missed = st.get("unread", 0), missed_count()
        badge = bool(unread or missed)
        if badge != self.badge:
            self.badge = badge
            self.icon.icon = self._image(badge)
        parts = ["Modem Suite", st.get("operator") or "", "%d SMS belum dibaca" % unread]
        if missed:
            parts.append("%d tak terjawab" % missed)
        if STATE["error"]:
            parts.append("Masalah: " + STATE["error"])
        self.icon.title = " · ".join(p for p in parts if p)[:127]
        self.icon.update_menu()

    def _quit(self):
        log("Dihentikan dari ikon taskbar")
        try:
            os.remove(os.path.join(DATA_DIR, "server.pid"))
        except OSError:
            pass
        self.icon.stop()
        os._exit(0)


def missed_count():
    with db() as con:
        return con.execute("SELECT COUNT(*) FROM calls WHERE status='tak terjawab' AND seen=0").fetchone()[0]


WATCHER = Watcher()
TRAY = Tray()


class ServerTunggal(ThreadingHTTPServer):
    """Port hanya boleh dipakai satu server.

    Bawaan HTTPServer menyalakan SO_REUSEADDR; di Windows itu membuat server kedua tetap
    berhasil bind ke port yang sama, sehingga muncul dua ikon taskbar dan dua pemantau.
    """
    allow_reuse_address = False

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(port=None):
    global PORT
    PORT = port or PORT
    try:
        httpd = ServerTunggal(("127.0.0.1", PORT), Handler)
    except OSError:
        log("Port %d sudah dipakai (Modem Suite sudah berjalan); keluar." % PORT)
        if TRAY.icon:
            try:
                TRAY.icon.stop()
            except Exception:
                pass
        sys.exit(0)
    with open(os.path.join(DATA_DIR, "server.pid"), "w") as f:
        f.write(str(os.getpid()))
    WATCHER.start()
    log("Modem Suite %s berjalan di http://127.0.0.1:%d" % (__version__, PORT))
    if TRAY.icon:
        threading.Thread(target=httpd.serve_forever, daemon=True, name="http").start()
        TRAY.icon.run()
    else:
        httpd.serve_forever()
