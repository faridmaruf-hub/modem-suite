# CLAUDE.md: Modem Suite

Aplikasi Windows untuk SMS, kontak, panggilan, dan pulsa dari kartu SIM di modem 4G, gaya
PC suite ponsel lama (permintaan pemilik). Nama: **Modem Suite** (ditetapkan pemilik
2026-12-19). Repo yang direncanakan: `faridmaruf-hub/modem-suite` (publik, MIT; BELUM dibuat,
menunggu persetujuan pemilik). Bahasa UI, dokumen, komentar kode: **Indonesia**.

Konvensi installer, pembaruan otomatis, dan dialog Tentang mengikuti **Si Latat**
(`..\Penulis Notula`, lihat docs/APLIKASI-DESKTOP.md di sana dan di sini). Kredit pembuat
(wajib): Farid Ma'ruf | faridmaruf.com | https://github.com/faridmaruf-hub, di dialog **Tentang**
(tombol ⓘ kanan atas) dan metadata installer. Layar pembuka: "© Farid Ma'ruf". "Untuk" =
Universitas Muhammadiyah Banjarmasin (umbjm.ac.id) — UMBJM secara umum, keputusan pemilik.
"Hak" = lisensi MIT. Kunci rahasia tanda tangan hanya dipegang pemilik
(`%USERPROFILE%\.tauri\modem-suite.key`); jangan pernah meminta atau menyimpannya/kata sandinya.

## Tujuan
Aplikasi Windows yang menjadi "versi aplikasi" dari web UI modem di http://192.168.0.1/:
- SMS: baca & kirim (juga hapus, tandai sudah dibaca)
- Kontak (phonebook): baca & tulis
- Panggilan masuk: tangkap/deteksi (lihat bagian "Panggilan")

## Perangkat (hasil investigasi 2026-12-19)
- CPE 4G "S20", firmware `CPE_S20_new_RR_B-B01P01_20200921`, hardware `7520V3SCSDKV2.01.01.02P16U04`
  (chipset ZTE ZX297520V3, web UI vendor Tozed, server `Demo-Webs`), DEVICE="ufi"
- Operator: XL Axiata. `need_support_sms=yes`, `need_support_pb=yes`, `hide_at_send=no`
- telnet/ssh/adb dinonaktifkan (bisa diaktifkan via goformId `TZ_CMD_SECURE_LOGIN`, butuh hak akses tinggi)

## API modem
- GET  `/reqproc/proc_get?isTest=false&cmd=a,b,c&multi_data=1`  → JSON
- POST `/reqproc/proc_post` (form-urlencoded) dengan `isTest=false&goformId=...` → `{"result":"success"}`
- Sesi berbasis IP klien (tanpa cookie); cek dengan `cmd=loginfo` → `"ok"` bila sudah login.

### Login
1. `cmd=get_token` → `{token}` (CSRFToken)
2. POST `goformId=LOGIN`, `username=Base64(user)`, `password=Base64(md5_hex(password))`, `CSRFToken=token`
   - result `0`/`4` = sukses; `1` gagal, `2` user duplikat, `3` password salah, `5` user tidak ada
   - Maks 5 percobaan, lalu terkunci (`psw_fail_num_str`, `login_lock_time`)
3. `goformId=LOGOUT`

### SMS
- Baca: `cmd=sms_data_total&page=0&data_per_page=N&mem_store=1&tags=10&order_by=order by id desc`
  → `messages[]`: `id, number, content, tag ("1"=baru/belum dibaca), date "yy,MM,dd,hh,mm,ss,+tz", draft_group_id`
  - `content` (dan kadang `number`) dikodekan UCS-2 hex (4 digit hex per karakter, mis. `0050`=P)
- Kirim: POST `goformId=SEND_SMS`, `Number`, `sms_time` (format getCurrentTimeString di util.js),
  `MessageBody` (UCS-2 hex), `ID=-1`, `encode_type` (`GSM7_default` / `UNICODE`, lihat getEncodeType di util.js)
  - lalu polling `cmd=sms_cmd_status_info&sms_cmd=4` sampai `sms_cmd_status_result` = 3 (sukses)
- Hapus: `goformId=DELETE_SMS`, `msg_id="1;2;3;"`
- Tandai dibaca: `goformId=SET_MSG_READ`, `msg_id="1;2;"`, `tag=0`
- Simpan draft: `goformId=SAVE_SMS`
- Flag SMS baru: `cmd=sms_received_flag`; kapasitas: `sms_capacity_info`

