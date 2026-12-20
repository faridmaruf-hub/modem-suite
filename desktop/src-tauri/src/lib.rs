//! Modem Suite (desktop): jendela Tauri + server Python lokal. Pola sama dengan Si Latat.
//!
//! Alur:
//! 1. Layar pembuka (`ui/index.html`) memanggil `status`: memeriksa komponen (Python, pustaka).
//! 2. Jika ada yang belum terpasang, layar menampilkan peringatan dan tombol
//!    **Pasang sekarang** → `pasang` menjalankan `uv` (dibundel) untuk memasang Python 3.12 +
//!    pustaka ke folder data pengguna. Kemajuan lewat event `pasang-log` / `pasang-langkah` /
//!    `pasang-selesai`.
//! 3. `mulai` menyambung ke server yang sudah berjalan, atau menyalakannya, lalu jendela
//!    berpindah ke halaman aplikasi.
//!
//! Berbeda dari Si Latat: server Modem Suite TIDAK ikut berhenti saat jendela ditutup. Ia
//! terus memantau modem (notifikasi SMS & panggilan, ikon taskbar) sampai pengguna memilih
//! "Keluar" di ikon taskbar. Karena itu server dinyalakan sebagai proses lepas (tanpa Job
//! Object), dan peluncuran berikutnya cukup menyambung ke port yang sama.
//!
//! Argumen:
//!   --service        nyalakan server saja (autostart Windows), tanpa jendela, lalu keluar
//!   --buka <hal>     buka/munculkan jendela pada halaman tertentu (dari ikon taskbar)
//!
//! Pembaruan: sebelum menyalakan server, layar pembuka memanggil `cek_pembaruan` (latest.json di
//! rilis GitHub terbaru, batas waktu singkat agar tetap cepat saat offline). Bila ada versi baru,
//! pengguna ditawari; `pasang_pembaruan` mengunduh installer, memeriksa tanda tangannya dengan
//! kunci publik di tauri.conf.json, lalu memasangnya. Versi portable hanya diberi tautan unduhan.

use std::{
  fs,
  io::{BufRead, BufReader, Read, Write},
  net::{SocketAddr, TcpStream},
  path::{Path, PathBuf},
  process::{Command, Stdio},
  sync::{
    atomic::{AtomicBool, Ordering},
    Mutex,
  },
  thread,
  time::{Duration, Instant},
};

