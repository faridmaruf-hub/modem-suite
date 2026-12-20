"""Jalankan server Modem Suite (pemantau modem + antarmuka di 127.0.0.1).

  python run.py                  server di port 8765 (atau MODEM_SUITE_PORT)
  python run.py --port 8790      port lain (aplikasi desktop memakai 8790)

Untuk pemakaian sehari-hari dari folder kode, pakai ModemSuite.pyw (tanpa jendela console).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser(description="Server Modem Suite")
    ap.add_argument("--port", type=int, default=None)
    args = ap.parse_args()
    if args.port:
        os.environ["MODEM_SUITE_PORT"] = str(args.port)
    from modem_suite.server import serve
    serve(args.port)


if __name__ == "__main__":
    main()
