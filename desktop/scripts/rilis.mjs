// Menyiapkan satu rilis Modem Suite (pola Si Latat; lihat docs/APLIKASI-DESKTOP.md).
//
//   node scripts/rilis.mjs              build ke dist-rilis/v<versi>/ (butuh kunci tanda tangan)
//   node scripts/rilis.mjs --terbitkan  unggah hasil build yang SUDAH ADA ke rilis GitHub (gh);
//                                       tidak membangun ulang, tidak butuh kunci
//
// Hasil (dist-rilis/v<versi>/): installer NSIS + MSI bertanda tangan, .sig, latest.json,
// portable zip. Inilah yang diunggah ke GitHub; aplikasi yang terpasang memperbarui diri dari sini.
//
// Perlu kunci tanda tangan (dibuat sekali, dipegang pemilik; jangan pernah di-commit):
//   TAURI_SIGNING_PRIVATE_KEY           jalur berkas kunci rahasia (atau isinya)
//   TAURI_SIGNING_PRIVATE_KEY_PASSWORD  kata sandinya
// Catatan rilis: desktop/catatan-rilis/<versi>.md (tampil di layar "versi baru tersedia").
import { execFileSync, execSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
// Folder proyek di C:\Humas bertanda read-only (menurun ke folder baru) sehingga build script
// autocfg gagal; RAM komputer ini juga kecil. Jadi bawaannya: target di luar proyek, 2 job.
if (!process.env.CARGO_TARGET_DIR && process.env.USERPROFILE)
  process.env.CARGO_TARGET_DIR = path.join(process.env.USERPROFILE, ".cargo-build", "modem-suite");
process.env.CARGO_BUILD_JOBS ||= "2";
// Jendela PowerShell yang dibuka sebelum Rust terpasang belum punya ~/.cargo/bin di PATH.
{
  const cargoBin = path.join(process.env.USERPROFILE || process.env.HOME || "", ".cargo", "bin");
  const sep = process.platform === "win32" ? ";" : ":";
  const kunciPath = Object.keys(process.env).find((k) => k.toUpperCase() === "PATH") || "PATH";
  if (!(process.env[kunciPath] || "").toLowerCase().includes(cargoBin.toLowerCase()))
    process.env[kunciPath] = cargoBin + sep + (process.env[kunciPath] || "");
}
const repo = path.dirname(root);
const conf = JSON.parse(readFileSync(path.join(root, "src-tauri/tauri.conf.json"), "utf8"));
const versi = conf.version;
const tag = `v${versi}`;
const REPO_GH = "faridmaruf-hub/modem-suite";
const terbitkan = process.argv.includes("--terbitkan");

const gagal = (pesan) => { console.error(`\nBERHENTI: ${pesan}`); process.exit(1); };
const catatanBerkas = path.join(root, "catatan-rilis", `${versi}.md`);
const out = path.join(root, "dist-rilis", tag);

if (terbitkan) {
  if (!existsSync(path.join(out, "latest.json"))) gagal(`belum ada build: ${out}`);
  const terbit = JSON.parse(readFileSync(path.join(out, "latest.json"), "utf8")).version;
  if (terbit !== versi) gagal(`latest.json versi ${terbit}, tauri.conf.json ${versi}`);
  const berkas = readdirSync(out).map((f) => path.join(out, f));
  console.log(`Menerbitkan ${tag} ke GitHub (${berkas.length} berkas)...`);
  execFileSync("gh", ["release", "create", tag, "--repo", REPO_GH, "--title", `Modem Suite ${tag}`,
    "--notes-file", catatanBerkas, ...berkas], { stdio: "inherit" });
  process.exit(0);
}
if (!process.env.TAURI_SIGNING_PRIVATE_KEY) gagal("TAURI_SIGNING_PRIVATE_KEY belum diisi (jalur kunci rahasia tanda tangan).");
if (conf.plugins.updater.pubkey.startsWith("BELUM")) gagal("kunci publik pembaruan belum diisi di tauri.conf.json.");
if (!existsSync(catatanBerkas)) gagal(`catatan rilis belum ada: ${catatanBerkas}`);
const catatan = readFileSync(catatanBerkas, "utf8").trim();
const pyVersi = readFileSync(path.join(repo, "modem_suite", "__init__.py"), "utf8").match(/__version__ = "([^"]+)"/)[1];
if (pyVersi !== versi) gagal(`modem_suite.__version__ (${pyVersi}) ≠ tauri.conf.json (${versi}).`);

rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
const bundel = path.join(process.env.CARGO_TARGET_DIR || path.join(root, "src-tauri/target"), "release/bundle");
const nama = conf.productName;                 // "Modem Suite"
const namaUnggah = nama.replace(/ /g, ".");    // GitHub mengganti spasi dengan titik

function ambil(sub, berkas, namaBaru = berkas) {
  const src = path.join(bundel, sub, berkas);
  if (!existsSync(src)) gagal(`tidak ditemukan: ${src}`);
  cpSync(src, path.join(out, namaBaru));
  return path.join(out, namaBaru);
}

console.log(`\n=== 1/2 build ${tag} (installer bertanda tangan)`);
rmSync(bundel, { recursive: true, force: true });
execSync("npx tauri build", { cwd: root, stdio: "inherit" });
const exe = `${nama}_${versi}_x64-setup.exe`;
const msi = `${nama}_${versi}_x64_en-US.msi`;
const exeU = `${namaUnggah}_${versi}_x64-setup.exe`;
const msiU = `${namaUnggah}_${versi}_x64_en-US.msi`;
ambil("nsis", exe, exeU);
ambil("msi", msi, msiU);
const sigExe = readFileSync(ambil("nsis", `${exe}.sig`, `${exeU}.sig`), "utf8").trim();
const sigMsi = readFileSync(ambil("msi", `${msi}.sig`, `${msiU}.sig`), "utf8").trim();
const unduh = (f) => `https://github.com/${REPO_GH}/releases/download/${tag}/${f}`;
const nsisInfo = { signature: sigExe, url: unduh(exeU) };
writeFileSync(path.join(out, "latest.json"), JSON.stringify({
  version: versi,
  notes: catatan,
  pub_date: new Date().toISOString(),
  platforms: {
    "windows-x86_64": nsisInfo,
    "windows-x86_64-nsis": nsisInfo,
    "windows-x86_64-msi": { signature: sigMsi, url: unduh(msiU) },
  },
}, null, 2) + "\n");

console.log(`\n=== 2/2 portable`);
execSync("node scripts/build-portable.mjs", { cwd: root, stdio: "inherit" });
cpSync(path.join(root, "dist-portable", `${nama} ${versi} (portable).zip`), path.join(out, `${namaUnggah}_${versi}_portable.zip`));

console.log(`\nSelesai: ${out}`);
for (const f of readdirSync(out)) console.log(`  ${f}`);
console.log(`\nBelum diterbitkan. Setelah diperiksa: node scripts/rilis.mjs --terbitkan`);
