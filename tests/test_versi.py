"""Versi di dialog Tentang (modem_suite.__version__) harus sama dengan versi installer."""

import json
import re
import unittest
from pathlib import Path

from modem_suite import __version__

ROOT = Path(__file__).resolve().parent.parent
DESKTOP = ROOT / "desktop"


class TestVersi(unittest.TestCase):
    def test_versi_sama_dengan_installer(self):
        tauri = json.loads((DESKTOP / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
        paket = json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))
        cargo = re.search(r'^version = "([^"]+)"', (DESKTOP / "src-tauri" / "Cargo.toml")
                          .read_text(encoding="utf-8"), re.M).group(1)
        self.assertEqual({tauri["version"], paket["version"], cargo}, {__version__})


if __name__ == "__main__":
    unittest.main()
