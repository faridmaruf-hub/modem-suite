"use strict";
// Modem Suite - antarmuka. Semua teks dari modem (SMS, nama) di-escape sebelum ditampilkan.

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const norm = n => { let d = String(n || "").replace(/\D/g, ""); if (d.startsWith("62")) d = "0" + d.slice(2); return d || String(n || ""); };
const initials = s => (String(s || "#").trim().match(/[A-Za-z0-9]/g) || ["#"]).slice(0, 2).join("").toUpperCase();

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-Suite": "1"}, body: JSON.stringify(body)};
  const r = await fetch("/api/" + path, opt);
  const j = await r.json().catch(() => ({error: "Jawaban server tidak valid"}));
  if (!r.ok || j.error) throw new Error(j.error || ("HTTP " + r.status));
  return j;
}

let toastTimer;
function toast(msg, err) {
  const t = $("#toast"); t.textContent = msg; t.className = "toast" + (err ? " err" : "");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.add("hidden"), 3500);
}

// ---------- navigasi ----------
let current = "home";
function go(view) {
  if (view === "compose") return newSms();
  if (!$("#view-" + view)) view = "home";
  current = view;
  if (location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
  $$(".nav").forEach(b => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + view));
  if (view === "messages") loadSms();
  if (view === "contacts") loadContacts();
  if (view === "calls") loadCalls();
  if (view === "settings") loadSettings();
  if (view === "ussd") setTimeout(() => $("#ussd-code").focus(), 0);
}
$$(".nav").forEach(b => b.onclick = () => go(b.dataset.view));
$$("[data-go]").forEach(b => b.onclick = () => go(b.dataset.go));

// ---------- data bersama ----------
let contacts = [];
let contactMap = {};
function nameOf(number) { return contactMap[norm(number)] || ""; }

// ---------- PESAN ----------
let messages = [];
let selConv = null; // nomor terpilih, atau "__new"

async function loadSms(keepSel = true) {
  try {
    if (!contacts.length) await loadContacts(true);
    messages = (await api("sms")).messages;
    renderConvs();
    if (keepSel && selConv) openConv(selConv, false);
  } catch (e) { toast(e.message, true); }
}

function conversations() {
  const map = new Map();
  for (const m of messages) {
    if (m.tag === "4") continue; // draf
    const k = norm(m.number);
    if (!map.has(k)) map.set(k, {key: k, number: m.number, msgs: []});
    map.get(k).msgs.push(m);
  }
  const q = $("#conv-search").value.trim().toLowerCase();
  return [...map.values()].map(c => {
    c.msgs.sort((a, b) => a.time.localeCompare(b.time) || (+a.id - +b.id));
    c.last = c.msgs[c.msgs.length - 1];
    c.unread = c.msgs.filter(m => m.tag === "1").length;
    c.name = nameOf(c.number);
    return c;
  }).filter(c => !q || (c.name + " " + c.number + " " + c.msgs.map(m => m.text).join(" ")).toLowerCase().includes(q))
    .sort((a, b) => b.last.time.localeCompare(a.last.time));
}

function shortTime(t) {
  if (!t) return "";
  const today = new Date().toISOString().slice(0, 10);
  return t.slice(0, 10) === today ? t.slice(11, 16) : t.slice(8, 10) + "/" + t.slice(5, 7) + "/" + t.slice(2, 4);
}

function renderConvs() {
  const list = $("#conv-list");
  const convs = conversations();
  list.innerHTML = convs.length ? "" : '<li class="muted">Tidak ada pesan.</li>';
  for (const c of convs) {
    const li = document.createElement("li");
    li.className = (c.unread ? "unread " : "") + (selConv === c.key ? "sel" : "");
    li.innerHTML = `<div class="avatar">${esc(initials(c.name || c.number))}</div>
      <div class="li-main"><div class="li-top"><span class="li-name">${esc(c.name || c.number)}</span><span class="li-time">${esc(shortTime(c.last.time))}</span></div>
      <div class="li-sub">${c.last.tag === "2" ? "Anda: " : ""}${esc(c.last.text)}</div></div>`;
    li.onclick = () => openConv(c.key);
    list.appendChild(li);
  }
}

