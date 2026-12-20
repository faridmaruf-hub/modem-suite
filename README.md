# Modem Suite

Aplikasi komputer untuk SMS, kontak, dan panggilan dari kartu SIM di modem 4G (192.168.0.1).

## Memasang (Windows)
- Jalankan installer **Modem Suite_<versi>_x64-setup.exe**. Tidak perlu hak admin.
- Saat pertama dibuka, Modem Suite memasang komponennya sendiri (Python 3.12 dan pustaka,
  ±50 MB unduhan, sekitar satu menit). Setelah itu aplikasi berjalan tanpa internet.
- Buka **Pengaturan**, isi password admin modem (sama dengan login di http://192.168.0.1), lalu Simpan.
- Centang **Nyalakan pemantauan otomatis saat Windows dinyalakan** bila ingin notifikasi selalu aktif.

Pemantauan tetap berjalan setelah jendela ditutup, jadi notifikasi SMS dan panggilan tetap
muncul. Untuk menghentikannya, klik kanan ikon Modem Suite di taskbar, lalu pilih **Keluar**.
Pembaruan diperiksa otomatis setiap kali aplikasi dibuka, atau lewat tombol ⓘ → **Periksa pembaruan**.

## Menjalankan dari kode (pengembangan)
```bash
pip install -r requirements.txt
python run.py                       # server di http://127.0.0.1:8765
pythonw ModemSuite.pyw              # server di latar + jendela aplikasi
python -m unittest discover tests
```
Membuat installer: lihat `docs/APLIKASI-DESKTOP.md`.

## Fitur
- **Pesan**: baca SMS dalam bentuk percakapan, kirim, hapus. SMS yang dibuka otomatis ditandai sudah dibaca.
- **Kontak**: lihat, tambah, ubah, hapus. Kontak bisa disimpan di kartu SIM atau di memori modem.
- **Panggilan**: notifikasi saat ada panggilan masuk, tombol Tolak, dan riwayat (masuk, tak terjawab, diterima).
  Suara panggilan tidak bisa didengar dari komputer. Modem tidak meneruskan audio ke komputer.
- **Pulsa & Kuota**: kirim kode USSD (mis. `*808#`), termasuk membalas menu bernomor.
- **Ekspor**: Pengaturan → Ekspor data. Pilih Excel (SMS, panggilan, dan kontak dalam satu file) atau CSV per jenis data.
- **Ikon di taskbar**: klik untuk membuka aplikasi. Klik kanan untuk menu (tulis SMS, cek pulsa, keluar). Ikon diberi titik merah bila ada SMS belum dibaca atau panggilan tak terjawab.
  Di Windows 11, ikon baru biasanya tersembunyi di balik tanda ^. Seret ikonnya ke taskbar agar selalu tampil.
- **Notifikasi Windows** untuk SMS baru, panggilan masuk, dan panggilan tak terjawab.

## Catatan
- Riwayat panggilan hanya tercatat selama aplikasi berjalan, karena modem tidak menyimpannya.
- Panggilan terdeteksi dengan mengecek modem setiap 2 detik. Interval ini bisa diubah di Pengaturan.
- Data aplikasi (pengaturan, riwayat panggilan, log) ada di `%LOCALAPPDATA%\Modem Suite\data`.
