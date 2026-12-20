# Aplikasi desktop Modem Suite (Tauri): installer EXE, MSI, dan portable

Folder `desktop/` membungkus Modem Suite menjadi aplikasi Windows. Polanya sama dengan Si Latat
(dan MIG Hub): tiga keluaran tiap rilis, yaitu installer NSIS (`.exe`), installer MSI, dan zip
portable.

## Cara kerja

```
Modem Suite.exe (Tauri)
 ├─ layar pembuka (desktop/ui): periksa komponen → [Pasang sekarang] → tawaran pembaruan
 ├─ resources/bin/uv.exe        pemasang Python & pustaka (dibundel)
 └─ resources/app/              kode Python Modem Suite (salinan berkas yang dilacak git)

%LOCALAPPDATA%\Modem Suite\      folder pemasangan (NSIS per pengguna) sekaligus data
 ├─ runtime\python, runtime\venv  Python 3.12 + pystray, Pillow, openpyxl (±60 MB)
 └─ data\                         config.json, suite.db (riwayat panggilan), server.log, server.pid
```

- Saat dibuka, aplikasi memeriksa **Python 3.12** dan **pustaka** (isi `requirements.txt`
  dibandingkan dengan yang terakhir terpasang). Jika kurang: peringatan ⚠, tombol
  **Pasang sekarang** dengan kemajuan dan log, serta perintah manual.
- Python dipasang oleh `uv` ke folder aplikasi sendiri: tanpa hak admin, tidak mengubah Python lain.
- Server (`run.py --port 8790`, lewat `pythonw`) hanya mendengar di `127.0.0.1`.

### Beda dengan Si Latat: server tetap hidup setelah jendela ditutup
Si Latat mematikan server bersama jendela (Job Object). Modem Suite tidak: ia harus terus
memantau modem untuk notifikasi SMS dan panggilan, ikon taskbar, dan riwayat panggilan.
- Server dinyalakan sebagai proses lepas. Peluncuran berikutnya cukup menyambung ke port 8790
  (dicek lewat `/api/tentang`, bukan sekadar port terbuka).
- Server berhenti hanya lewat **Keluar** di ikon taskbar (atau saat memperbarui/mencopot).
  Jika berhenti saat jendela terbuka, jendela kembali ke layar pembuka dengan **Nyalakan lagi**.
- `Modem Suite.exe --service`: nyalakan server tanpa jendela lalu keluar. Dipakai autostart
  (Pengaturan → "Nyalakan pemantauan otomatis…", nilai `HKCU\...\Run\Modem Suite`).
- `Modem Suite.exe --buka <halaman>`: dari menu ikon taskbar (messages, compose, calls, contacts,
  ussd, settings). Satu instans: peluncuran kedua memunculkan jendela yang ada.
- Kait NSIS (`src-tauri/windows/hooks.nsh`) menghentikan server milik folder ini sebelum memasang
  atau mencopot, dan menghapus nilai autostart saat mencopot.

## Membuat build

