"""Klien API web modem CPE (ZTE ZX297520V3 / Tozed S20) di 192.168.0.1.

Hanya memakai pustaka standar Python. Lihat CLAUDE.md untuk dokumentasi API.
"""
import base64
import hashlib
import http.client
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime

GSM7 = set(
    "000A 000C 000D 0020 0021 0022 0023 0024 0025 0026 0027 0028 0029 002A 002B 002C 002D 002E 002F "
    "0030 0031 0032 0033 0034 0035 0036 0037 0038 0039 003A 003B 003C 003D 003E 003F 0040 0041 0042 "
    "0043 0044 0045 0046 0047 0048 0049 004A 004B 004C 004D 004E 004F 0050 0051 0052 0053 0054 0055 "
    "0056 0057 0058 0059 005A 005B 005C 005D 005E 005F 0061 0062 0063 0064 0065 0066 0067 0068 0069 "
    "006A 006B 006C 006D 006E 006F 0070 0071 0072 0073 0074 0075 0076 0077 0078 0079 007A 007B 007C "
    "007D 007E 00A0 00A1 00A3 00A4 00A5 00A7 00BF 00C4 00C5 00C6 00C7 00C9 00D1 00D6 00D8 00DC 00DF "
    "00E0 00E4 00E5 00E6 00E8 00E9 00EC 00F1 00F2 00F6 00F8 00F9 00FC 0393 0394 0398 039B 039E 03A0 "
    "03A3 03A6 03A8 03A9 20AC".split()
)

# Tag SMS di database modem
TAG_READ, TAG_UNREAD, TAG_SENT, TAG_FAILED, TAG_DRAFT = "0", "1", "2", "3", "4"

# Status panggilan dari AT+CLCC
CALL_STAT = {0: "active", 1: "held", 2: "dialing", 3: "alerting", 4: "incoming", 5: "waiting"}


class ModemError(Exception):
    pass


def password_hash(password: str) -> str:
    """Bentuk password yang dikirim modem saat login: Base64(md5_hex(password))."""
    return base64.b64encode(hashlib.md5(password.encode("utf-8")).hexdigest().encode()).decode()


def encode_ucs2(text: str) -> str:
    """Teks -> heksadesimal UTF-16BE (format MessageBody / nama kontak)."""
    return text.encode("utf-16-be").hex().upper()


def decode_ucs2(hexstr: str) -> str:
    if not hexstr:
        return ""
    clean = re.sub(r"[^0-9A-Fa-f]", "", hexstr)
    if len(clean) % 4 or len(clean) != len(hexstr):
        return hexstr  # bukan hex (mis. nomor/nama pengirim biasa)
    units = [clean[i:i + 4] for i in range(0, len(clean), 4)]
    units = [u for u in units if u.upper() not in ("0009", "0000")]
    try:
        return bytes.fromhex("".join(units)).decode("utf-16-be", errors="replace")
    except ValueError:
        return hexstr


def decode_number(s: str) -> str:
    """Nomor/nama pengirim: kadang hex UCS-2, kadang teks biasa.

    Nomor biasa seperti 081234567890 juga berupa hex yang sah (kelipatan 4), jadi
    deretan angka hanya di-decode bila setiap unitnya berawalan 00 (karakter ASCII).
    """
    if re.fullmatch(r"\+?\d+", s or ""):
        units = [s[i:i + 4] for i in range(0, len(s), 4)]
        if len(s) % 4 or not all(u.startswith("00") for u in units):
            return s
    return decode_ucs2(s)


def encode_type(text: str) -> str:
    for ch in text:
        if "%04X" % ord(ch) not in GSM7:
            return "UNICODE"
    return "GSM7_default"


