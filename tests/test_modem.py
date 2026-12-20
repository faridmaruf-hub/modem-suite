"""Uji pengodean SMS/kontak (tanpa modem)."""

import unittest

from modem_suite.modem import decode_number, decode_ucs2, encode_type, encode_ucs2, password_hash, sms_parts


class TestPengodean(unittest.TestCase):
    def test_ucs2_bolak_balik(self):
        for teks in ("Halo", "Pulsa Rp50.000", "é ü €", "emoji 😀"):
            self.assertEqual(decode_ucs2(encode_ucs2(teks)), teks)

    def test_bukan_hex_dibiarkan(self):
        self.assertEqual(decode_ucs2("OPT MELAWAI"), "OPT MELAWAI")
        self.assertEqual(decode_ucs2("*808#"), "*808#")

    def test_nomor_tidak_dianggap_hex(self):
        # 12 digit = kelipatan 4: dulu terbaca sebagai huruf Mandarin.
        self.assertEqual(decode_number("081234567890"), "081234567890")
        self.assertEqual(decode_number("0812345678907"), "0812345678907")
        self.assertEqual(decode_number("+6281234567890"), "+6281234567890")
        self.assertEqual(decode_number(encode_ucs2("08123")), "08123")
        self.assertEqual(decode_number(encode_ucs2("WhatsApp")), "WhatsApp")
        self.assertEqual(decode_number("WhatsApp"), "WhatsApp")

    def test_jenis_pengodean(self):
        self.assertEqual(encode_type("Halo apa kabar?"), "GSM7_default")
        self.assertEqual(encode_type("Halo 😀"), "UNICODE")

    def test_jumlah_sms(self):
        self.assertEqual(sms_parts("a" * 160), 1)
        self.assertEqual(sms_parts("a" * 161), 2)
        self.assertEqual(sms_parts("é" * 70), 1)

    def test_hash_password(self):
        # Base64(md5_hex("admin"))
        self.assertEqual(password_hash("admin"), "MjEyMzJmMjk3YTU3YTVhNzQzODk0YTBlNGE4MDFmYzM=")


if __name__ == "__main__":
    unittest.main()