### Kontak (phonebook)
- Baca: `cmd=pbm_data_total&mem_store=2&page=0&data_per_page=N&orderBy=name&isAsc=true`
  (`mem_store`≠2 → `cmd=pbm_data_info`) → `pbm_data[]`: `pbm_id, pbm_location (0=SIM,1=device), pbm_name (UCS-2 hex), pbm_number, pbm_email, pbm_group, pbm_anr, pbm_anr1`
- Tambah/ubah: POST `goformId=PBM_CONTACT_ADD`, `location`, `name` (encodeMessage), `mobilephone_num`,
  `CSRFToken`; untuk location=1: `add_index_pc`, `homephone_num`, `officephone_num`, `email`, `groupchoose`;
  untuk SIM: `edit_index`. Lalu polling `pbm_write_flag`.
- Hapus: `goformId=PBM_CONTACT_DEL`, `del_option=delete_num`, `delete_id="1,2"`
- Kapasitas: `cmd=pbm_capacity_info&pbm_location=pbm_sim|pbm_native`; siap: `pbm_init_flag`

### Panggilan
- Web UI TIDAK punya log panggilan.
- Ada fitur kirim perintah AT: POST `goformId=send_at_tools`, `url=<perintah AT>`; output dibaca dari
  `GET /data/send_at.html`; hentikan dengan `url=""`.
  → rencana: polling `AT+CLCC` (daftar panggilan aktif / berdering) untuk mendeteksi panggilan masuk
  + nomor penelepon. Belum diuji. Menjawab/menolak (ATA/ATH) mungkin bisa, tapi audio tidak bisa
  dialirkan ke PC lewat jalur ini.
- Ada fitur VoLTE/VoIP (port telepon RJ11), `tz_voice_type=0`.

## Referensi
- `reference/modem-webui/` — salinan JS web UI modem (service.js = semua API; util.js = encode/decode SMS)

### USSD
- POST `goformId=USSD_PROCESS`, `USSD_operator=ussd_send` + `USSD_send_number=*808#`
  (balas menu: `ussd_reply` + `USSD_reply_number`; akhiri: `ussd_cancel`)
- Poll `cmd=ussd_write_flag`: 15 = menunggu, 16 = selesai → `cmd=ussd_data_info` → `ussd_data` (UCS-2 hex),
  `ussd_action` (1 = jaringan menunggu balasan). Error: 1 no service, 2 network terminated, 3/4/unknown timeout,
  10 retry, 41 not supported, 99 unsupported. Diuji: *808# → "Sisa Pulsa ..." + menu.
- `AT+CNUM` → `+CME ERROR: 22` (nomor sendiri tidak tersimpan di SIM).

### Catatan temuan
- POST `send_at_tools` dibalas modem dengan HTTP cacat (BadStatusLine) — `modem.post` menelan `http.client.HTTPException`.
- `sms_dev_unread_num` dari modem sering kosong → jumlah belum dibaca dihitung sendiri dari tag=1.
- Tag SMS: 0 dibaca, 1 belum dibaca, 2 terkirim, 3 gagal kirim, 4 draf.
- `AT+CLCC` tanpa panggilan → hanya `OK`. Format: `+CLCC: id,dir(1=masuk),stat(0 aktif,4 berdering,5 menunggu),mode,mpty,"nomor",tipe`.

## Struktur
- `run.py`: jalankan server (`--port`, bawaan 8765; desktop memakai 8790).
  `ModemSuite.pyw`: peluncur pengembangan dari folder kode (pythonw + jendela Edge `--app`,
  `--service`, `--stop`).
- `modem_suite/modem.py`: klien API modem (stdlib saja): login, SMS, kontak, USSD, AT, panggilan.
- `modem_suite/server.py`: HTTP server 127.0.0.1 + thread pemantau (status, SMS baru, AT+CLCC) +
  toast Windows (PowerShell) + log panggilan SQLite + ikon taskbar (pystray, main thread; HTTP di
  thread) + ekspor xlsx/csv + `/api/tentang`, `/api/pembaruan` + autostart (HKCU Run).
  POST wajib header `X-Suite: 1` dan Host localhost (anti-CSRF/DNS-rebinding).
  Env dari aplikasi desktop: `MODEM_SUITE_DATA`, `MODEM_SUITE_PORT`, `MODEM_SUITE_EXE`,
  `MODEM_SUITE_LAYAR_PEMBUKA`; uji: `MODEM_SUITE_PEMBARUAN_URL`.