use serde::Serialize;
use tauri::{webview::NewWindowResponse, AppHandle, Emitter, Manager, Url, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_opener::OpenerExt;
use tauri_plugin_updater::UpdaterExt;

const NAMA: &str = "Modem Suite";
const PYTHON_VERSI: &str = "3.12";
/// Port tetap: ikon taskbar, autostart, dan peluncuran berikutnya menyambung ke server yang
/// sama. 8765 dibiarkan untuk menjalankan `run.py` langsung dari folder kode.
const PORT: u16 = 8790;
const HALAMAN_RILIS: &str = "https://github.com/faridmaruf-hub/modem-suite/releases/latest";
/// Alamat layar pembuka di WebView2 (Windows). Diteruskan ke server untuk tombol
/// "Perbarui sekarang" di dialog Tentang.
const LAYAR_PEMBUKA: &str = "http://tauri.localhost/index.html";
const BATAS_CEK_PEMBARUAN: Duration = Duration::from_secs(5);
/// Halaman yang boleh diminta lewat --buka (dipakai di URL dan di skrip).
const HALAMAN: [&str; 8] = ["home", "messages", "compose", "contacts", "calls", "ussd", "settings", ""];

// ------------------------------------------------------------------ lokasi

struct Lokasi {
  /// Kode Python yang dibundel (resources/app).
  sumber: PathBuf,
  uv: Option<PathBuf>,
  /// %LOCALAPPDATA%\Modem Suite: runtime Python dan data.
  #[allow(dead_code)]
  data: PathBuf,
  runtime: PathBuf,
  venv: PathBuf,
  /// %LOCALAPPDATA%\Modem Suite\data: pengaturan, riwayat panggilan, log server.
  data_app: PathBuf,
}

/// `resource_dir()` di Windows memberi jalur `\\?\C:\...`; Python kurang akrab dengan awalan itu.
fn tanpa_awalan(p: PathBuf) -> PathBuf {
  let s = p.to_string_lossy();
  match s.strip_prefix(r"\\?\") {
    Some(rest) if !rest.starts_with("UNC\\") => PathBuf::from(rest),
    _ => p,
  }
}

fn cari_di_path(nama: &str) -> Option<PathBuf> {
  let path = std::env::var_os("PATH")?;
  std::env::split_paths(&path).map(|d| d.join(nama)).find(|p| p.is_file())
}

fn lokasi(app: &AppHandle) -> Result<Lokasi, String> {
  let res = tanpa_awalan(app.path().resource_dir().map_err(|e| e.to_string())?).join("resources");
  let uv_nama = if cfg!(windows) { "uv.exe" } else { "uv" };
  let uv_bundel = res.join("bin").join(uv_nama);
  let uv = if uv_bundel.is_file() { Some(uv_bundel) } else { cari_di_path(uv_nama) };
  let data = app.path().local_data_dir().map_err(|e| e.to_string())?.join(NAMA);
  let runtime = data.join("runtime");
  Ok(Lokasi {
    sumber: res.join("app"),
    uv,
    venv: runtime.join("venv"),
    data_app: data.join("data"),
    runtime,
    data,
  })
}

impl Lokasi {
  fn python(&self) -> PathBuf {
    if cfg!(windows) {
      self.venv.join("Scripts").join("python.exe")
    } else {
      self.venv.join("bin").join("python")
    }
  }
  /// pythonw: tanpa jendela console (server berjalan lama di latar).
  fn pythonw(&self) -> PathBuf {
    if cfg!(windows) {
      self.venv.join("Scripts").join("pythonw.exe")
    } else {
      self.python()
    }
  }
  fn req(&self) -> PathBuf {
    self.sumber.join("requirements.txt")
  }
  /// Salinan requirements.txt saat pemasangan terakhir berhasil. Jika isinya berbeda dengan
  /// versi aplikasi sekarang, pustaka perlu diperbarui.
  fn req_terpasang(&self) -> PathBuf {
    self.runtime.join("requirements.terpasang.txt")
  }
  fn log_server(&self) -> PathBuf {
    self.data_app.join("server.log")
  }
  fn env_uv(&self, cmd: &mut Command) {
    cmd
      .env("UV_PYTHON_INSTALL_DIR", self.runtime.join("python"))
      .env("UV_CACHE_DIR", self.runtime.join("cache"))
      .env("UV_NO_PROGRESS", "1")
      .env("NO_COLOR", "1");
  }
}

fn tanpa_jendela(cmd: &mut Command) {
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    cmd.creation_flags(CREATE_NO_WINDOW);
  }
  #[cfg(not(windows))]
  let _ = cmd;
}

struct Kondisi {
  memasang: AtomicBool,
  keluar: AtomicBool,
  /// Halaman yang diminta lewat --buka saat aplikasi dibuka.
  halaman: Mutex<String>,
}

// ------------------------------------------------------------------ status

#[derive(Serialize)]
struct Komponen {
  id: &'static str,
  nama: &'static str,
  ada: bool,
  keterangan: String,
}

#[derive(Serialize)]
struct Status {
  versi: String,
  siap: bool,
  sedang_memasang: bool,
  komponen: Vec<Komponen>,
  uv_ada: bool,
  folder_data: String,
  perintah_manual: String,
}

fn kutip(p: &Path) -> String {
  format!("\"{}\"", p.display())
}