function openConv(key, markRead = true) {
  selConv = key;
  const c = conversations().find(x => x.key === key);
  if (!c) { if (key !== "__new") selConv = null; return renderConvs(); }
  renderConvs();
  const pane = $("#conv-pane");
  let html = `<div class="conv-head"><div class="avatar">${esc(initials(c.name || c.number))}</div>
    <div class="grow"><div class="li-name">${esc(c.name || c.number)}</div><div class="li-sub">${c.name ? esc(c.number) : ""}</div></div>
    <button class="ghost" id="del-conv">Hapus percakapan</button></div><div class="bubbles" id="bubbles">`;
  let lastDay = "";
  for (const m of c.msgs) {
    const day = m.time.slice(0, 10);
    if (day !== lastDay) { html += `<div class="day">${esc(day.split("-").reverse().join("/"))}</div>`; lastDay = day; }
    const cls = m.tag === "2" ? "out" : m.tag === "3" ? "out failed" : "in";
    html += `<div class="bubble ${cls}">${esc(m.text)}<span class="meta">${esc(m.time.slice(11, 16))}${m.tag === "3" ? " · gagal terkirim" : ""}</span><button class="del" data-id="${esc(m.id)}" title="Hapus">✕</button></div>`;
  }
  html += `</div>` + composerHtml();
  pane.innerHTML = html;
  const b = $("#bubbles"); b.scrollTop = b.scrollHeight;
  $$(".bubble .del", pane).forEach(btn => btn.onclick = () => deleteSms([btn.dataset.id], "Hapus pesan ini?"));
  $("#del-conv").onclick = () => deleteSms(c.msgs.map(m => m.id), "Hapus seluruh percakapan dengan " + (c.name || c.number) + "?");
  bindComposer(() => c.number);
  const unread = c.msgs.filter(m => m.tag === "1").map(m => m.id);
  if (markRead && unread.length) {
    api("sms/read", {ids: unread}).then(() => { unread.forEach(id => { const m = messages.find(x => x.id === id); if (m) m.tag = "0"; }); renderConvs(); pollState(); }).catch(() => {});
  }
}

function composerHtml() {
  return `<div class="composer"><div class="grow"><textarea id="sms-text" placeholder="Tulis pesan…"></textarea><div class="count" id="sms-count">0 karakter · 1 SMS</div></div>
    <button class="primary" id="sms-send">Kirim</button></div>`;
}