- `modem_suite/web/`: index.html, app.css, app.js, ikon.png (Beranda, Pesan, Kontak, Panggilan,
  Pulsa & Kuota, Pengaturan + ekspor + konsol AT, dialog Tentang ⓘ).
- `desktop/`: Tauri (lihat `docs/APLIKASI-DESKTOP.md`). Server TIDAK ikut mati saat jendela
  ditutup (beda dengan Si Latat), `--service` untuk autostart, `--buka <hal>` dari ikon taskbar.
- `tests/`: `python -m unittest discover tests` (pengodean + versi empat berkas sama).
- `data/` (gitignored): data saat dijalankan dari folder kode. Versi terpasang:
  `%LOCALAPPDATA%\Modem Suite\data`.
- `reference/` (gitignored): salinan JS web UI modem vendor, hanya referensi lokal.
- Balasan otomatis SMS untuk panggilan tak terjawab: DITOLAK pemilik untuk sekarang.

## Pelajaran teknis
- Windows + HTTPServer: SO_REUSEADDR membiarkan dua server bind ke port yang sama (dua ikon tray). Server memakai `ServerTunggal` (SO_EXCLUSIVEADDRUSE); instance kedua keluar.
- Build Tauri: set `CARGO_TARGET_DIR=%USERPROFILE%\.cargo-build\modem-suite` (folder proyek read-only → autocfg gagal) dan `CARGO_BUILD_JOBS=2` (RAM 6 GB). Lihat docs/APLIKASI-DESKTOP.md.
- PowerShell di komputer ini memblokir `.ps1` (`npx.ps1`): pakai `npx.cmd` / `npm.cmd`.
- Chrome extension tidak terhubung; uji UI dengan Edge headless `--screenshot`.
- Windows 11 menyembunyikan ikon tray baru di balik tanda ^.

## Status
- [x] Identifikasi modem & API, uji baca SMS dan kontak (berhasil)
- [x] Uji send_at_tools + AT+CLCC (berfungsi; belum diuji saat ada panggilan sungguhan)
- [x] Aplikasi v1 dibangun dan berjalan
- [x] User mengisi password admin modem di Pengaturan (login berhasil)
- [x] v2: USSD, ekspor Excel/CSV, ikon taskbar — diuji via API & screenshot
- [x] SMS percobaan terkirim dan diterima di HP pemilik (2026-12-20). Bug: nomor 12 digit
  terbaca sebagai hex UCS-2 (huruf Mandarin) → diperbaiki dengan decode_number.
- [x] Konvensi Si Latat diterapkan (installer Tauri NSIS/MSI/portable, pembaruan otomatis
  bertanda tangan, dialog Tentang ⓘ). Kunci dibuat pemilik 2026-12-19; pubkey di tauri.conf.json.
- [x] 2026-12-20: build lokal 0.1.0 (tanpa tanda tangan) dan dipasang per-user di %LOCALAPPDATA%\Modem Suite.
  config.json + suite.db dipindah ke %LOCALAPPDATA%\Modem Suite\data. Server 8790 aktif, login modem OK.
  Shortcut dev (Desktop & Startup) dihapus; autostart = HKCU Run "Modem Suite" → `"...\Modem Suite.exe" --service`.
  Catatan: saat dipasang, modem hanya menyimpan 1 SMS masuk (sebelumnya 38); penyebab tidak diketahui,
  tidak ada perintah hapus di log aplikasi.
- [x] 2026-12-20: repo publik github.com/faridmaruf-hub/modem-suite dibuat & di-push (disetujui pemilik).
  Catatan: `gh` kadang kehabisan memori di komputer ini (RAM 6 GB); ulangi bila push gagal.
- [x] Rilis v0.1.0 dan v0.1.1 terbit di GitHub (2026-12-20). Alur: pemilik `npm.cmd run rilis` di desktop/
  (dengan kunci), Claude `node scripts/rilis.mjs --terbitkan` (ulangi bila gh kehabisan memori).
- [x] Pembaruan otomatis teruji: komputer ini diperbarui 0.1.0 → 0.1.1 lewat tombol Perbarui (2026-12-20).
- [ ] Uji kirim SMS, tambah/hapus kontak, panggilan masuk sungguhan, tombol Tolak
- [x] Autostart dev lama (shortcut Startup) sudah diganti autostart aplikasi terpasang (lihat di atas).