fn periksa(l: &Lokasi) -> (bool, Vec<Komponen>) {
  let py_ada = l.python().is_file();
  let req_sekarang = fs::read_to_string(l.req()).unwrap_or_default();
  let req_lama = fs::read_to_string(l.req_terpasang()).ok();
  let pustaka_ada = py_ada && req_lama.as_deref() == Some(req_sekarang.as_str());
  let komponen = vec![
    Komponen {
      id: "python",
      nama: "Python 3.12",
      ada: py_ada,
      keterangan: "Dipasang khusus untuk Modem Suite (±30 MB). Tidak mengubah Python lain di komputer ini.".into(),
    },
    Komponen {
      id: "pustaka",
      nama: "Pustaka pendukung",
      ada: pustaka_ada,
      keterangan: if py_ada && req_lama.is_some() && !pustaka_ada {
        "Perlu diperbarui untuk versi aplikasi ini.".into()
      } else {
        "Ikon taskbar (pystray, Pillow) dan ekspor Excel (openpyxl), ±15 MB unduhan.".into()
      },
    },
  ];
  (komponen.iter().all(|k| k.ada), komponen)
}

#[tauri::command]
fn status(app: AppHandle) -> Result<Status, String> {
  let l = lokasi(&app)?;
  let (siap, komponen) = periksa(&l);
  let uv = l.uv.clone().unwrap_or_else(|| PathBuf::from("uv"));
  let perintah_manual = format!(
    "set UV_PYTHON_INSTALL_DIR={}\n\
     {} python install {PYTHON_VERSI}\n\
     {} venv --python {PYTHON_VERSI} --python-preference only-managed {}\n\
     {} pip install --python {} -r {}",
    l.runtime.join("python").display(),
    kutip(&uv),
    kutip(&uv),
    kutip(&l.venv),
    kutip(&uv),
    kutip(&l.python()),
    kutip(&l.req()),
  );
  Ok(Status {
    versi: app.package_info().version.to_string(),
    siap,
    sedang_memasang: app.state::<Kondisi>().memasang.load(Ordering::SeqCst),
    komponen,
    uv_ada: l.uv.is_some(),
    folder_data: l.data_app.display().to_string(),
    perintah_manual,
  })
}

// ------------------------------------------------------------------ pemasangan

#[derive(Clone, Serialize)]
struct Langkah {
  ke: usize,
  dari: usize,
  judul: String,
}

#[derive(Clone, Serialize)]
struct Selesai {
  ok: bool,
  pesan: String,
}

/// Menjalankan satu perintah; setiap baris keluarannya dikirim ke layar.
fn jalankan(app: &AppHandle, mut cmd: Command) -> Result<(), String> {
  cmd.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
  tanpa_jendela(&mut cmd);
  let mut child = cmd.spawn().map_err(|e| format!("tidak dapat menjalankan perintah: {e}"))?;
  let alirkan = |r: Box<dyn Read + Send>, app: AppHandle| {
    thread::spawn(move || {
      let mut rd = BufReader::new(r);
      let mut buf = Vec::new();
      while rd.read_until(b'\n', &mut buf).map(|n| n > 0).unwrap_or(false) {
        for baris in String::from_utf8_lossy(&buf).split('\r') {
          let baris = baris.trim_end();
          if !baris.is_empty() {
            let _ = app.emit("pasang-log", baris.to_string());
          }
        }
        buf.clear();
      }
    })
  };
  let t1 = alirkan(Box::new(child.stdout.take().unwrap()), app.clone());
  let t2 = alirkan(Box::new(child.stderr.take().unwrap()), app.clone());
  let hasil = child.wait().map_err(|e| e.to_string())?;
  let _ = (t1.join(), t2.join());
  if hasil.success() {
    Ok(())
  } else {
    Err(format!("perintah berhenti dengan kode {}", hasil.code().unwrap_or(-1)))
  }
}