function smsInfo(text) {
  const gsm = /^[\n\f\r !"#$%&'()*+,\-./0-9:;<=>?@A-Z[\\\]^_a-z{|}~\u00A0¡£¤¥§¿ÄÅÆÇÉÑÖØÜßàäåæèéìñòöøùüΓΔΘΛΞΠΣΦΨΩ€]*$/.test(text);
  const n = [...text].reduce((a, ch) => a + (ch.codePointAt(0) > 0xffff ? 2 : 1), 0);
  const ext = gsm ? (text.match(/[{}[\]~\\^€|]/g) || []).length : 0;
  const parts = gsm ? (n + ext <= 160 ? 1 : Math.ceil((n + ext) / 153)) : (n <= 70 ? 1 : Math.ceil(n / 67));
  return `${n} karakter · ${parts} SMS${gsm ? "" : " (Unicode)"}`;
}

function bindComposer(getNumber) {
  const ta = $("#sms-text"), btn = $("#sms-send");
  ta.oninput = () => $("#sms-count").textContent = smsInfo(ta.value);
  ta.onkeydown = e => { if (e.key === "Enter" && e.ctrlKey) btn.click(); };
  btn.onclick = async () => {
    const number = getNumber(), text = ta.value;
    if (!number) return toast("Isi nomor tujuan", true);
    if (!text.trim()) return toast("Pesan masih kosong", true);
    btn.disabled = true; btn.textContent = "Mengirim…";
    try {
      await api("sms/send", {number, text});
      toast("SMS terkirim");
      selConv = norm(number);
      await loadSms();
    } catch (e) { toast(e.message, true); btn.disabled = false; btn.textContent = "Kirim"; }
  };
  ta.focus();
}

function newSms(number = "") {
  go("messages");
  selConv = "__new";
  renderConvs();
  const pane = $("#conv-pane");
  pane.innerHTML = `<div class="conv-head"><b>Ke:</b><input id="sms-to" list="contact-numbers" placeholder="Nomor atau nama kontak" value="${esc(number)}">
    <datalist id="contact-numbers">${contacts.map(c => `<option value="${esc(c.number)}">${esc(c.name)}</option>`).join("")}</datalist></div>
    <div class="bubbles"><div class="empty">SMS baru</div></div>` + composerHtml();
  bindComposer(() => {
    const v = $("#sms-to").value.trim();
    const byName = contacts.find(c => c.name.toLowerCase() === v.toLowerCase());
    return byName ? byName.number : v;
  });
  if (!number) $("#sms-to").focus();
}

async function deleteSms(ids, question) {
  if (!confirm(question)) return;
  try { await api("sms/delete", {ids}); toast("Dihapus"); await loadSms(); if (!conversations().find(c => c.key === selConv)) $("#conv-pane").innerHTML = '<div class="empty">Pilih percakapan atau tulis SMS baru.</div>'; }
  catch (e) { toast(e.message, true); }
}

$("#conv-search").oninput = renderConvs;
$("#btn-new-sms").onclick = () => newSms();
$("#tile-compose").onclick = () => newSms();

// ---------- KONTAK ----------
let selContact = null;

async function loadContacts(silent) {
  try {
    contacts = (await api("contacts")).contacts;
    contactMap = {};
    contacts.forEach(c => { if (c.number) contactMap[norm(c.number)] = c.name; });
    $("#tile-contacts").textContent = contacts.length;
    if (!silent) renderContacts();
  } catch (e) { if (!silent) toast(e.message, true); }
}

function renderContacts() {
  const q = $("#contact-search").value.trim().toLowerCase();
  const list = $("#contact-list");
  const shown = contacts.filter(c => !q || (c.name + " " + c.number).toLowerCase().includes(q));
  list.innerHTML = shown.length ? "" : '<li class="muted">Tidak ada kontak.</li>';
  for (const c of shown) {
    const li = document.createElement("li");
    li.className = selContact && selContact.id === c.id ? "sel" : "";
    li.innerHTML = `<div class="avatar">${esc(initials(c.name))}</div><div class="li-main"><div class="li-name">${esc(c.name)}<span class="tag">${c.location === 0 ? "SIM" : "Modem"}</span></div><div class="li-sub">${esc(c.number)}</div></div>`;
    li.onclick = () => editContact(c);
    list.appendChild(li);
  }
  $("#contact-cap").textContent = `${contacts.filter(c => c.location === 0).length} di SIM · ${contacts.filter(c => c.location === 1).length} di modem`;
}

function editContact(c) {
  selContact = c;
  renderContacts();
  const isNew = !c;
  c = c || {name: "", number: "", location: 1, home: "", office: "", email: ""};
  $("#contact-pane").innerHTML = `<div class="contact-form">
    <div class="contact-hero"><div class="avatar">${esc(initials(c.name || "+"))}</div><div><h1>${isNew ? "Kontak baru" : esc(c.name)}</h1>
    ${isNew ? "" : `<div class="row"><button class="ghost" id="ct-sms">Kirim SMS</button><button class="ghost" id="ct-del">Hapus</button></div>`}</div></div>
    <form class="card form" id="ct-form">
      <label>Nama<input name="name" required maxlength="40" value="${esc(c.name)}"></label>
      <label>Nomor ponsel<input name="number" required maxlength="40" value="${esc(c.number)}"></label>
      <label>Simpan di<select name="location"><option value="1" ${c.location === 1 ? "selected" : ""}>Memori modem</option><option value="0" ${c.location === 0 ? "selected" : ""}>Kartu SIM</option></select></label>
      <div id="ct-extra">
        <label>Telepon rumah<input name="home" maxlength="40" value="${esc(c.home)}"></label>
        <label>Telepon kantor<input name="office" maxlength="40" value="${esc(c.office)}"></label>
        <label>Email<input name="email" type="email" maxlength="60" value="${esc(c.email)}"></label>
      </div>
      <p class="muted small" id="ct-simnote">Kontak di kartu SIM hanya menyimpan nama dan satu nomor.</p>
      <div class="row"><button class="primary" type="submit">Simpan</button></div>
    </form></div>`;
  const f = $("#ct-form");
  const sync = () => { const sim = f.location.value === "0"; $("#ct-extra").classList.toggle("hidden", sim); $("#ct-simnote").classList.toggle("hidden", !sim); };
  f.location.onchange = sync; sync();
  f.onsubmit = async e => {
    e.preventDefault();
    const btn = f.querySelector("button[type=submit]"); btn.disabled = true; btn.textContent = "Menyimpan…";
    try {
      await api("contacts/save", {id: isNew ? null : c.id, old_location: isNew ? null : c.location, name: f.name.value, number: f.number.value,
        location: +f.location.value, home: f.home.value, office: f.office.value, email: f.email.value});
      toast("Kontak disimpan");
      await loadContacts();
      const saved = contacts.find(x => x.name === f.name.value.trim() && norm(x.number) === norm(f.number.value));
      if (saved) editContact(saved);
    } catch (err) { toast(err.message, true); btn.disabled = false; btn.textContent = "Simpan"; }
  };
  if (!isNew) {
    $("#ct-sms").onclick = () => newSms(c.number);
    $("#ct-del").onclick = async () => {
      if (!confirm("Hapus kontak " + c.name + "?")) return;
      try { await api("contacts/delete", {ids: [c.id]}); toast("Kontak dihapus"); selContact = null; await loadContacts(); $("#contact-pane").innerHTML = '<div class="empty">Pilih kontak.</div>'; }
      catch (err) { toast(err.message, true); }
    };
  }
  f.name.focus();
}
$("#contact-search").oninput = renderContacts;
$("#btn-new-contact").onclick = () => editContact(null);

// ---------- PANGGILAN ----------
let callLog = [], callFilter = "all";
const ICON_IN = '<svg class="cicon" viewBox="0 0 24 24" fill="#2e9e5b"><path d="M20 5.4 18.6 4 9 13.6V8H7v9h9v-2h-5.6z"/></svg>';
const ICON_OUT = '<svg class="cicon" viewBox="0 0 24 24" fill="#1f6fb2"><path d="M9 5v2h6.6L4 18.6 5.4 20 17 8.4V15h2V5z"/></svg>';
const ICON_MISS = '<svg class="cicon" viewBox="0 0 24 24" fill="#d0412f"><path d="M19.6 7.4 12 15 6.4 9.4H11v-2H3v8h2v-4.6l7 7 9-9z"/></svg>';

async function loadCalls() {
  try { if (!contacts.length) await loadContacts(true); callLog = (await api("calls")).calls; renderCalls(); pollState(); }
  catch (e) { toast(e.message, true); }
}
function fmtDur(s) { s = +s || 0; return s ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : "–"; }
function renderCalls() {
  const rows = callLog.filter(c => callFilter === "all" || c.status === callFilter || c.direction === callFilter);
  $("#call-rows").innerHTML = rows.length ? rows.map(c => {
    const icon = c.status === "tak terjawab" ? ICON_MISS : c.direction === "masuk" ? ICON_IN : ICON_OUT;
    const who = c.name ? `<b>${esc(c.name)}</b> <span class="muted">${esc(c.number)}</span>` : `<b>${esc(c.number || "Nomor tersembunyi")}</b>`;
    return `<tr><td>${icon}</td><td>${who}</td><td class="${c.status === "tak terjawab" ? "st-missed" : ""}">${esc(c.status)}</td>
      <td>${esc(c.started)}</td><td>${fmtDur(c.duration)}</td><td>${c.number ? `<button class="link" data-sms="${esc(c.number)}">SMS</button>` : ""}</td></tr>`;
  }).join("") : '<tr><td colspan="6" class="muted">Belum ada panggilan tercatat.</td></tr>';
  $$("[data-sms]").forEach(b => b.onclick = () => newSms(b.dataset.sms));
}
$$("#call-filter button").forEach(b => b.onclick = () => { callFilter = b.dataset.f; $$("#call-filter button").forEach(x => x.classList.toggle("on", x === b)); renderCalls(); });
$("#btn-clear-calls").onclick = async () => { if (confirm("Hapus semua riwayat panggilan?")) { await api("calls/clear", {}); loadCalls(); } };

// ---------- PENGATURAN ----------
async function loadSettings() {
  try {
    const s = await api("settings"), f = $("#settings-form");
    f.host.value = s.host; f.username.value = s.username; f.password.value = "";
    f.call_poll_seconds.value = s.call_poll_seconds; f.sms_poll_seconds.value = s.sms_poll_seconds; f.notify.checked = s.notify;
    f.autostart.checked = s.autostart;
    $("#pw-state").textContent = s.has_password ? "(sudah tersimpan)" : "(belum diatur)";
  } catch (e) { toast(e.message, true); }
}
$("#settings-form").onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("settings", {host: f.host.value, username: f.username.value, password: f.password.value,
      call_poll_seconds: f.call_poll_seconds.value, sms_poll_seconds: f.sms_poll_seconds.value, notify: f.notify.checked,
      autostart: f.autostart.checked});
    toast(f.password.value ? "Tersimpan. Login ke modem berhasil." : "Pengaturan tersimpan");
    loadSettings();
  } catch (err) { toast(err.message, true); }
};
$("#btn-test-notify").onclick = () => api("notify/test", {}).then(() => toast("Notifikasi dikirim")).catch(e => toast(e.message, true));
$("#at-form").onsubmit = async e => {
  e.preventDefault();
  $("#at-out").textContent = "…";
  try { $("#at-out").textContent = (await api("at", {command: $("#at-cmd").value})).result || "(tidak ada jawaban)"; }
  catch (err) { $("#at-out").textContent = err.message; }
};

