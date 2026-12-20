// Layar pembuka: periksa komponen → (pasang) → nyalakan/sambung server → pindah ke aplikasi.
// Pola sama dengan Si Latat.
const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;
const $ = (id) => document.getElementById(id);
const q = new URLSearchParams(location.search);
// Dicek sejak awal, bersamaan dengan pemeriksaan komponen (batas waktu 5 dtk di sisi Rust;
// tanpa internet hasilnya null dan aplikasi langsung terbuka).
const cekPembaruan = q.has("berhenti") ? Promise.resolve(null) : invoke("cek_pembaruan").catch(() => null);

function tampil(nama) {
  for (const v of ["v-tunggu", "v-berhenti", "v-komponen", "v-pembaruan"]) $(v).hidden = v !== nama;
}

function tunggu(teks) {
  $("tunggu-teks").textContent = teks;
  tampil("v-tunggu");
}

function isiKaki(s) {
  $("versi").textContent = `v${s.versi}`;
  $("f-data").textContent = s.folder_data;
}

function tampilkanKomponen(s) {
  const ul = $("daftar");
  ul.innerHTML = "";
  for (const k of s.komponen) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="tanda">${k.ada ? "✅" : "⚠️"}</span>
      <div><div class="nama"></div><div class="ket"></div></div>
      <span class="lbl ${k.ada ? "ada" : "belum"}">${k.ada ? "terpasang" : "belum terpasang"}</span>`;
    li.querySelector(".nama").textContent = k.nama;
    li.querySelector(".ket").textContent = k.keterangan;
    ul.append(li);
  }
  $("peringatan").hidden = s.siap;
  $("peringatan-uv").hidden = s.uv_ada;
  $("manual").textContent = s.perintah_manual;
  $("btn-pasang").disabled = !s.uv_ada || s.sedang_memasang;
  $("btn-pasang").textContent = s.komponen.some((k) => k.ada) ? "Lengkapi sekarang" : "Pasang sekarang";
  tampil("v-komponen");
}

async function periksa() {
  tunggu("Memeriksa komponen…");
  let s;
  try {
    s = await invoke("status");
  } catch (e) {
    $("hasil").hidden = false;
    $("hasil").className = "peringatan bahaya";
    $("hasil").innerHTML = "<b>Gagal memeriksa komponen.</b><span></span>";
    $("hasil").querySelector("span").textContent = String(e);
    tampil("v-komponen");
    return;
  }
  isiKaki(s);
  if (s.siap) {
    if (await tawarkanPembaruan()) return;
    return nyalakan();
  }
  tampilkanKomponen(s);
}

async function nyalakan() {
  tunggu("Menyambung ke pemantau modem…");
  try {
    const url = await invoke("mulai");
    location.replace(url);
  } catch (e) {
    $("berhenti-log").textContent = String(e);
    tampil("v-berhenti");
  }
}

// ---- pembaruan aplikasi
let sudahDitawarkan = false;
async function tawarkanPembaruan() {
  if (sudahDitawarkan) return false;
  sudahDitawarkan = true;
  tunggu("Memeriksa pembaruan…");
  const info = await cekPembaruan;
  if (!info) return false;
  $("pb-judul").textContent = `Modem Suite ${info.versi} tersedia`;
  $("pb-sekarang").textContent = `Anda memakai versi ${info.sekarang}.`;
  $("pb-catatan").textContent = info.catatan;
  $("pb-catatan").hidden = !info.catatan;
  $("pb-portable").hidden = !info.portable;
  $("btn-perbarui").hidden = info.portable;
  $("btn-unduh").hidden = !info.portable;
  tampil("v-pembaruan");
  return true;
}

const mb = (n) => (n / 1048576).toFixed(1).replace(".", ",");
listen("pembaruan-kemajuan", (e) => {
  const [n, total] = e.payload;
  $("pb-bar").style.width = total ? `${Math.min(100, (n / total) * 100)}%` : "50%";
  $("pb-persen").textContent = total ? `${mb(n)} / ${mb(total)} MB` : `${mb(n)} MB`;
  if (total && n >= total) $("pb-langkah").textContent = "Memasang… Modem Suite akan menutup dan terbuka kembali.";
});
$("btn-perbarui").addEventListener("click", async () => {
  $("btn-perbarui").disabled = true;
  $("btn-nanti").disabled = true;
  $("pb-hasil").hidden = true;
  $("pb-kemajuan").hidden = false;
  try {
    await invoke("pasang_pembaruan");   // berhasil = aplikasi ditutup oleh installer
  } catch (e) {
    $("pb-kemajuan").hidden = true;
    $("pb-hasil").hidden = false;
    $("pb-hasil").innerHTML = "<b>Pembaruan belum berhasil.</b><span></span><br>Modem Suite versi sekarang tetap bisa dipakai.";
    $("pb-hasil").querySelector("span").textContent = String(e);
    $("btn-perbarui").disabled = false;
    $("btn-nanti").disabled = false;
  }
});
$("btn-unduh").addEventListener("click", () => invoke("buka_halaman_rilis"));
$("btn-nanti").addEventListener("click", nyalakan);

// ---- pemasangan
const log = $("log");
function tulisLog(baris) {
  log.textContent += baris + "\n";
  if (log.textContent.length > 60000) log.textContent = log.textContent.slice(-40000);
  log.scrollTop = log.scrollHeight;
}

listen("pasang-log", (e) => tulisLog(e.payload));
listen("pasang-langkah", (e) => {
  const { ke, dari, judul } = e.payload;
  $("langkah-judul").textContent = judul;
  $("langkah-ke").textContent = `langkah ${ke} dari ${dari}`;
  $("bar-isi").style.width = `${((ke - 1) / dari) * 100}%`;
  tulisLog(`\n=== ${judul} ===`);
});
listen("pasang-selesai", async (e) => {
  const { ok, pesan } = e.payload;
  $("btn-cek").disabled = false;
  if (ok) {
    $("bar-isi").style.width = "100%";
    await periksa();
    return;
  }
  $("btn-pasang").disabled = false;
  $("btn-pasang").textContent = "Coba lagi";
  const h = $("hasil");
  h.hidden = false;
  h.className = "peringatan bahaya";
  h.innerHTML = `<b>Pemasangan belum berhasil.</b><span></span><br>
    Periksa sambungan internet lalu klik <b>Coba lagi</b>. Jika tetap gagal, periksa apakah antivirus
    memblokir, atau gunakan cara manual di bawah.`;
  h.querySelector("span").textContent = pesan;
});

$("btn-pasang").addEventListener("click", async () => {
  $("btn-pasang").disabled = true;
  $("btn-cek").disabled = true;
  $("hasil").hidden = true;
  $("kemajuan").hidden = false;
  $("peringatan").hidden = true;
  log.textContent = "";
  try {
    await invoke("pasang");
  } catch (e) {
    tulisLog(String(e));
    $("btn-pasang").disabled = false;
    $("btn-cek").disabled = false;
  }
});
$("btn-cek").addEventListener("click", periksa);
$("btn-nyalakan").addEventListener("click", nyalakan);
$("btn-salin").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("manual").textContent);
  $("btn-salin").textContent = "Tersalin ✓";
  setTimeout(() => ($("btn-salin").textContent = "Salin perintah"), 1500);
});
$("f-data").addEventListener("click", (e) => { e.preventDefault(); invoke("buka_folder"); });

// ---- mulai
if (q.has("perbarui")) {
  // Dari tombol "Perbarui sekarang" di dialog Tentang: server sudah menyala.
  invoke("status").then(isiKaki).catch(() => {});
  tawarkanPembaruan().then((ada) => {
    if (ada) return;
    tunggu("Modem Suite sudah versi terbaru. Kembali ke aplikasi…");
    setTimeout(nyalakan, 1500);
  });
} else if (q.has("berhenti")) {
  invoke("status").then(isiKaki).catch(() => {});
  $("berhenti-log").textContent = "Lihat server.log di folder pengaturan & log untuk rinciannya.";
  tampil("v-berhenti");
} else {
  periksa();
}
