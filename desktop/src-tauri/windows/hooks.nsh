; Kait pemasang NSIS Modem Suite (bundle.windows.nsis.installerHooks di tauri.conf.json).
; Pola sama dengan Si Latat.
;
; Pemasang NSIS hanya menimpa berkas; berkas versi lama yang tidak ada lagi di versi baru
; tertinggal. Karena itu kode Python yang dikemas dikosongkan dulu, sehingga isi folder aplikasi
; selalu persis sama dengan installer-nya.
;
; Berbeda dari Si Latat: server Modem Suite sengaja tetap berjalan setelah jendela ditutup
; (ikon taskbar, notifikasi SMS & panggilan, autostart). Jadi sebelum memasang atau mencopot,
; server itu dihentikan dulu: proses pythonw yang menjalankan resources\app\run.py milik
; folder ini. Proses Python lain di komputer tidak tersentuh.
;
; Tidak tersentuh: runtime\ (Python & pustaka) dan data\ (pengaturan, riwayat panggilan, log).

!macro MODEM_SUITE_HENTIKAN_SERVER
  nsExec::Exec `powershell -NoProfile -NonInteractive -WindowStyle Hidden -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object { $$_.CommandLine -like '*$INSTDIR\resources\app\run.py*' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force }"`
  Pop $0
!macroend

!macro NSIS_HOOK_PREINSTALL
  ; Kait ini berjalan SEBELUM pemasang memeriksa apakah aplikasi masih terbuka. Periksa dulu
  ; di sini: bila pengguna membatalkan, jangan sampai kodenya sudah terhapus.
  !insertmacro CheckIfAppIsRunning "$INSTDIR\${MAINBINARYNAME}.exe" "${PRODUCTNAME}"
  !insertmacro MODEM_SUITE_HENTIKAN_SERVER
  RMDir /r "$INSTDIR\resources\app"
  RMDir /r "$INSTDIR\resources\bin"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro MODEM_SUITE_HENTIKAN_SERVER
  ; Autostart dibuat dari Pengaturan aplikasi (HKCU\...\Run); dihapus bersama aplikasinya.
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Modem Suite"
!macroend