// ---------- PULSA & KUOTA (USSD) ----------
let ussdBusy = false;
function ussdShow(text, cls = "") {
  const r = $("#ussd-result"); r.textContent = text; r.className = "ussd-screen " + cls;
}
async function ussdRun(path, body) {
  if (ussdBusy) return;
  ussdBusy = true;
  $$("#view-ussd button").forEach(b => b.disabled = true);
  ussdShow("Menunggu jawaban operator…", "wait");
  try {
    const r = await api(path, body);
    ussdShow(r.text || "(jawaban kosong)");
    $("#ussd-reply-form").classList.toggle("hidden", !r.needs_reply);
    if (r.needs_reply) { $("#ussd-reply").value = ""; $("#ussd-reply").focus(); }
  } catch (e) {
    ussdShow(e.message, "err");
    $("#ussd-reply-form").classList.add("hidden");
  } finally {
    ussdBusy = false;
    $$("#view-ussd button").forEach(b => b.disabled = false);
  }
}
$("#ussd-form").onsubmit = e => { e.preventDefault(); const c = $("#ussd-code").value.trim(); if (c) ussdRun("ussd/send", {code: c}); };
$$("#ussd-quick button").forEach(b => b.onclick = () => { $("#ussd-code").value = b.dataset.code; ussdRun("ussd/send", {code: b.dataset.code}); });
$("#ussd-reply-form").onsubmit = e => { e.preventDefault(); const t = $("#ussd-reply").value.trim(); if (t) ussdRun("ussd/reply", {text: t}); };
$("#ussd-cancel").onclick = async () => { try { await api("ussd/cancel", {}); } catch (e) {} $("#ussd-reply-form").classList.add("hidden"); ussdShow("Sesi selesai.", "wait"); };