fn proses_pemasangan(app: &AppHandle) -> Result<(), String> {
  let l = lokasi(app)?;
  let uv = l.uv.clone().ok_or("Pemasang uv tidak ditemukan. Pasang uv (https://docs.astral.sh/uv/) lalu coba lagi.")?;
  fs::create_dir_all(&l.runtime).map_err(|e| e.to_string())?;

  let mut langkah: Vec<(&str, Command)> = Vec::new();
  let mut c = Command::new(&uv);
  c.args(["python", "install", PYTHON_VERSI]);
  l.env_uv(&mut c);
  langkah.push(("Memasang Python 3.12", c));
  let mut c = Command::new(&uv);
  c.args(["venv", "--allow-existing", "--python", PYTHON_VERSI, "--python-preference", "only-managed"])
    .arg(&l.venv);
  l.env_uv(&mut c);
  langkah.push(("Menyiapkan lingkungan Python", c));
  let mut c = Command::new(&uv);
  c.args(["pip", "install", "--python"]).arg(l.python()).arg("-r").arg(l.req());
  l.env_uv(&mut c);
  langkah.push(("Mengunduh & memasang pustaka", c));

  let dari = langkah.len();
  for (i, (judul, cmd)) in langkah.into_iter().enumerate() {
    let _ = app.emit("pasang-langkah", Langkah { ke: i + 1, dari, judul: judul.to_string() });
    jalankan(app, cmd).map_err(|e| format!("{judul}: {e}"))?;
  }
  fs::copy(l.req(), l.req_terpasang()).map_err(|e| e.to_string())?;
  Ok(())
}

#[tauri::command]
fn pasang(app: AppHandle) -> Result<(), String> {
  let st = app.state::<Kondisi>();
  if st.memasang.swap(true, Ordering::SeqCst) {
    return Err("Pemasangan sedang berjalan.".into());
  }
  thread::spawn(move || {
    let hasil = proses_pemasangan(&app);
    app.state::<Kondisi>().memasang.store(false, Ordering::SeqCst);
    let _ = app.emit(
      "pasang-selesai",
      match hasil {
        Ok(()) => Selesai { ok: true, pesan: "Semua komponen terpasang.".into() },
        Err(e) => Selesai { ok: false, pesan: e },
      },
    );
  });
  Ok(())
}

// ------------------------------------------------------------------ server

fn alamat() -> SocketAddr {
  SocketAddr::from(([127, 0, 0, 1], PORT))
}

/// Server Modem Suite sudah menjawab di port aplikasi? (cek /api/tentang, bukan sekadar port
/// terbuka, agar program lain di port itu tidak dikira server kita).
fn server_hidup() -> bool {
  let Ok(mut s) = TcpStream::connect_timeout(&alamat(), Duration::from_millis(400)) else {
    return false;
  };
  let _ = s.set_read_timeout(Some(Duration::from_secs(3)));
  let minta = format!("GET /api/tentang HTTP/1.0\r\nHost: 127.0.0.1:{PORT}\r\n\r\n");
  if s.write_all(minta.as_bytes()).is_err() {
    return false;
  }
  let mut isi = String::new();
  let _ = s.read_to_string(&mut isi);
  isi.contains("\"version\"")
}

fn ekor_log(p: &Path, n: usize) -> String {
  let isi = fs::read(p).map(|b| String::from_utf8_lossy(&b).into_owned()).unwrap_or_default();
  let baris: Vec<&str> = isi.lines().collect();
  baris[baris.len().saturating_sub(n)..].join("\n")
}