def sms_parts(text: str) -> int:
    n = len(text.encode("utf-16-le")) // 2
    if encode_type(text) == "UNICODE":
        return 1 if n <= 70 else -(-n // 67)
    ext = sum(1 for c in text if c in "{}[]~\\^€|")
    return 1 if n + ext <= 160 else -(-(n + ext) // 153)


def _sms_time_now() -> str:
    d = datetime.now().astimezone()
    off = int(d.utcoffset().total_seconds() // 3600)
    return d.strftime("%y;%m;%d;%H;%M;%S;") + ("+%d" % off if off >= 0 else "%d" % off)


def _parse_sms_date(s: str) -> str:
    """'25,05,25,08,27,36,+28' -> '2025-05-25 08:27:36'"""
    p = (s or "").replace(";", ",").split(",")
    if len(p) < 6:
        return ""
    try:
        return "20%s-%s-%s %02d:%02d:%02d" % (p[0], p[1], p[2], int(p[3]), int(p[4]), int(p[5]))
    except ValueError:
        return ""


class Modem:
    def __init__(self, host="192.168.0.1", timeout=10):
        self.base = "http://%s" % host
        self.timeout = timeout
        self.username = "admin"
        self.pass_hash = None  # Base64(md5(password)); password asli tidak disimpan
        self._at_lock = threading.Lock()
        self._write_lock = threading.Lock()

    # ---------- HTTP dasar ----------
    def _headers(self):
        return {"Referer": self.base + "/index.html", "X-Requested-With": "XMLHttpRequest"}

    def get(self, cmd, **params):
        q = {"isTest": "false", "cmd": cmd, "_": str(int(time.time() * 1000))}
        if "," in cmd:
            q["multi_data"] = "1"
        q.update({k: str(v) for k, v in params.items()})
        url = self.base + "/reqproc/proc_get?" + urllib.parse.urlencode(q)
        req = urllib.request.Request(url, headers=self._headers())
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            raw = r.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            raise ModemError("Jawaban modem tidak valid (mungkin belum login)")

    def post(self, goform_id, **params):
        data = {"isTest": "false", "goformId": goform_id}
        data.update({k: str(v) for k, v in params.items()})
        body = urllib.parse.urlencode(data).encode()
        h = self._headers()
        h["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        req = urllib.request.Request(self.base + "/reqproc/proc_post", data=body, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read().decode("utf-8", errors="replace").strip()
        except http.client.HTTPException:
            # Beberapa perintah (mis. send_at_tools) dibalas modem dengan HTTP yang cacat
            return {}
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"raw": raw}

    def token(self):
        return self.get("get_token").get("token", "")

    # ---------- Sesi ----------
    def is_logged_in(self):
        return self.get("loginfo").get("loginfo") == "ok"

    def login(self):
        if not self.pass_hash:
            raise ModemError("Password modem belum diatur di Pengaturan")
        res = self.post(
            "LOGIN",
            username=base64.b64encode(self.username.encode()).decode(),
            password=self.pass_hash,
            CSRFToken=self.token(),
        )
        code = str(res.get("result"))
        if code in ("0", "4"):
            return True
        msg = {"1": "Login gagal", "2": "Pengguna lain sedang login", "3": "Password salah",
               "5": "Nama pengguna tidak dikenal"}.get(code, "Login gagal (%s)" % code)
        raise ModemError(msg)

    def ensure_login(self):
        if not self.is_logged_in():
            self.login()

    def status(self):
        d = self.get(
            "network_provider,signalbar,network_type,sms_dev_unread_num,sms_sim_unread_num,"
            "sms_received_flag,ppp_status,modem_main_state,loginfo,lte_rsrp,msisdn"
        )
        unread = int(d.get("sms_dev_unread_num") or 0) + int(d.get("sms_sim_unread_num") or 0)
        return {
            "operator": d.get("network_provider", ""),
            "signal": int(d.get("signalbar") or 0),
            "network": d.get("network_type", ""),
            "internet": d.get("ppp_status") == "ppp_connected",
            "ready": d.get("modem_main_state") == "modem_init_complete",
            "logged_in": d.get("loginfo") == "ok",
            "unread": unread,
            "rsrp": d.get("lte_rsrp", ""),
            "msisdn": d.get("msisdn", ""),
        }

    # ---------- SMS ----------
    def list_sms(self, count=500):
        d = self.get("sms_data_total", page=0, data_per_page=count, mem_store=1, tags=10,
                     order_by="order by id desc")
        out = []
        for m in d.get("messages", []):
            out.append({
                "id": m.get("id"),
                "number": decode_number(m.get("number", "")),
                "text": decode_ucs2(m.get("content", "")),
                "tag": m.get("tag"),
                "time": _parse_sms_date(m.get("date", "")),
            })
        return out

    def _wait_sms_cmd(self, sms_cmd, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            r = self.get("sms_cmd_status_info", sms_cmd=sms_cmd).get("sms_cmd_status_result")
            if r == "3":
                return True
            if r == "2":
                return False
            time.sleep(1)
        return False

    def send_sms(self, number, text):
        number = re.sub(r"[^\d+*#]", "", number)
        if not number or not text:
            raise ModemError("Nomor dan isi pesan wajib diisi")
        with self._write_lock:
            res = self.post("SEND_SMS", notCallback="true", Number=number, sms_time=_sms_time_now(),
                            MessageBody=encode_ucs2(text), ID="-1", encode_type=encode_type(text))
            if res.get("result") != "success":
                raise ModemError("Modem menolak pengiriman SMS")
            time.sleep(1)
            if not self._wait_sms_cmd(4):
                raise ModemError("Pengiriman SMS gagal")
        return True

    def delete_sms(self, ids):
        if not ids:
            return True
        with self._write_lock:
            res = self.post("DELETE_SMS", msg_id=";".join(map(str, ids)) + ";", notCallback="true")
            if res.get("result") != "success":
                raise ModemError("Gagal menghapus SMS")
            return self._wait_sms_cmd(6, timeout=30)

    def mark_read(self, ids):
        if not ids:
            return True
        res = self.post("SET_MSG_READ", msg_id=";".join(map(str, ids)) + ";", tag=0)
        return res.get("result") == "success"

    # ---------- Kontak ----------
    def list_contacts(self, count=1000):
        d = self.get("pbm_data_total", mem_store=2, page=0, data_per_page=count, orderBy="name", isAsc="true")
        out = []
        for c in d.get("pbm_data", []):
            out.append({
                "id": c.get("pbm_id"),
                "location": int(c.get("pbm_location") or 0),  # 0 = SIM, 1 = perangkat
                "name": decode_ucs2(c.get("pbm_name", "")),
                "number": c.get("pbm_number", ""),
                "home": c.get("pbm_anr", ""),
                "office": c.get("pbm_anr1", ""),
                "email": decode_ucs2(c.get("pbm_email", "")),
                "group": c.get("pbm_group", ""),
            })
        out.sort(key=lambda c: c["name"].lower())
        return out

    def contact_capacity(self):
        sim = self.get("pbm_capacity_info", pbm_location="pbm_sim")
        dev = self.get("pbm_capacity_info", pbm_location="pbm_native")
        return {"sim": sim, "device": dev}

    def _wait_pbm(self, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            f = self.get("pbm_write_flag").get("pbm_write_flag")
            if f == "0":
                return True
            if f in ("6", "7", "8", "9", "10", "11", "14"):
                return False
            time.sleep(1)
        return False

    def save_contact(self, name, number, location=1, contact_id=None, home="", office="",
                     email="", group="common", old_location=None):
        """Tambah (contact_id=None) atau ubah kontak. location: 0=SIM, 1=perangkat."""
        if not name.strip() or not number.strip():
            raise ModemError("Nama dan nomor wajib diisi")
        location = int(location)
        same_place = contact_id is not None and (old_location is None or int(old_location) == location)
        index = contact_id if same_place else -1
        p = {"notCallback": "true", "CSRFToken": self.token(), "location": location,
             "name": encode_ucs2(name.strip()), "mobilephone_num": number.strip()}
        if location == 1:
            p.update(add_index_pc=index, homephone_num=home, officephone_num=office,
                     email=encode_ucs2(email), groupchoose=group or "common")
        else:
            p["edit_index"] = index
        if contact_id is not None and not same_place:
            p["delId"] = contact_id
        with self._write_lock:
            res = self.post("PBM_CONTACT_ADD", **p)
            if res.get("result") != "success":
                raise ModemError("Modem menolak penyimpanan kontak")
            if not self._wait_pbm():
                raise ModemError("Penyimpanan kontak gagal (memori penuh?)")
        return True

    def delete_contacts(self, ids):
        with self._write_lock:
            res = self.post("PBM_CONTACT_DEL", notCallback="true", del_option="delete_num",
                            delete_id=",".join(map(str, ids)))
            if res.get("result") != "success":
                raise ModemError("Gagal menghapus kontak")
            return self._wait_pbm()

    # ---------- USSD (cek pulsa/kuota, mis. *808#) ----------
    USSD_ERRORS = {"1": "Tidak ada layanan", "2": "Sesi diakhiri jaringan", "3": "Waktu habis", "4": "Waktu habis",
                   "unknown": "Waktu habis", "10": "Coba lagi", "41": "Operasi tidak didukung",
                   "99": "USSD tidak didukung"}

    def _ussd(self, operator, field=None, code=None, timeout=40):
        p = {"USSD_operator": operator, "notCallback": "true"}
        if field:
            p[field] = code
        with self._at_lock:
            res = self.post("USSD_PROCESS", **p)
            if res and res.get("result") != "success":
                raise ModemError("Modem menolak permintaan USSD")
            end = time.time() + timeout
            while time.time() < end:
                time.sleep(1)
                flag = str(self.get("ussd_write_flag").get("ussd_write_flag"))
                if flag == "15":
                    continue
                if flag == "16":
                    d = self.get("ussd_data_info")
                    return {"text": decode_ucs2(d.get("ussd_data", "")),
                            # ussd_action 1 = jaringan menunggu balasan (menu)
                            "needs_reply": str(d.get("ussd_action")) == "1"}
                if flag in self.USSD_ERRORS:
                    raise ModemError("USSD: " + self.USSD_ERRORS[flag])
            raise ModemError("USSD: waktu habis")

    def ussd_send(self, code):
        code = code.strip()
        if not re.fullmatch(r"[*#0-9]{2,40}", code):
            raise ModemError("Kode USSD tidak valid (contoh: *808#)")
        return self._ussd("ussd_send", "USSD_send_number", code)

    def ussd_reply(self, text):
        text = text.strip()
        if not text:
            raise ModemError("Balasan kosong")
        return self._ussd("ussd_reply", "USSD_reply_number", text)

    def ussd_cancel(self):
        self.post("USSD_PROCESS", USSD_operator="ussd_cancel")
        return True

    # ---------- Perintah AT & panggilan ----------
    def at(self, command, wait=0.9, tries=4):
        """Kirim perintah AT lewat fitur 'Send AT' web UI dan kembalikan teks jawabannya."""
        with self._at_lock:
            self.post("send_at_tools", url=command)
            text = ""
            for _ in range(tries):
                time.sleep(wait)
                req = urllib.request.Request(self.base + "/data/send_at.html?_=%d" % time.time(),
                                             headers=self._headers())
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    text = r.read().decode("utf-8", errors="replace")
                if re.search(r"\b(OK|ERROR)\b", text):
                    break
            return text.strip()

    def calls(self):
        """Daftar panggilan aktif/berdering dari AT+CLCC."""
        out = []
        for m in re.finditer(r'\+CLCC:\s*(\d+),(\d+),(\d+),(\d+),(\d+)(?:,"([^"]*)",(\d+))?',
                             self.at("AT+CLCC")):
            out.append({
                "id": int(m.group(1)),
                "incoming": m.group(2) == "1",
                "state": CALL_STAT.get(int(m.group(3)), "unknown"),
                "number": m.group(6) or "",
            })
        return out

    def hangup(self):
        return self.at("AT+CHUP")

    def answer(self):
        return self.at("ATA")