// ---------- dialog Tentang & pembaruan (konvensi Si Latat) ----------
$("#btn-tentang").onclick = async () => {
  $("#tentang").showModal();
  $("#tentang").focus();
  if ($("#tentang-versi").textContent === "…") {
    try { $("#tentang-versi").textContent = (await api("tentang")).version; }
    catch { $("#tentang-versi").textContent = "?"; }
  }
};
$("#tentang-tutup").onclick = () => $("#tentang").close();
$("#tentang").addEventListener("click", e => { if (e.target === $("#tentang")) $("#tentang").close(); });

// Hasil pengecekan; titik merah di tombol ⓘ bila ada versi baru.
function showUpdate(r) {
  $("#pb-titik").hidden = !r.ada;
  $("#btn-tentang").title = r.ada ? `Modem Suite ${r.terbaru} tersedia` : "Tentang Modem Suite";
  if (r.galat) return ($("#pb-status").textContent = r.galat);
  $("#pb-status").textContent = r.ada
    ? `Versi ${r.terbaru} tersedia (Anda memakai ${r.sekarang}). Pengaturan, riwayat panggilan, dan data lain tidak tersentuh.`
    : `Modem Suite sudah versi terbaru (${r.sekarang}).`;
  $("#pb-catatan").textContent = r.catatan || "";
  $("#pb-catatan").hidden = !r.catatan;
  const b = $("#btn-perbarui");
  b.hidden = !r.ada;
  if (r.perbarui_url) {
    b.href = r.perbarui_url;          // aplikasi desktop: kembali ke layar pembuka, lalu memperbarui
    b.textContent = "Perbarui sekarang";
    b.removeAttribute("target");
  } else {
    b.href = r.halaman;               // browser biasa / versi portable: halaman unduhan
    b.textContent = "Buka halaman unduhan";
    b.target = "_blank";
  }
}
async function checkUpdate(force = false) {
  try { showUpdate(await api("pembaruan" + (force ? "?paksa=1" : ""))); } catch {}
}
$("#btn-cek-pb").onclick = async () => {
  $("#btn-cek-pb").disabled = true;
  $("#pb-status").textContent = "Memeriksa…";
  await checkUpdate(true);
  $("#btn-cek-pb").disabled = false;
};
// Diam-diam: 30 dtk setelah dibuka, lalu tiap 6 jam (server menyimpan hasilnya sejam).
setTimeout(checkUpdate, 30000);
setInterval(checkUpdate, 6 * 3600 * 1000);