/// Nyalakan server sebagai proses lepas (tetap hidup setelah jendela ditutup).
fn nyalakan_server(app: &AppHandle) -> Result<(), String> {
  if server_hidup() {
    return Ok(());
  }
  let l = lokasi(app)?;
  if !l.pythonw().is_file() {
    return Err("Python belum terpasang.".into());
  }
  fs::create_dir_all(&l.data_app).map_err(|e| e.to_string())?;
  let log = fs::OpenOptions::new()
    .create(true)
    .append(true)
    .open(l.log_server())
    .map_err(|e| e.to_string())?;
  let exe = std::env::current_exe().map(tanpa_awalan).map_err(|e| e.to_string())?;
  let mut cmd = Command::new(l.pythonw());
  cmd
    .arg(l.sumber.join("run.py"))
    .args(["--port", &PORT.to_string()])
    .current_dir(&l.sumber)
    .env("MODEM_SUITE_DATA", &l.data_app)
    .env("MODEM_SUITE_EXE", &exe)
    .env("MODEM_SUITE_LAYAR_PEMBUKA", LAYAR_PEMBUKA)
    .env("PYTHONUTF8", "1")
    .env("PYTHONUNBUFFERED", "1")
    .env("PYTHONDONTWRITEBYTECODE", "1")
    .stdin(Stdio::null())
    .stdout(log.try_clone().map_err(|e| e.to_string())?)
    .stderr(log);
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    const DETACHED_PROCESS: u32 = 0x0000_0008;
    const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
    const CREATE_BREAKAWAY_FROM_JOB: u32 = 0x0100_0000;
    cmd.creation_flags(DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB);
  }
  let mut child = cmd.spawn().map_err(|e| format!("Gagal menyalakan server: {e}"))?;

  let t0 = Instant::now();
  loop {
    if server_hidup() {
      return Ok(());
    }
    if let Ok(Some(s)) = child.try_wait() {
      return Err(format!(
        "Server berhenti saat dinyalakan (kode {}).\n\n{}",
        s.code().unwrap_or(-1),
        ekor_log(&l.log_server(), 30)
      ));
    }
    if t0.elapsed() > Duration::from_secs(60) {
      return Err(format!("Server tidak merespons dalam 1 menit.\n\n{}", ekor_log(&l.log_server(), 30)));
    }
    thread::sleep(Duration::from_millis(300));
  }
}

/// Hentikan server (sebelum memasang pembaruan): pid ada di data\server.pid.
fn hentikan_server(app: &AppHandle) {
  let Ok(l) = lokasi(app) else { return };
  let Ok(pid) = fs::read_to_string(l.data_app.join("server.pid")) else { return };
  let pid = pid.trim();
  if pid.is_empty() || !pid.chars().all(|c| c.is_ascii_digit()) || !server_hidup() {
    return;
  }
  let mut c = Command::new("taskkill");
  c.args(["/PID", pid, "/F"]).stdout(Stdio::null()).stderr(Stdio::null());
  tanpa_jendela(&mut c);
  let _ = c.status();
  let t0 = Instant::now();
  while server_hidup() && t0.elapsed() < Duration::from_secs(5) {
    thread::sleep(Duration::from_millis(200));
  }
}

fn url_aplikasi(halaman: &str) -> String {
  if halaman.is_empty() || halaman == "home" {
    format!("http://127.0.0.1:{PORT}/")
  } else {
    format!("http://127.0.0.1:{PORT}/#{halaman}")
  }
}

/// Jika server berhenti (mis. "Keluar" dari ikon taskbar) saat jendela terbuka, jendela
/// kembali ke layar pembuka dengan tombol "Nyalakan lagi".
fn awasi_server(app: AppHandle) {
  thread::spawn(move || {
    let mut gagal = 0;
    loop {
      thread::sleep(Duration::from_secs(2));
      let st = app.state::<Kondisi>();
      if st.keluar.load(Ordering::SeqCst) {
        return;
      }
      gagal = if server_hidup() { 0 } else { gagal + 1 };
      if gagal >= 2 {
        if let Some(w) = app.get_webview_window("main") {
          let di_aplikasi = w.url().map(|u| u.port() == Some(PORT)).unwrap_or(false);
          if di_aplikasi {
            let _ = w.navigate(Url::parse(&format!("{LAYAR_PEMBUKA}?berhenti=1")).unwrap());
          }
        }
        return;
      }
    }
  });
}

#[tauri::command(async)]
fn mulai(app: AppHandle) -> Result<String, String> {
  let st = app.state::<Kondisi>();
  if st.memasang.load(Ordering::SeqCst) {
    return Err("Tunggu pemasangan selesai.".into());
  }
  nyalakan_server(&app)?;
  awasi_server(app.clone());
  let halaman = std::mem::take(&mut *st.halaman.lock().unwrap());
  Ok(url_aplikasi(&halaman))
}

// --------------------------------------------------------------- pembaruan

