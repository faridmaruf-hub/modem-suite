"""Peluncur Modem Suite untuk dijalankan langsung dari folder kode (pengembangan): nyalakan layanan latar belakang bila belum jalan, lalu buka jendela aplikasi.

  ModemSuite.pyw            -> buka aplikasi
  ModemSuite.pyw --service  -> hanya nyalakan layanan (untuk autostart Windows)
  ModemSuite.pyw --stop     -> hentikan layanan
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PORT = 8765
URL = "http://127.0.0.1:%d/" % PORT
PID_FILE = os.path.join(APP_DIR, "data", "server.pid")


def running():
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
            return True
    except OSError:
        return False


def start_service():
    if running():
        return True
    os.makedirs(os.path.join(APP_DIR, "data"), exist_ok=True)
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-10] + "pythonw.exe"
    logf = open(os.path.join(APP_DIR, "data", "server.log"), "a", encoding="utf-8")
    p = subprocess.Popen([exe, os.path.join(APP_DIR, "run.py")], cwd=APP_DIR, stdout=logf, stderr=logf,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with open(PID_FILE, "w") as f:
        f.write(str(p.pid))
    for _ in range(50):
        if running():
            return True
        time.sleep(0.2)
    return False


def stop_service():
    if os.path.exists(PID_FILE):
        pid = open(PID_FILE).read().strip()
        subprocess.call(["taskkill", "/PID", pid, "/F"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        os.remove(PID_FILE)


def open_window():
    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
    ]
    for b in candidates:
        if os.path.exists(b):
            subprocess.Popen([b, "--app=" + URL, "--window-size=1180,780"])
            return
    import webbrowser
    webbrowser.open(URL)


if __name__ == "__main__":
    if "--stop" in sys.argv:
        stop_service()
    elif start_service() and "--service" not in sys.argv:
        open_window()