// ---------- status & kejadian ----------
let seq = 0, firstPoll = true, ringingNumber = "";
function addActivity(text) {
  const ul = $("#activity");
  if (ul.querySelector(".muted")) ul.innerHTML = "";
  const li = document.createElement("li");
  li.innerHTML = `<time>${new Date().toTimeString().slice(0, 5)}</time><span></span>`;
  li.querySelector("span").textContent = text;
  ul.prepend(li);
  while (ul.children.length > 30) ul.lastChild.remove();
}

async function pollState() {
  let s;
  try { s = await api("state?since=" + seq); }
  catch (e) { $("#conn-dot").className = "dot err"; $("#conn-text").textContent = "Server aplikasi tidak berjalan"; return; }
  const st = s.status || {};
  $("#operator").textContent = st.operator ? "· " + st.operator : "";
  $("#nettype").textContent = st.network || "–";
  $$("#bars i").forEach((b, i) => b.classList.toggle("on", i < (st.signal || 0)));
  const ok = !s.error && st.logged_in;
  $("#conn-dot").className = "dot " + (ok ? "ok" : s.error ? "err" : "");
  $("#conn-text").textContent = ok ? (st.internet ? "Terhubung · internet aktif" : "Terhubung") : (s.error || "Menghubungkan…");
  const banner = $("#error-banner");
  if (!s.configured) { banner.textContent = "Isi password admin modem di Pengaturan agar aplikasi bisa login sendiri."; banner.classList.remove("hidden"); }
  else if (s.error) { banner.textContent = s.error; banner.classList.remove("hidden"); }
  else banner.classList.add("hidden");

  const unread = st.unread || 0;
  $("#hdr-unread").textContent = $("#tile-unread").textContent = unread;
  $("#nav-unread").textContent = unread || "";
  $("#hdr-missed").textContent = $("#tile-missed").textContent = s.missed;
  $("#nav-missed").textContent = s.missed || "";

  // panggilan aktif
  const ring = (s.calls || []).find(c => c.incoming && (c.state === "incoming" || c.state === "waiting"));
  const active = (s.calls || []).find(c => c.state === "active");
  const call = ring || active;
  $("#callbar").classList.toggle("hidden", !call);
  if (call) {
    ringingNumber = call.number;
    $("#callbar-title").textContent = ring ? "Panggilan masuk" : "Sedang tersambung";
    $("#callbar-who").textContent = call.name ? `${call.name} · ${call.number}` : (call.number || "Nomor tersembunyi");
    $(".ring").style.animationPlayState = ring ? "running" : "paused";
    $("#btn-hangup").textContent = ring ? "Tolak" : "Tutup";
  }

  let refreshSms = false, refreshCalls = false;
  for (const ev of s.events) {
    if (firstPoll) continue;
    const who = ev.name ? `${ev.name} (${ev.number})` : (ev.number || "nomor tersembunyi");
    if (ev.type === "sms") { addActivity(`SMS dari ${who}: ${ev.text}`); refreshSms = true; }
    if (ev.type === "call_incoming") { addActivity(`Panggilan masuk dari ${who}`); refreshCalls = true; }
    if (ev.type === "call_ended") { addActivity(`Panggilan ${ev.status}: ${who}`); refreshCalls = true; }
  }
  seq = s.seq; firstPoll = false;
  if (refreshSms && current === "messages") loadSms();
  if (refreshCalls && current === "calls") loadCalls();
}
$("#btn-hangup").onclick = async () => { try { await api("call/hangup", {}); toast("Panggilan ditutup"); } catch (e) { toast(e.message, true); } };
$("#btn-call-sms").onclick = () => newSms(ringingNumber);

pollState();
setInterval(pollState, 2000);
loadContacts(true);
if (location.hash.length > 1) go(location.hash.slice(1));
// Aplikasi desktop membuka halaman tertentu lewat alamat (#messages, #ussd, ...) dari ikon taskbar.
window.addEventListener("hashchange", () => { const h = location.hash.slice(1); if (h && h !== current) go(h); });