#[derive(Serialize)]
struct InfoPembaruan {
  versi: String,
  sekarang: String,
  catatan: String,
  /// Versi portable tidak bisa memasang pembaruan sendiri: cukup tautan unduhan.
  portable: bool,
  halaman: String,
}

/// Build portable menaruh penanda `resources/PORTABLE` (lihat scripts/build-portable.mjs).
fn portable(app: &AppHandle) -> bool {
  lokasi(app)
    .ok()
    .and_then(|l| l.sumber.parent().map(|p| p.join("PORTABLE").is_file()))
    .unwrap_or(false)
}

fn pembaru(app: &AppHandle) -> Result<tauri_plugin_updater::Updater, String> {
  let mut b = app.updater_builder().timeout(BATAS_CEK_PEMBARUAN);
  // Untuk uji: arahkan ke latest.json lain (mis. server lokal). Tanda tangan tetap diperiksa.
  if let Ok(u) = std::env::var("MODEM_SUITE_PEMBARUAN_URL") {
    let url = Url::parse(&u).map_err(|e| e.to_string())?;
    b = b.endpoints(vec![url]).map_err(|e| e.to_string())?;
  }
  b.build().map_err(|e| e.to_string())
}

#[tauri::command]
async fn cek_pembaruan(app: AppHandle) -> Result<Option<InfoPembaruan>, String> {
  let ada = pembaru(&app)?.check().await.map_err(|e| e.to_string())?;
  Ok(ada.map(|u| InfoPembaruan {
    versi: u.version.clone(),
    sekarang: u.current_version.clone(),
    catatan: u.body.clone().unwrap_or_default(),
    portable: portable(&app),
    halaman: HALAMAN_RILIS.into(),
  }))
}

#[tauri::command]
async fn pasang_pembaruan(app: AppHandle) -> Result<(), String> {
  let u = pembaru(&app)?
    .check()
    .await
    .map_err(|e| e.to_string())?
    .ok_or("Pembaruan tidak lagi tersedia.")?;
  let h = app.clone();
  let mut diunduh: u64 = 0;
  // download() juga memeriksa tanda tangan: installer yang tidak cocok ditolak di sini.
  let berkas = u
    .download(
      move |potong, total| {
        diunduh += potong as u64;
        let _ = h.emit("pembaruan-kemajuan", (diunduh, total));
      },
      || {},
    )
    .await
    .map_err(|e| {
      let s = e.to_string();
      if s.contains("signature") {
        "Tanda tangan paket pembaruan tidak cocok, jadi paket ditolak demi keamanan.".to_string()
      } else {
        format!("Unduhan pembaruan gagal (periksa internet): {s}")
      }
    })?;
  if std::env::var("MODEM_SUITE_PEMBARUAN_UJI").is_ok() {
    return Err(format!("Uji: {} byte diunduh, tanda tangan cocok; pemasangan dilewati.", berkas.len()));
  }
  // Server Python dihentikan dulu: installer akan mengganti kodenya. Setelah aplikasi dibuka
  // lagi, server dinyalakan dengan kode baru.
  let st = app.state::<Kondisi>();
  st.keluar.store(true, Ordering::SeqCst);
  hentikan_server(&app);
  u.install(berkas).map_err(|e| format!("Pemasangan pembaruan gagal: {e}"))?;
  // Windows: installer mengambil alih dan menutup aplikasi; setelah selesai, aplikasi dibuka lagi.
  app.restart()
}

#[tauri::command]
fn buka_halaman_rilis(app: AppHandle) -> Result<(), String> {
  app.opener().open_url(HALAMAN_RILIS, None::<&str>).map_err(|e| e.to_string())
}

#[tauri::command]
fn buka_folder(app: AppHandle) -> Result<(), String> {
  let l = lokasi(&app)?;
  fs::create_dir_all(&l.data_app).map_err(|e| e.to_string())?;
  app.opener().open_path(l.data_app.to_string_lossy(), None::<&str>).map_err(|e| e.to_string())
}

// ------------------------------------------------------------------ jendela