Prasyarat (sekali): Rust (MSVC), Visual Studio Build Tools (C++), Node.js.
`uv.exe` di `desktop/.cache/uv.exe` (rilis resmi https://github.com/astral-sh/uv/releases).
PowerShell di komputer ini memblokir skrip `.ps1`: pakai `npm.cmd` / `npx.cmd`.

Folder proyek di `C:\Humas` bertanda *read-only* dan tanda itu menurun ke folder baru, sehingga build
script `autocfg` gagal ("output path is not a writable directory"). Jadi, sebelum build, arahkan folder
kerja Cargo ke luar proyek. Skrip `rilis` dan `build:portable` membaca variabel yang sama.

```powershell
$env:CARGO_TARGET_DIR = "$env:USERPROFILE\.cargo-build\modem-suite"
$env:CARGO_BUILD_JOBS = "2"   # RAM komputer ini kecil (6 GB)
```
Installer lalu ada di `%USERPROFILE%\.cargo-build\modem-suite\release\bundle\`.

```bash
cd desktop
npm.cmd install
npm.cmd run build:lokal     # installer NSIS + MSI tanpa berkas pembaruan (.sig); tanpa kunci
npm.cmd run build           # installer + berkas pembaruan bertanda tangan (butuh kunci)
npm.cmd run build:portable  # dist-portable/Modem Suite <versi> (portable).zip
npm.cmd run rilis           # rilis lengkap: installer bertanda tangan + latest.json + portable
```

Hasil:
- `desktop/src-tauri/target/release/bundle/nsis/Modem Suite_<versi>_x64-setup.exe`
- `desktop/src-tauri/target/release/bundle/msi/Modem Suite_<versi>_x64_en-US.msi`
- `desktop/dist-portable/Modem Suite <versi> (portable).zip`

`beforeBuildCommand` (`scripts/siapkan-sumber.mjs`) menyalin kode Python yang dilacak git
(`git ls-files`, cukup `git add`) ke `src-tauri/resources/app/`.

Versi dinaikkan di `desktop/src-tauri/tauri.conf.json`, `desktop/src-tauri/Cargo.toml`,
`desktop/package.json`, dan `modem_suite/__init__.py` (ditampilkan di dialog Tentang;
`tests/test_versi.py` gagal bila keempatnya tidak sama).

## Rilis & pembaruan otomatis

Aplikasi yang terpasang memeriksa pembaruan setiap kali dibuka: layar pembuka mengambil
`latest.json` dari rilis GitHub terbaru `faridmaruf-hub/modem-suite` (batas waktu 5 dtk; tanpa
internet langsung lanjut). Bila ada versi baru: **Perbarui sekarang** (hentikan server, unduh,
periksa tanda tangan, pasang dengan NSIS mode *passive*, buka lagi) atau **Nanti saja**. Versi
portable (penanda `resources/PORTABLE`) hanya diberi tombol ke halaman unduhan.

Di halaman aplikasi, dialog **Tentang (ⓘ)** punya **Periksa pembaruan** (server membaca
`latest.json` yang sama, `/api/pembaruan`, disimpan sejam) dan titik merah di tombol ⓘ bila ada
versi baru (dicek diam-diam 30 dtk setelah dibuka lalu tiap 6 jam). **Perbarui sekarang** membawa
jendela ke layar pembuka (`?perbarui=1`; alamatnya diteruskan Rust lewat
`MODEM_SUITE_LAYAR_PEMBUKA`).

**Kunci tanda tangan.** Kunci publik ada di `tauri.conf.json` (`plugins.updater.pubkey`).
Kunci rahasia (`%USERPROFILE%\.tauri\modem-suite.key`) dan kata sandinya hanya dipegang pemilik:
tidak pernah masuk repo atau percakapan; simpan di dua tempat. Hilang = semua komputer harus
dipasang ulang manual dengan kunci baru. Saat build rilis, di PowerShell pemilik:
```powershell
$env:TAURI_SIGNING_PRIVATE_KEY = "$env:USERPROFILE\.tauri\modem-suite.key"
$env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD = "<kata sandi kunci>"
npm.cmd run rilis
```

Langkah rilis: naikkan versi (empat berkas), tulis `desktop/catatan-rilis/<versi>.md` (tampil di
layar "versi baru tersedia"), commit & push, `npm.cmd run rilis`, periksa
`desktop/dist-rilis/v<versi>/`, lalu `node scripts/rilis.mjs --terbitkan`.

Uji tanpa menyentuh aplikasi terpasang: jalankan dengan `MODEM_SUITE_PEMBARUAN_URL=<latest.json
lain>` dan `MODEM_SUITE_PEMBARUAN_UJI=1` (unduh + periksa tanda tangan, pemasangan dilewati).

Versi pertama (0.1.0) dipasang manual sekali di setiap komputer.
