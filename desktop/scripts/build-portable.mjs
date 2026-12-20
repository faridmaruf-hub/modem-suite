// Build portable: exe + folder resources/ tanpa installer, lalu di-zip (pola Si Latat / MIG Hub).
// resource_dir() di Windows = folder tempat exe berada, jadi resources/ di samping exe
// berperilaku sama dengan versi terpasang.
import { execFileSync, execSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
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
const conf = JSON.parse(readFileSync(path.join(root, "src-tauri/tauri.conf.json"), "utf8"));
const name = conf.productName;
const version = conf.version;

console.log("> tauri build --no-bundle");
execSync("npx tauri build --no-bundle", { cwd: root, stdio: "inherit" });

const target = process.env.CARGO_TARGET_DIR || path.join(root, "src-tauri/target");
const exe = path.join(target, "release", `${name}.exe`);
if (!existsSync(exe)) throw new Error(`exe tidak ditemukan: ${exe}`);

const outDir = path.join(root, "dist-portable", `${name} ${version} (portable)`);
rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });
cpSync(exe, path.join(outDir, `${name}.exe`));
cpSync(path.join(root, "src-tauri/resources"), path.join(outDir, "resources"), { recursive: true });
// Penanda: versi portable tidak memasang pembaruan sendiri (hanya diberi tautan unduhan).
writeFileSync(path.join(outDir, "resources", "PORTABLE"), "");
console.log(`\nPortable siap:\n  ${outDir}`);

const zip = `${outDir}.zip`;
rmSync(zip, { force: true });
// Jalur lewat variabel lingkungan: tanda petik di jalur merusak string PowerShell.
execFileSync("powershell", ["-NoProfile", "-Command",
  "Compress-Archive -Path (Join-Path $env:MS_SRC '*') -DestinationPath $env:MS_ZIP -Force"],
  { stdio: "inherit", env: { ...process.env, MS_SRC: outDir, MS_ZIP: zip } });
console.log(`Zip:\n  ${zip}`);