/// Tautan keluar (faridmaruf.com, GitHub, dll.) dibuka di browser biasa. Unduhan ekspor
/// (alamat lokal dengan Content-Disposition) ditangani pengelola unduhan WebView2.
fn buat_jendela(app: &AppHandle, url: WebviewUrl) -> tauri::Result<()> {
  let h1 = app.clone();
  let h2 = app.clone();
  WebviewWindowBuilder::new(app, "main", url)
    .title(NAMA)
    .inner_size(1180.0, 780.0)
    .min_inner_size(860.0, 560.0)
    .on_navigation(move |u| {
      if alamat_lokal(u) {
        return true;
      }
      let _ = h1.opener().open_url(u.as_str(), None::<&str>);
      false
    })
    .on_new_window(move |u, _| {
      let _ = h2.opener().open_url(u.as_str(), None::<&str>);
      NewWindowResponse::Deny
    })
    .build()?;
  Ok(())
}

fn alamat_lokal(u: &Url) -> bool {
  match u.scheme() {
    "http" | "https" => matches!(u.host_str(), Some("127.0.0.1" | "localhost" | "tauri.localhost")),
    _ => true, // tauri:, about:, blob:, data:
  }
}

/// Nilai --buka <halaman> dari argumen, hanya halaman yang dikenal.
fn halaman_dari(args: &[String]) -> Option<String> {
  let i = args.iter().position(|a| a == "--buka")?;
  let h = args.get(i + 1).map(String::as_str).unwrap_or("");
  HALAMAN.contains(&h).then(|| h.to_string())
}

pub fn run() {
  let args: Vec<String> = std::env::args().collect();
  let mode_layanan = args.iter().any(|a| a == "--service");

  let mut builder = tauri::Builder::default();
  if !mode_layanan {
    // Peluncuran kedua (ikon desktop/Start/taskbar) cukup memunculkan jendela yang ada, pada
    // halaman yang diminta. Mode layanan tidak ikut: ia hanya menyalakan server lalu keluar.
    builder = builder.plugin(tauri_plugin_single_instance::init(|app, argv, _cwd| {
      if argv.iter().any(|a| a == "--service") {
        return;
      }
      if let Some(w) = app.get_webview_window("main") {
        if let Some(h) = halaman_dari(&argv) {
          let di_aplikasi = w.url().map(|u| u.port() == Some(PORT)).unwrap_or(false);
          if di_aplikasi {
            let _ = w.navigate(Url::parse(&url_aplikasi(&h)).unwrap());
          } else {
            *app.state::<Kondisi>().halaman.lock().unwrap() = h;
          }
        }
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
      }
    }));
  }
  builder
    .plugin(tauri_plugin_opener::init())
    .plugin(tauri_plugin_updater::Builder::new().build())
    .manage(Kondisi {
      memasang: AtomicBool::new(false),
      keluar: AtomicBool::new(false),
      halaman: Mutex::new(halaman_dari(&args).unwrap_or_default()),
    })
    .invoke_handler(tauri::generate_handler![
      status,
      pasang,
      mulai,
      buka_folder,
      cek_pembaruan,
      pasang_pembaruan,
      buka_halaman_rilis
    ])
    .setup(move |app| {
      if mode_layanan {
        // Autostart Windows: nyalakan server bila komponen sudah terpasang, lalu keluar.
        let h = app.handle().clone();
        thread::spawn(move || {
          if let Ok(l) = lokasi(&h) {
            if periksa(&l).0 {
              let _ = nyalakan_server(&h);
            }
          }
          h.exit(0);
        });
        return Ok(());
      }
      buat_jendela(app.handle(), WebviewUrl::App("index.html".into()))?;
      Ok(())
    })
    .build(tauri::generate_context!())
    .expect("gagal menjalankan Modem Suite")
    .run(|app, ev| {
      if let tauri::RunEvent::Exit = ev {
        // Server sengaja dibiarkan berjalan (pemantauan latar); hanya pengawas yang berhenti.
        app.state::<Kondisi>().keluar.store(true, Ordering::SeqCst);
      }
    });
}
