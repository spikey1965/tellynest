"use strict";
const $ = s => document.querySelector(s), page = $("#page"), box = $("#player");
let LIB = null, P = null, stopping = null;      // stopping: the last "stop" still on its way, so it counts before the next play

// how Tellynest looks for this profile (Settings → Appearance). Kept on the device too, so the page starts the right colour.
const LOOK0 = {theme: "dark", accent: "#f0a63a", posters: "medium", text: "normal", subs: "box", calm: false, icons: true, ratings: true};
function applyLook(l) {
  l = {...LOOK0, ...(l || {})};
  const d = document.documentElement, set = (k, v) => v ? d.setAttribute("data-" + k, v) : d.removeAttribute("data-" + k);
  set("theme", l.theme === "dark" ? null : l.theme); set("posters", l.posters === "medium" ? null : l.posters); set("text", l.text === "normal" ? null : l.text);
  set("subs", l.subs === "box" ? null : l.subs); set("calm", l.calm ? "on" : null); set("icons", l.icons ? null : "off"); set("ratings", l.ratings ? null : "off");
  d.style.setProperty("--acc", l.accent);
  const meta = document.querySelector('meta[name="theme-color"]'); if (meta) meta.content = {light: "#f7f4ee", black: "#000000"}[l.theme] || "#11151c";
  try { localStorage.setItem("tn-look", JSON.stringify(l)); } catch {}
  return l;
}
try { applyLook(JSON.parse(localStorage.getItem("tn-look") || "null")); } catch { applyLook(null); }
// the left menu: full, or just its icons. Kept on this device only: a phone, a laptop and a TV may each want their own.
function foldMenu(icons) {
  document.documentElement.toggleAttribute("data-menu", false); if (icons) document.documentElement.setAttribute("data-menu", "icons");
  try { localStorage.setItem("tn-menu", icons ? "icons" : "full"); } catch {}
  const b = $("#menufold"); if (b) { b.setAttribute("aria-expanded", String(!icons)); b.setAttribute("aria-label", icons ? "Show the menu names" : "Shrink the menu to icons"); b.title = icons ? "Show the menu names" : "Shrink the menu to icons"; }
}
(() => {
  const top = $("#top"), svg = (d, w = 20) => { const e = document.createElementNS("http://www.w3.org/2000/svg", "svg"); e.setAttribute("viewBox", "0 0 24 24"); e.setAttribute("aria-hidden", "true"); e.innerHTML = d; e.style.width = e.style.height = w + "px"; return e; };
  const fold = h("button", {id: "menufold", type: "button", onclick: () => foldMenu(document.documentElement.getAttribute("data-menu") !== "icons")}, svg('<path d="M15 6l-6 6 6 6"/>'), h("span", {}, "Shrink menu"));
  const find = h("button", {id: "searchicon", type: "button", "aria-label": "Search", title: "Search", onclick: () => { foldMenu(false); $("#search").focus(); }}, svg('<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>', 22));
  top.append(fold); top.insertBefore(find, $("#search"));
  top.querySelectorAll("nav a").forEach(a => { const n = a.querySelector("span")?.textContent; if (n) a.title = n; });
  foldMenu(localStorage.getItem("tn-menu") === "icons");
})();
const look = () => ({...LOOK0, ...(LIB?.menu?.look || {})});
async function saveLook(part) {
  const was = look(), next = {...was, ...part};
  applyLook(next); if (LIB?.menu) LIB.menu.look = next;           // straight away; put back if the server says no
  try { const m = await api("account/look", {look: next}); if (LIB) LIB.menu = m; applyLook(m.look); return true; }
  catch (e) { if (LIB?.menu) LIB.menu.look = was; applyLook(was); toast(e.message); return false; }
}

// h("div.cls", {attrs}, children...): text is always set as text, never as HTML
function h(tag, attrs, ...kids) {
  const [name, ...cls] = tag.split("."), el = document.createElement(name);
  if (cls.length) el.className = cls.join(" ");
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "width%") el.style.width = v + "%";
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat().filter(k => k != null && k !== false));
  return el;
}
async function api(path, body) {
  const r = await fetch("/api/" + path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== "login") { closePlayer(); LIB = null; loginPage(); }
  if (!r.ok) { const e = new Error(typeof d.detail === "string" ? d.detail : "Something went wrong (" + r.status + ")."); e.data = d; e.status = r.status; throw e; }
  return d;
}
const LIBNAMES = {movies: "Films", movie4k: "Films in 4K", tv: "TV shows", tv4k: "TV shows in 4K"};       // the admin can rename them
let toastT;
function toast(t) { const e = $("#toast"); e.textContent = t; e.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => e.hidden = true, 5000); }
const show = (...k) => { page.replaceChildren(...k.flat().filter(Boolean)); page.animate?.([{opacity: 0, transform: "translateY(6px)"}, {opacity: 1, transform: "none"}], {duration: 220, easing: "ease-out"}); };
// a title's logo artwork when there is one, otherwise its name
function titleMark(t, tag = "h1") {
  if (!t.logo) return h(tag, {}, t.title);
  const i = h("img", {src: t.logo, alt: t.title}), n = h(tag + ".logo", {}, i);
  i.addEventListener("error", () => { n.classList.remove("logo"); n.replaceChildren(t.title); });
  return n;
}
const clock = s => { s = Math.max(0, Math.floor(s || 0)); const p = n => String(n).padStart(2, "0"); return (s >= 3600 ? Math.floor(s / 3600) + ":" + p(Math.floor(s % 3600 / 60)) : Math.floor(s / 60)) + ":" + p(s % 60); };
const epName = e => `S${e.season} E${e.ep}${e.ep_end > e.ep ? "–" + e.ep_end : ""}`;

function picture(t, extra) {
  const img = h("img.fade", {src: t.poster, alt: "", loading: "lazy"});
  img.addEventListener("error", () => img.remove()); img.addEventListener("load", () => img.classList.add("in"));
  return h("div.pic", {}, t.title, img, extra);
}
// badges on a poster, like Agregarr's: what's new on the left, picture quality on the right, the score at the bottom
function badges(t, c) {
  const now = Date.now() / 1000, fresh = t.added && now - t.added < 14 * 86400, newEp = !fresh && t.kind === "show" && t.newest && now - t.newest < 7 * 86400;
  const left = [fresh ? h("span.tag.acc", {}, "New") : null, newEp ? h("span.tag.acc", {}, "New episode") : null, t.watched && !c ? h("span.tag", {}, "Watched") : null].filter(Boolean);
  const right = [t.uhd ? h("span.tag", {}, "4K") : null, t.dv ? h("span.tag.dv", {}, "Dolby Vision") : t.hdr ? h("span.tag.dv", {}, "HDR") : null].filter(Boolean);
  return [left.length ? h("div.badges.l", {}, left) : null, right.length ? h("div.badges.r", {}, right) : null, t.rating && !c ? h("span.rate", {}, "★ " + t.rating) : null];
}
function tile(t, c) {
  return h("a.tile", {href: c ? `#/title/${t.id}/${c.season}/${c.ep}` : `#/title/${t.id}`},
    picture(t, [...badges(t, c), h("div.badges.b", {}, dlTag(t.id)), c && c.dur ? h("div.prog", {}, h("i", {"width%": 100 * c.pos / c.dur})) : null]),
    h("div.name", {}, t.title), h("div.sub", {}, c && c.season != null && t.kind === "show" ? epName(c) : t.year || ""));
}

function loginPage(name = "", said = "") {
  $("#top").hidden = true;
  const err = h("p.err", {role: "alert"});
  const u = h("input", {name: "username", autocomplete: "username", autocapitalize: "none", required: true, value: name});
  const lost = h("button.lost", {type: "button", hidden: true, onclick: forgotPage}, "Forgotten your username or password?");
  const p = h("input", {name: "password", type: "password", autocomplete: "current-password", required: true});
  // two-step sign-in, away from home only: asked for after the password
  const code = h("input", {name: "code", autocomplete: "one-time-code", inputmode: "numeric", maxlength: 20, spellcheck: false}), codeL = h("label", {hidden: true}, "Code from your authenticator app", code,
    h("span.sub", {}, "Lost your phone? Type one of your backup codes instead."));
  show(h("form.login", {onsubmit: async e => {
    e.preventDefault(); err.textContent = "";
    try { await api("login", {username: u.value.trim(), password: p.value, ...(codeL.hidden ? {} : {code: code.value.trim()})}); await load(); if (LIB.profile?.others) return whoPage(); route(); }
    catch (x) { if (x.data?.code && codeL.hidden) { codeL.hidden = false; code.focus(); } else err.textContent = x.message; if (!codeL.hidden) code.value = ""; }
  }}, h("img", {src: "/static/icon.svg", width: 56, height: 56, alt: ""}), h("h1", {}, "Sign in to Tellynest"), said ? h("p.good", {role: "status"}, said) : null,
    h("label", {}, "Username or email address", u), h("label", {}, "Password", p), codeL, err, h("button.main", {}, "Sign in"), lost));
  (name ? p : u).focus();
  fetch("/api/forgot").then(r => r.ok ? r.json() : {}).then(d => { lost.hidden = !d.on; }).catch(() => {});       // only when the server can send email
}
// 0.76: the username and a link for a new password, by email. The answer is the same whether or not there's an account
function forgotPage() {
  const mail = h("input", {type: "email", autocomplete: "email", required: true, maxlength: 200}), back = h("button.lost", {type: "button", onclick: () => loginPage()}, "Back to sign in");
  const f = form([h("h1", {}, "Can't sign in?"), h("p.mut", {}, "Type the email address on your account. We'll send your username, and a link to choose a new password."), field("Email address", mail)], "Send the email", async () => {
    await api("forgot", {email: mail.value.trim()});
    show(h("div.login", {role: "status"}, h("h1", {}, "Check your email"), h("p", {}, "If an account uses that address, an email is on its way. The link in it works once, for 30 minutes."),
      h("p.mut", {}, "Nothing after a few minutes? Look in your junk folder, or ask the person who runs this Tellynest."), back)); });
  f.className = "login"; f.append(back); show(f); mail.focus();
}
async function resetPage(token) {
  closePlayer(); $("#top").hidden = true; LIB = null;
  const signIn = (name, said) => { history.replaceState(null, "", "#/"); loginPage(name, said); };
  let d;
  try { d = await api("reset/check", {token}); } catch (e) { return show(h("div.login", {}, h("h1", {}, "New password"), h("p", {}, e.message), h("button.main", {type: "button", onclick: () => signIn()}, "Go to sign in"))); }
  const p = secret("new-password"), p2 = secret("new-password");
  const f = form([h("h1", {}, "New password"), h("p.mut", {}, "For ", h("b", {}, d.username), ". This signs the account out on every device and TV."), h("input", {type: "text", autocomplete: "username", value: d.username, hidden: true}),
    field("New password (10 or more characters)", p), field("New password again", p2)], "Save the new password", async () => {
    if (p.value !== p2.value) throw new Error("The two passwords don't match.");
    const r = await api("reset", {token, password: p.value}); signIn(r.username, "Password changed. Sign in with the new one."); });
  f.className = "login"; show(f); p.focus();
}
async function load() { LIB = await api("library"); applyLook(LIB.menu?.look); tileSize = {small: "s", large: "l"}[look().posters] || "m"; sideMenu(); Object.assign(LIBNAMES, LIB.names); $("#top").hidden = false; $("#livelink").hidden = !LIB.live;
  $("#filmlink").hidden = !LIB.titles.some(t => t.kind === "film"); $("#showlink").hidden = !LIB.titles.some(t => t.kind === "show" && !t.sport); $("#sportlink").hidden = !LIB.titles.some(t => t.sport) && !LIB.live; $("#setlink").hidden = LIB.role !== "admin"; $("#reclink").hidden = !LIB.recs;
  for (const k of ["discover", "calendar"]) { const a = $(`#top nav [data-m="${k}"]`); if (a) a.hidden = kidsOnly(); }
  topRight(); dlStart(); }
const myName = () => LIB.profile?.name || LIB.user, kidsOnly = () => LIB.profile?.limit != null;
// your picture, or the first letter of your name
const avatar = () => LIB.picture ? h("img", {src: "/api/account/picture?v=" + LIB.picture, alt: ""}) : h("span", {"aria-hidden": "true"}, myName()[0].toUpperCase());
const meMenu = open => { const m = $("#memenu"); m.hidden = !open; $("#me").setAttribute("aria-expanded", open); };
function topRight() {
  const b = $("#me"); b.replaceChildren(avatar()); b.title = myName(); b.setAttribute("aria-label", `${myName()}: your account`);
  const many = LIB.profile && (LIB.profile.others || !LIB.profile.main);
  $("#memenu").replaceChildren(...[h("b", {}, myName()), h("a", {href: "#/me", onclick: () => meMenu(false)}, "My profile"), many ? h("button", {onclick: () => whoPage()}, "Switch profile") : null, h("a", {href: "#/account", onclick: () => meMenu(false)}, "Account"),
    h("a", {href: "#/watchlist", onclick: () => meMenu(false)}, "Watchlist"), LIB.trip ? h("a", {href: "#/trip", onclick: () => meMenu(false)}, "Pack for a trip") : null, h("button", {onclick: signOut}, "Sign out")].filter(Boolean));      // replaceChildren would show a gap as "null"
  b.onclick = () => { meMenu($("#memenu").hidden); if (!$("#memenu").hidden) $("#memenu a").focus(); };
}
// ---------- 0.49: download progress (from Radarr/Sonarr, via a job on the NAS) and the bell for "Ready to watch" ----------
const DL = {by_id: {}, by_key: {}, timer: null}, BELL = {items: [], unread: 0};
const dlFor = (id, key) => (id ? DL.by_id[id] : null) || (key ? DL.by_key[key] : null) || null;
function dlPaintOne(e) {
  const b = dlFor(e.dataset.dlid ? +e.dataset.dlid : null, e.dataset.dlkey); e.hidden = !b;
  if (e.classList.contains("dlline")) { const ep = b && b.state === "downloading" && b.n === 1 && b.eps.length ? ` (S${b.eps[0].s} E${b.eps[0].e})` : ""; e.textContent = b ? b.said + ep : ""; return; }
  e.textContent = b ? (b.state === "downloading" ? "⬇ " + b.short : b.short) : ""; e.title = b ? b.said : "";
  e.classList.toggle("dlgo", !!b && b.state === "downloading"); e.style.setProperty("--p", (b ? b.pct : 0) + "%");
}
const dlMark = (cls, id, key) => { const e = h(cls, {"data-dlid": id || "", "data-dlkey": key || ""}); dlPaintOne(e); return e; };
const dlTag = (id, key) => dlMark("span.tag.dlb", id, key), dlLine = (id, key) => dlMark("div.dlline", id, key);
// ---------- 0.52: screen time (profiles inside an account) ----------
const MINS = [["", "No limit"], ["15", "15 minutes"], ["30", "30 minutes"], ["45", "45 minutes"], ["60", "1 hour"], ["90", "1½ hours"], ["120", "2 hours"], ["150", "2½ hours"],
  ["180", "3 hours"], ["240", "4 hours"], ["300", "5 hours"], ["360", "6 hours"]];
const mins = s => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60 ? (m % 60) + " min" : ""}`.trim(); };
function screenCtl(p, me, again) {
  const sel = (v, label) => h("select", {"aria-label": label}, MINS.map(([a, b]) => h("option", {value: a, selected: String(v ?? "") === a}, b)));
  const st = p.screen || {}, wd = sel(st.weekday, `Weekdays for ${p.display}`), we = sel(st.weekend, `Weekends for ${p.display}`);
  const bf = h("input", {type: "time", value: st.bed_from || "", "aria-label": "Bedtime from"}), bt = h("input", {type: "time", value: st.bed_to || "", "aria-label": "Bedtime until"});
  const save = async () => { try { await api(`profiles/${encodeURIComponent(p.name)}/screen`, {weekday: wd.value ? +wd.value : null, weekend: we.value ? +we.value : null, bed_from: bf.value, bed_to: bt.value}); toast("Saved."); again(); } catch (e) { toast(e.message); } };
  const on = st.weekday != null || st.weekend != null || st.bed_from, u = p.today;
  return h("details.screenctl", {open: on || null}, h("summary", {}, "Screen time", on ? h("span.sub", {}, u ? `  ·  ${mins(u.used)} today${u.left != null ? `, ${mins(u.left)} left` : ""}` : "") : h("span.sub", {}, "  ·  off")),
    me.pin ? null : h("p.sub", {}, "Give your own profile a PIN first, so this one can't switch to yours when its time is up."),
    h("div.screengrid", {}, field("Monday to Friday", wd), field("Saturday and Sunday", we), field("Bedtime from", bf), field("until", bt)),
    h("div.acts", {}, h("button.btn", {type: "button", onclick: save}, "Save screen time"), on ? h("button.quiet", {onclick: async () => { try { await api(`profiles/${encodeURIComponent(p.name)}/more`, {}); toast(`30 more minutes for ${p.display} today.`); again(); } catch (e) { toast(e.message); } }}, "+30 minutes today") : null,
      on ? h("button.quiet", {onclick: () => { wd.value = we.value = bf.value = bt.value = ""; save(); }}, "Turn off") : null));
}
// a play that was refused, or a check while playing, says time's up: stop and say so
function timesUp(d) {
  if (document.querySelector("dialog.timesup")) return;
  const pin = h("input", {type: "password", inputmode: "numeric", pattern: "[0-9]*", maxlength: 4, autocomplete: "off", placeholder: "PIN", "aria-label": "Grown-up's PIN"});
  const box = h("dialog.ask.timesup", {"aria-label": d.reason}, h("h2", {}, d.reason),
    d.pin ? [h("p", {}, "A grown-up can add 30 minutes with the account's PIN."), h("div.pinctl", {}, pin, h("button", {onclick: async () => {
      try { await api("screen/more", {pin: pin.value}); box.close(); toast("30 more minutes."); } catch (e) { toast(e.message); pin.value = ""; } }}, "Add 30 minutes"))]
      : h("p", {}, "A grown-up can add time in Account, Who's watching."),
    h("div.acts", {}, h("button.main", {onclick: () => box.close()}, "OK")));
  box.addEventListener("close", () => box.remove()); (document.fullscreenElement || document.body).append(box); box.showModal();
}
function timesUpErr(e) {
  if (!/^(Time's up|It's bedtime)/.test(e.message || "")) return false;
  closePlayer(); api("screen").then(d => timesUp(d.reason ? d : {reason: e.message, pin: d.pin})).catch(() => timesUp({reason: e.message})); return true;
}
let stWarned = "";
setInterval(async () => {
  if (!LIB || !P || isMain() || document.hidden) return;
  let d; try { d = await api("screen"); } catch { return; }
  if (!d.limited) return;
  if (d.reason) { closePlayer(); timesUp(d); return; }
  const mark = new Date().toDateString() + d.extra;
  if (d.left != null && d.left <= 300 && stWarned !== mark) { stWarned = mark; toast(`${Math.max(1, Math.round(d.left / 60))} minutes of screen time left today.`); }
}, 30000);

// ---------- 0.52: Movie night ----------
function nightCard() {
  return h("section.nightcta", {}, h("div", {}, h("b", {}, "Movie night"), h("div.sub", {}, "Can't agree on a film? Everyone says yes or no on their own phone, and the films you all like come up.")),
    h("button.main", {onclick: () => location.hash = "#/night"}, "Start movie night"));
}
// ---------- 0.70: Pack for a trip ----------
const tripButton = id => LIB.trip ? h("a.btn", {href: "#/trip/" + id, title: "Download it to watch without internet"}, "Pack for a trip") : null;
const TRIP = {picked: new Set(), hours: 4, quality: "720"};
const hoursOf = s => { const m = Math.round(s / 60), hh = Math.floor(m / 60); return [hh ? plural(hh, "hour") : "", m % 60 && hh < 10 ? `${m % 60} min` : ""].filter(Boolean).join(" ") || "0 min"; };
async function tripPage(id) {
  const at = location.hash, here = () => location.hash === at && LIB; let d;
  try { d = await api("trip"); } catch (e) { if (here()) show(h("p.empty", {}, e.message)); return; }
  if (!here()) return;
  if (!d.qualities.includes(TRIP.quality)) TRIP.quality = d.qualities[0];
  const by = new Map(LIB.titles.map(t => [t.id, t])), t0 = by.get(+id); if (t0) { TRIP.picked = new Set([t0.id]); if (t0.kind === "film") TRIP.hours = 2; }
  const shown = [...new Set([...(t0 ? [t0.id] : []), ...TRIP.picked, ...LIB.continue.map(c => c.id), ...LIB.watchlist])].filter(i => by.has(i) && !(by.get(i).kind === "film" && by.get(i).watched && !TRIP.picked.has(i))).slice(0, 12);
  const mine = h("div"), picks = h("div.trippicks", {role: "group", "aria-label": "What to take"}), result = h("div", {"aria-live": "polite"});
  const pick = i => { if (!shown.includes(i)) shown.unshift(i); TRIP.picked.has(i) ? TRIP.picked.delete(i) : TRIP.picked.add(i); drawPicks(); result.replaceChildren(); };
  const drawPicks = () => picks.replaceChildren(...(shown.length ? shown.map(i => { const t = by.get(i), on = TRIP.picked.has(i); return h("button.trippick" + (on ? ".on" : ""), {type: "button", "aria-pressed": String(on), onclick: () => pick(i)}, h("b.tpic", {}, h("img", {src: t.poster, alt: "", loading: "lazy", onerror: e => e.target.remove()})), h("span", {}, t.title), h("i", {"aria-hidden": "true"}, on ? "✓" : "")); }) : [h("p.mut", {}, "Type a film or show below to add it.")]));
  const find = h("input", {type: "search", placeholder: "Add a film or show", "aria-label": "Add a film or show", autocomplete: "off"}), found = h("div.tripfound");
  find.oninput = () => { const q = plain(find.value.trim()).split(" "); found.replaceChildren(...(find.value.trim() ? LIB.titles.filter(t => !t.sport && q.every(w => plain(t.title).includes(w))).slice(0, 6) : []).map(t => h("button", {type: "button", onclick: () => { find.value = ""; found.replaceChildren(); if (!TRIP.picked.has(t.id)) pick(t.id); }}, `${t.title}${t.year ? ` (${t.year})` : ""}`))); };
  const seg = (list, key, label) => { const g = h("div.seg", {role: "group", "aria-label": label}, list.map(([v, n]) => h("button", {type: "button", "aria-pressed": String(TRIP[key] === v), onclick: e => { TRIP[key] = v; g.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b === e.currentTarget))); result.replaceChildren(); }}, n))); return g; };
  const work = h("button.main", {type: "button", onclick: async () => {
    if (!TRIP.picked.size) return toast("Pick at least one film or show first.");
    work.disabled = true; result.replaceChildren(h("p.mut", {}, "Working out what fits…"));
    try { const p = await api("trip/plan", {titles: [...TRIP.picked], hours: TRIP.hours, quality: TRIP.quality}); if (here()) drawPlan(p); } catch (e) { result.replaceChildren(h("p.warn", {}, e.message)); }
    work.disabled = false; }}, "See what fits");
  function drawPlan(p) {
    const on = new Set(p.items.map(x => x.file)), sum = h("p.tripsum"), go = h("button.main", {type: "button", onclick: async () => { go.disabled = true;
      try { const r = await api("trip", {files: [...on], quality: TRIP.quality}); toast(`Packing ${plural(r.added, "video")}. You can close this page.`); result.replaceChildren(); d = await api("trip"); if (here()) { drawMine(); mine.scrollIntoView({block: "start"}); } } catch (e) { toast(e.message); go.disabled = false; } }}, "Pack these");
    const add = () => { const l = p.items.filter(x => on.has(x.file)), size = l.reduce((n, x) => n + x.size, 0), over = size > p.room; go.disabled = !l.length || over;
      sum.replaceChildren(h("b", {}, `${plural(l.length, "video")}, ${hoursOf(l.reduce((n, x) => n + x.dur, 0))}, about ${gb(size)}`), h("span.sub" + (over ? ".warn" : ""), {}, over ? p.room < 1e8 ? "  There's no room for more at the moment. Remove something you've packed, or ask an admin." : `  Too much: there's room for ${gb(p.room)}. Untick some or choose 480p.` : "")); };
    if (!p.items.length) return result.replaceChildren(h("p.mut", {}, p.skipped.length ? `${p.skipped[0].title}: ${p.skipped[0].why}` : "There's nothing left to watch in those, or it's packed already."));
    result.replaceChildren(h("ul.lines.triplist", {}, p.items.map(x => { const b = h("input", {type: "checkbox", "aria-label": x.title}); b.checked = true; b.onchange = () => { b.checked ? on.add(x.file) : on.delete(x.file); add(); };
      return h("li", {}, h("label.tick", {}, b, h("span", {}, h("b", {}, x.title), h("span.sub", {}, `${x.name ? "  " + x.name : ""}`))), h("span.sub", {}, `${hoursOf(x.dur)}, about ${gb(x.size)}`)); })),
      p.skipped.length ? h("p.sub", {}, "Left out: " + p.skipped.map(x => `${x.title} (${x.why.replace(/\.$/, "")})`).join(", ")) : "", sum, h("div.acts", {}, go)); add();
  }
  const date = s => new Date(s * 1000).toLocaleDateString("en-GB", {day: "numeric", month: "long"});
  function drawMine() {
    const act = async (x, what, said) => { try { await api(`trip/${x.id}/${what}`, {}); if (what === "watched") load().catch(() => {}); toast(said); d = await api("trip"); if (here()) drawMine(); } catch (e) { toast(e.message); } };
    const left = d.items.filter(x => x.state === "queued" || x.state === "working").length, full = x => h("div", {}, h("b", {}, x.title), h("div.sub", {}, x.state === "ready" ? `Ready, ${gb(x.size)}, ${x.quality}p. Kept until ${date(x.until)}` : x.state === "failed" ? h("span.warn", {}, x.note) : x.state === "queued" ? `Waiting, about ${gb(x.size)}` : x.resting ? "Resting while someone's video needs the server" : `Being made, ${Math.floor(x.part * 100)}%`),
      x.state === "working" ? h("div.prog.line", {}, h("i", {"width%": 100 * x.part})) : null);
    mine.replaceChildren(...(d.items.length ? [h("h2", {}, "Packed"), h("p.mut", {}, left ? `${plural(left, "video")} still to make, one at a time. You can close this page and come back.` : "Everything's ready to download."),
      h("ul.lines.triplist", {}, d.items.map(x => h("li", {}, full(x), h("div.acts", {}, x.state === "ready" ? [h("a.btn.main", {href: `/api/trip/${x.id}/file`, download: ""}, "Download"), h("button", {onclick: () => act(x, "watched", "Marked as watched, and the packed copy is gone.")}, "✓ Watched it")] : null,
        sure(x.state === "ready" ? "Remove" : x.state === "failed" ? "Clear" : "Cancel", "Press again", () => act(x, "remove", "Removed."))))))] : []));
  }
  drawMine(); drawPicks();
  show(h("div.bar", {}, h("h1", {}, "Pack for a trip")), h("div.trip", {}, h("p.mut", {}, "Download films and episodes to watch without internet, on a plane or in the car."), mine,
    d.why ? h("p.warn", {}, d.why) : [h("h2", {}, d.items.length ? "Pack something else" : "What do you want to take?"), h("p.mut", {}, "Shows start from the next episode you haven't seen."), picks, h("div.tripadd", {}, find, found),
      h("h2", {}, "How much?"), seg([[2, "2 hours"], [4, "4 hours"], [8, "8 hours"], [12, "12 hours"]], "hours", "How much"),
      h("h2", {}, "What will you watch on?"), seg([["480", "Phone, 480p"], ["720", "Tablet or laptop, 720p"]].filter(([k]) => d.qualities.includes(k)), "quality", "Size"), h("p.sub", {}, "About 0.7 GB an hour at 480p, and 1.8 GB at 720p."),
      h("div.acts", {}, work), result, h("details.person", {}, h("summary", {}, h("b", {}, "How do I play them?")), h("p", {}, "They're ordinary MP4 videos, with subtitles inside when there are any. On a phone or tablet, download them at home, then open them from your Files or Downloads app. The free VLC app plays them everywhere."), h("p", {}, "Press Watched it when you're back, so Tellynest knows where you've got to."))]));
  while (true) { await new Promise(r => setTimeout(r, 3000)); if (!here()) return; if (document.hidden || mine.contains(document.activeElement) || mine.querySelector("[data-sure]") || !d.items.some(x => x.state === "queued" || x.state === "working")) continue; try { d = await api("trip"); if (here()) drawMine(); } catch { /* next time */ } }
}

async function nightPage(id) {
  if (id) return nightVote(id);
  const at = location.hash; let d;
  try { d = await api("nights"); } catch (e) { return show(h("div.bar", {}, h("h1", {}, "Movie night")), h("p.empty", {}, e.message)); }
  if (location.hash !== at) return;
  const boxes = d.choices.map(p => { const me = p.name.toLowerCase() === LIB.user.toLowerCase(), b = h("input", {type: "checkbox", value: p.name, checked: me || null, disabled: me || null});
    return h("label.tick", {}, b, " " + p.display + (me ? " (you)" : p.mine ? "" : " (another account)")); });
  const genre = h("select", {"aria-label": "Genre"}, [h("option", {value: ""}, "Any"), ...d.genres.map(g => h("option", {value: g}, g))]);
  const len = h("select", {"aria-label": "Length"}, [["0", "Any length"], ["100", "Up to 1 hour 40"], ["120", "Up to 2 hours"], ["150", "Up to 2½ hours"]].map(([v, n]) => h("option", {value: v}, n)));
  const go = async () => { const people = boxes.map(l => l.querySelector("input")).filter(b => b.checked && !b.disabled).map(b => b.value);
    try { const r = await api("nights", {people, genre: genre.value, most: +len.value}); location.hash = "#/night/" + r.id; } catch (e) { toast(e.message); } };
  show(h("div.bar", {}, h("h1", {}, "Movie night")), h("div.night", {},
    d.mine.length ? [h("h2", {}, "Carry on"), h("ul.lines", {}, d.mine.map(n => h("li", {}, h("div", {}, h("b", {}, `Started ${ago(n.made)}`), h("div.sub", {}, `${n.people} people`)),
      h("div.acts", {}, h("button", {onclick: () => location.hash = "#/night/" + n.id}, "Open")))))] : null,
    h("h2", {}, "Start one"), h("p.mut", {}, "Pick who's watching. Everyone opens the link on their own phone, at home, and says yes or no to each film. Only films all of you can watch are in it."),
    h("div.nightpicks", {}, boxes), h("div.screengrid", {}, field("Genre", genre), field("Length", len)), h("div.acts", {}, h("button.main", {onclick: go}, "Start movie night"))));
}
async function nightVote(id) {
  const at = location.hash; let d;
  try { d = await api("nights/" + id); } catch (e) { return show(h("div.bar", {}, h("h1", {}, "Movie night")), h("p.empty", {}, e.message), h("p", {}, h("a", {href: "#/night"}, "Start a new one"))); }
  if (location.hash !== at) return;
  const link = location.origin + location.pathname + "#/night/" + id, left = d.items.filter(x => !(x.id in d.mine));
  const share = h("div.nightshare", {}, h("div.sub", {}, "Everyone opens this on their own phone:"), h("code", {}, link),
    h("button.quiet", {onclick: async () => { try { await navigator.clipboard.writeText(link); toast("Link copied."); } catch { toast(link); } }}, "Copy link"));
  const who = h("p.sub", {}, d.people.map(p => `${p.name}: ${p.voted === p.of ? "done" : `${p.voted} of ${p.of}`}`).join("  ·  "));
  if (left.length) {
    const f = left[0], vote = async yes => { try { await api(`nights/${id}/vote`, {title: f.id, yes}); } catch (e) { toast(e.message); } nightVote(id); };
    const card = h("div.nightcard", {}, h("img.nightpic", {src: `/api/art/${f.id}/poster`, alt: ""}), h("div", {}, h("h2", {}, f.title),
      h("div.sub", {}, [f.year, f.cert, f.runtime ? f.runtime + " min" : null, f.genres.join(", ")].filter(Boolean).join("  ·  ")), h("p", {}, f.overview)));
    let x0 = null; card.addEventListener("pointerdown", e => { x0 = e.clientX; }); card.addEventListener("pointerup", e => { if (x0 != null && Math.abs(e.clientX - x0) > 90) vote(e.clientX > x0); x0 = null; });
    return show(h("div.bar", {}, h("h1", {}, "Movie night"), h("span.mut", {}, `${d.items.length - left.length + 1} of ${d.items.length}`)),
      h("div.night", {}, card, h("div.nightvote", {}, h("button.no", {onclick: () => vote(false)}, "No"), h("button.main", {onclick: () => vote(true)}, "Yes")), who, share));
  }
  const by = new Map(d.items.map(x => [x.id, x]));
  const line = (x, sub) => h("li.nightres", {}, h("img.nightthumb", {src: `/api/art/${x.id}/poster`, alt: ""}), h("div", {}, h("b", {}, x.title), h("div.sub", {}, sub)),
    h("div.acts", {}, h("button.main", {onclick: () => location.hash = "#/title/" + x.id}, "Open")));
  const most = d.most.filter(m => !d.everyone.includes(m.id));
  show(h("div.bar", {}, h("h1", {}, "Movie night")), h("div.night", {}, who,
    h("h2", {}, "Everyone said yes"), d.everyone.length ? h("ul.lines", {}, d.everyone.map(i => line(by.get(i), [by.get(i).year, by.get(i).runtime ? by.get(i).runtime + " min" : null].filter(Boolean).join("  ·  ")))) : h("p.mut", {}, "No film has a yes from everyone yet."),
    most.length ? [h("h2", {}, "Most yes"), h("ul.lines", {}, most.map(m => line(by.get(m.id), "Yes from " + m.yes.join(", "))))] : null, share));
  if (d.people.some(p => p.voted < p.of)) setTimeout(() => { if (location.hash === at) nightVote(id); }, 5000);
}

// ---------- 0.50: "Something's wrong" ----------
const REASONS = [["noplay", "Won't play"], ["language", "Wrong language"], ["sync", "Sound out of sync"], ["picture", "Bad picture"],
  ["wrong", "Wrong film or episode"], ["subs", "Subtitles wrong or missing"], ["other", "Something else"]];
const RSTATE = {open: "Reported", fixing: "Being fixed", fixed: "Fixed, play it again", dismissed: "Looked at"};
function reportBox(file, what, after) {
  const plain = "Anything else? (you can leave this empty)";
  const note = h("textarea", {rows: 2, maxlength: 300, placeholder: plain, "aria-label": "More about it"}), send = h("button.main", {type: "submit", disabled: true}, "Send");
  const picks = REASONS.map(([k, n]) => h("label.tick", {}, h("input", {type: "radio", name: "why", value: k, onchange: () => { send.disabled = false; note.placeholder = k === "other" ? "What's wrong?" : plain; }}), n));
  const form = h("form", {onsubmit: async e => {
    e.preventDefault(); const why = form.querySelector("input[name=why]:checked")?.value; if (!why) return; send.disabled = true;
    try { await api("report", {file: file.id, reason: why, note: note.value}); box.close(); toast("Thanks, it's been reported."); after?.(); } catch (x) { toast(x.message); send.disabled = false; } }},
    h("div.rpicks", {role: "radiogroup", "aria-label": "What's wrong?"}, picks), note, h("div.acts", {}, send, h("button.quiet", {type: "button", onclick: () => box.close()}, "Cancel")));
  const box = h("dialog.ask", {"aria-label": "Report an issue"}, h("h2", {}, "Report an issue"), h("div.sub", {}, what), form);
  box.addEventListener("close", () => box.remove()); box.addEventListener("click", e => { if (e.target === box) box.close(); });
  (document.fullscreenElement || document.body).append(box); box.showModal();
}
// on a title page: "You reported S3 E7: Won't play · Being fixed"
function reportsLine(t) {
  const el = h("div.rline", {hidden: true});
  el.reload = () => api("reports/mine/" + t.id).then(d => {
    el.replaceChildren(...d.items.slice(0, 3).map(r => h("div", {}, `You reported ${r.season != null ? `S${r.season} E${r.ep}` : "this"}: ${r.reason} · `, h("b", {}, RSTATE[r.state] || r.state),
      r.state === "dismissed" && r.reply ? ` (${r.reply})` : null))); el.hidden = !d.items.length; }).catch(() => {});
  el.reload(); return el;
}
async function dlLoad() { try { const d = await api("downloads"); DL.by_id = d.by_id; DL.by_key = d.by_key; document.querySelectorAll("[data-dlkey]").forEach(dlPaintOne); } catch {} }
async function bellLoad() { try { const d = await api("notices"); BELL.items = d.items; BELL.unread = d.unread; bellDraw(); } catch {} }
function dlStart() {
  dlLoad(); bellLoad();
  if (!DL.timer) DL.timer = setInterval(() => { if (LIB && !document.hidden) { dlLoad(); bellLoad(); } }, 30000);
}
const bellMenu = open => { const m = $("#bellmenu"), b = $("#bell"); if (!m) return; m.hidden = !open; b.setAttribute("aria-expanded", String(open)); };
function bellDraw() {
  let b = $("#bell");
  if (!b) {
    b = h("button.cbtn", {id: "bell", type: "button", "aria-haspopup": "true", "aria-expanded": "false", "aria-controls": "bellmenu"});
    $("#me").before(b, h("div.menu", {id: "bellmenu", hidden: true}));
    b.onclick = async () => { const open = $("#bellmenu").hidden; meMenu(false); bellMenu(open);
      if (open && BELL.unread) { BELL.unread = 0; bellDot(); api("notices/seen", {}).catch(() => {}); } };
  }
  const ago = s => { const m = Math.round((Date.now() / 1000 - s) / 60); return m < 1 ? "just now" : m < 60 ? m + " min ago" : m < 1440 ? Math.round(m / 60) + " h ago" : new Date(s * 1000).toLocaleDateString("en-GB", {day: "numeric", month: "short"}); };
  if (!b.firstChild) b.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20a2 2 0 0 0 4 0"/></svg>';
  bellDot();
  $("#bellmenu").replaceChildren(h("b", {}, "Notices"), ...(BELL.items.length ? BELL.items.map(n => h(n.title_id || n.link ? "a" : "span", {class: "bellitem" + (n.seen ? "" : " new"), href: n.title_id ? "#/title/" + n.title_id : n.link || null, onclick: () => bellMenu(false)},
    h("span", {}, n.text), h("span.sub", {}, ago(n.at)))) : [h("p.sub.bellnone", {}, "Nothing new. When something you asked for or put on your watchlist arrives, it shows up here.")]));
}
function bellDot() { const b = $("#bell"); if (!b) return; b.querySelector(".bdot")?.remove(); if (BELL.unread) b.append(h("span.bdot", {"aria-hidden": "true"}));
  b.setAttribute("aria-label", BELL.unread ? `Notices: ${BELL.unread} new` : "Notices"); b.title = b.getAttribute("aria-label"); }
addEventListener("click", e => { if (!e.target.closest("#bell,#bellmenu")) bellMenu(false); });
addEventListener("hashchange", () => bellMenu(false));
addEventListener("keydown", e => { if (e.key === "Escape" && $("#bellmenu") && !$("#bellmenu").hidden) { bellMenu(false); $("#bell").focus(); } });
async function signOut() { meMenu(false); closePlayer(); await api("logout", {}).catch(() => {}); LIB = null; history.replaceState(null, "", "#/"); loginPage(); }
addEventListener("click", e => { if (!e.target.closest("#topright")) meMenu(false); });
addEventListener("keydown", e => { if (e.key === "Escape" && !$("#memenu").hidden) { meMenu(false); $("#me").focus(); } });
// made small and square here, so only a little picture is ever sent
// a poster chosen by hand: cut to 2:3 from the middle, 600 x 900
async function posterFrom(file) {
  const i = await createImageBitmap(file).catch(() => { throw new Error("That picture can't be read. Try a JPG or PNG."); });
  const w = Math.min(i.width, i.height * 2 / 3), hh = w * 3 / 2, c = h("canvas", {width: 600, height: 900});
  c.getContext("2d").drawImage(i, (i.width - w) / 2, (i.height - hh) / 2, w, hh, 0, 0, 600, 900);
  return c.toDataURL("image/jpeg", .88).split(",")[1];
}
function posterButtons(t, again) {
  if (LIB.role !== "admin") return [];
  const save = async data => { try { await api(`art/${t.id}/poster`, {picture: data}); await load(); again(); toast(data ? "New poster saved." : "Back to the original poster."); } catch (e) { toast(e.message); } };
  const pick = h("input", {type: "file", accept: "image/jpeg,image/png,image/webp", hidden: true, onchange: async () => { const f = pick.files[0]; pick.value = ""; if (f) try { await save(await posterFrom(f)); } catch (e) { toast(e.message); } }});
  return [h("button.quiet", {type: "button", onclick: () => pick.click()}, "Change poster"), t.own_poster ? h("button.quiet", {type: "button", onclick: () => save("")}, "Use the original") : null, pick];
}
// 0.67: put your picture where you want it in the circle. Gives the square to save, or null when it's cancelled
async function placePicture(file) {
  const i = await createImageBitmap(file).catch(() => { throw new Error("That picture can't be read. Try a JPG or PNG."); });
  const side = Math.min(i.width, i.height), c = h("canvas", {width: 480, height: 480, tabindex: 0, role: "img", "aria-label": "Your picture. Drag it, or use the arrow keys to move it and plus or minus to zoom."});
  let x = i.width / 2, y = i.height / 2, zoom = 1;                                  // the point of the picture that's in the middle of the circle
  const draw = to => { const n = to.width, k = side / zoom, g = to.getContext("2d"); g.fillStyle = "#1c2430"; g.fillRect(0, 0, n, n); g.imageSmoothingQuality = "high"; g.drawImage(i, x - k / 2, y - k / 2, k, k, 0, 0, n, n); };
  const slide = h("input", {type: "range", min: 1, max: 4, step: .01, value: 1, "aria-label": "Zoom", oninput: () => put(x, y, +slide.value)});
  function put(nx, ny, nz) { zoom = Math.max(1, Math.min(4, nz)); const half = side / zoom / 2; x = Math.max(half, Math.min(i.width - half, nx)); y = Math.max(half, Math.min(i.height - half, ny)); slide.value = zoom; draw(c); }
  const on = new Map(), per = () => side / zoom / c.clientWidth, apart = () => { const [a, b] = [...on.values()]; return Math.hypot(a.x - b.x, a.y - b.y) || 1; };
  c.onpointerdown = e => { if (on.size < 2) { c.setPointerCapture(e.pointerId); on.set(e.pointerId, {x: e.clientX, y: e.clientY}); } };
  c.onpointermove = e => {
    const p = on.get(e.pointerId); if (!p) return;
    const was = on.size === 2 ? apart() : 0, dx = e.clientX - p.x, dy = e.clientY - p.y, share = on.size; p.x = e.clientX; p.y = e.clientY;
    put(x - dx * per() / share, y - dy * per() / share, was ? zoom * apart() / was : zoom);
  };
  c.onpointerup = c.onpointercancel = e => on.delete(e.pointerId);
  c.addEventListener("wheel", e => { e.preventDefault(); put(x, y, zoom * (e.deltaY < 0 ? 1.08 : 1 / 1.08)); }, {passive: false});
  c.onkeydown = e => { const s = side / zoom / 20, k = {ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, -s], ArrowDown: [0, s]}[e.key];
    if (k) put(x - k[0], y - k[1], zoom); else if (e.key === "+" || e.key === "=") put(x, y, zoom * 1.1); else if (e.key === "-") put(x, y, zoom / 1.1); else return; e.preventDefault(); };
  return new Promise(done => {
    let got = null;
    const save = () => { const o = h("canvas", {width: 192, height: 192}); draw(o); got = o.toDataURL("image/jpeg", .85).split(",")[1]; box.close(); };
    const box = h("dialog.ask.placepic", {"aria-label": "Move your picture"}, h("h2", {}, "Move your picture"), h("div.sub", {}, "Drag it where you want it."), c,
      h("label", {}, h("span", {}, "Zoom"), slide), h("div.acts", {}, h("button.main", {onclick: save}, "Save"), h("button", {onclick: () => box.close()}, "Cancel")));
    box.addEventListener("close", () => { box.remove(); i.close(); done(got); }); document.body.append(box); box.showModal(); put(x, y, 1); c.focus({preventScroll: true});
  });
}
function picturePart() {
  const face = h("div.face.mine", {}, avatar()), said = h("p.err", {role: "alert"}), off = h("button.quiet", {hidden: !LIB.picture, onclick: () => save("")}, "Remove");
  const save = async data => { said.textContent = ""; try { LIB.picture = (await api("account/picture", {picture: data})).picture; topRight(); face.replaceChildren(avatar()); off.hidden = !LIB.picture; toast(LIB.picture ? "Picture saved." : "Picture removed."); } catch (e) { said.textContent = e.message; } };
  const pick = h("input", {type: "file", accept: "image/jpeg,image/png,image/webp", hidden: true, onchange: async () => { const f = pick.files[0]; pick.value = ""; if (f) try { { const d = await placePicture(f); if (d) await save(d); } } catch (e) { said.textContent = e.message; } }});
  const kind = !LIB.profile || LIB.profile.main ? (LIB.role === "admin" ? "Admin account" : "Viewer account") : kidsOnly() ? `Profile, up to age ${AGE[LIB.profile.limit]}` : "Profile";
  return [h("div.who", {}, face, h("div", {}, h("h1", {}, myName()), h("p.mut", {}, kind), h("div.acts", {}, h("button.btn", {type: "button", onclick: () => pick.click()}, "Change picture"), off), pick)), said];
}

function home() {
  const recent = k => LIB.titles.filter(t => t.kind === k).sort((a, b) => b.added - a.added).slice(0, 20);
  if (!LIB.titles.length && LIB.live && !LIB.scan.running) { location.replace("#/live"); return; }
  if (!LIB.titles.length) {
    show(h("p.empty", {}, LIB.scan.running ? "Reading your media folders. This page refreshes when it's done." : LIB.role === "admin" ? "No films or TV shows were found in the media folders. " + (LIB.scan.error || "") : "There's nothing shared with your account yet. Ask the person who invited you."));
    if (LIB.scan.running) setTimeout(async () => { if (LIB && location.hash.length < 3) { await load(); route(); } }, 2000);
    return;
  }
  homeRows(recent);
}
// a row that slides sideways: arrows for a mouse, swipe on a phone or tablet
function slider(name, items, o = {}) {
  if (!items.length) return null;
  const r = h("div.row" + (o.wide ? ".wide" : "") + (o.cls ? "." + o.cls : ""), {}, items), go = d => r.scrollBy({left: d * r.clientWidth * .9, behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth"});
  const L = h("button.arrow", {"aria-label": "Back: " + name, onclick: () => go(-1)}, "‹"), R = h("button.arrow", {"aria-label": "More: " + name, onclick: () => go(1)}, "›"), arrows = h("span.arrows", {}, L, R);
  const upd = () => { arrows.hidden = r.scrollWidth <= r.clientWidth + 2; L.disabled = r.scrollLeft < 4; R.disabled = r.scrollLeft + r.clientWidth > r.scrollWidth - 4; };
  r.addEventListener("scroll", upd, {passive: true}); new ResizeObserver(upd).observe(r);
  return h("section.shelf", {"aria-label": name}, h("div.shelfhead", {}, h("h2", {}, name), o.all ? h("a.quietlink", {href: o.all, onclick: o.before, "aria-label": "See all: " + name}, "See all") : null, arrows), r);
}
// the episode (or film) to carry on with
const upNext = t => t.items.find(i => i.pos) || t.items.find(i => i.season && !i.done) || t.items[0];
async function playNow(c) {
  try { const t = await api("title/" + c.id), it = t.items.find(i => i.season === c.season && (i.ep === c.ep || i.ep <= c.ep && i.ep_end >= c.ep)) || upNext(t); openPlayer(t, it, it.files[0], it.pos); } catch (e) { toast(e.message); }
}
function wideCard(label, img, art, name, sub, pct, go, href, more) {
  if (img) img.addEventListener("error", () => img.remove());
  return h("div.card", {}, h("button.pic.land", {"aria-label": label, onclick: go}, art, img, h("span.go", {"aria-hidden": "true"}, "▶"), pct == null ? null : h("div.prog", {}, h("i", {"width%": pct}))), more,
    href ? h("a.name", {href}, name) : h("div.name", {}, name), h("div.sub", {}, sub));
}
// admins: which seasonal rows on Home this title is in
function seasonPick(t) {
  const box = h("section.seasonpick", {"aria-label": "Seasonal rows"});
  const draw = list => box.replaceChildren(h("h2", {}, "Seasonal rows on Home"),
    h("p.mut", {}, "Found from TMDB keywords and genres. Press one to put this in it or take it out."),
    h("div.chips", {}, list.map(x => h("button", {type: "button", "aria-pressed": String(x.on), onclick: () => send({season: x.season, on: !x.on})}, x.name + (x.hand ? " (your choice)" : "")))),
    list.some(x => x.hand) ? h("button.quiet", {type: "button", onclick: () => Promise.all(list.filter(x => x.hand).map(x => api(`title/${t.id}/season`, {season: x.season, on: null}))).then(r => draw(r.at(-1).seasons)).catch(e => toast(e.message))}, "Back to the usual rules") : "");      // 0.56: was null, which showed as the word "null"
  const send = async b => { try { draw((await api(`title/${t.id}/season`, b)).seasons); } catch (e) { toast(e.message); } };
  draw(t.seasons);
  return box;
}
// an episode in a seasonal row, like "Merry Christmas, Mr. Bean"
function seasonEp(e) {
  const pic = h("img", {src: `/api/art/${e.id}/e${e.season}x${e.ep}`, alt: "", loading: "lazy"});
  pic.addEventListener("error", () => { if (!pic.dataset.wide) { pic.dataset.wide = 1; pic.src = `/api/art/${e.id}/wide`; } }, {once: false});
  const card = wideCard(`Play ${e.show}, ${e.name}`, null, pic, e.name, `${e.show}  ·  S${e.season} E${e.ep}`, null, () => playNow(e), `#/title/${e.id}/${e.season}/${e.ep}`);
  return card;
}
function contCard(t, c) {
  const ep = t.kind === "show" ? epName(c) : "", left = c.dur ? Math.max(1, Math.round((c.dur - c.pos) / 60)) + " min left" : "Up next";
  return wideCard(`${c.dur ? "Resume" : "Play"} ${t.title} ${ep}`.trim(), h("img", {src: `/api/art/${t.id}/wide`, alt: "", loading: "lazy"}), t.title, t.title, [ep, left].filter(Boolean).join("  ·  "), c.dur ? 100 * c.pos / c.dur : null, () => playNow(c), "#/title/" + t.id + (ep ? `/${c.season}/${c.ep}` : ""),
    h("button.more", {"aria-label": `More for ${t.title}`, title: "More", "aria-haspopup": "true", onclick: e => contMenu(e.currentTarget, t, c)}, "⋮"));
}
// mark watched or unwatched, straight from Continue watching
function contMenu(by, t, c) {
  const open = $("#cardmenu"), same = open?.by === by; open?.remove(); if (same) return;
  const ep = t.kind === "show", set = async (done, said, whole = false) => { m.remove(); try { await api("watched/" + t.id, {season: c.season, ep: c.ep, done, keep: !done, whole}); await load(); route(); toast(said); } catch (e) { toast(e.message); } };
  const m = h("div.menu", {id: "cardmenu"}, h("b", {}, t.title + (ep ? "  ·  " + epName(c) : "")),
    h("button", {onclick: () => set(true, ep ? "Marked as watched. The next episode takes its place, if there is one." : "Marked as watched.")}, "Mark watched"),
    h("button", {onclick: async () => { m.remove(); try { await api(`continue/${t.id}/remove`, {}); await load(); route(); toast("Removed. Your place is kept, and it comes back when you next play it."); } catch (e) { toast(e.message); } }}, "Remove from Continue watching"));
  m.by = by; $("#toast").hidden = true; document.body.append(m);
  const r = by.getBoundingClientRect(), w = m.offsetWidth, tall = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8)) + "px"; m.style.top = Math.max(8, r.bottom + tall + 8 > innerHeight ? r.top - tall - 6 : r.bottom + 6) + "px";
  m.querySelector("button").focus({preventScroll: true});
}
const noCardMenu = () => $("#cardmenu")?.remove();
addEventListener("click", e => { if (!e.target.closest("#cardmenu,.more")) noCardMenu(); });
addEventListener("scroll", noCardMenu, {passive: true, capture: true});
addEventListener("resize", noCardMenu);
addEventListener("keydown", e => { const m = $("#cardmenu"); if (e.key === "Escape" && m) { m.remove(); m.by.focus(); } });
const chanCard = (c, t) => wideCard(`Watch ${c.name}${c.now ? ": " + c.now.title : ""}`, c.logo ? h("img.logo", {src: c.logo, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}) : null, c.logo ? "" : c.name,
    c.now ? c.now.title : c.name, c.now ? `${c.name}  ·  until ${hm(c.now.stop)}` : "No guide for this channel", c.now ? Math.min(100, 100 * (t - c.now.start) / (c.now.stop - c.now.start)) : null, () => openLive(c));
// the channels this person had on for a couple of minutes or more, newest first
const recentChans = () => slider("Recently watched channels", live.list.filter(c => c.seen).sort((a, b) => b.seen - a.seen).slice(0, 12).map(c => chanCard(c, Date.now() / 1000)), {wide: true, all: "#/live"}) || h("section", {hidden: true});
function onNow() {
  const favs = live.list.filter(c => c.fav), l = (favs.length ? favs : live.list.filter(c => c.now)).slice(0, 20), t = Date.now() / 1000;
  return slider(favs.length ? "On now: your favourites" : "On now", l.map(c => chanCard(c, t)), {wide: true, all: "#/live"}) || h("section", {hidden: true});
}
function feature(picks) {
  const box = h("section.feat", {"aria-label": "Featured"}), dots = h("div.dots"), cache = {};
  let cur = 0;
  const open = async n => {
    const p = picks[n]; let t; cur = n;
    try { t = cache[p.id] ||= await api("title/" + p.id); } catch { return; }
    const it = upNext(t), f = it.files[0], show_ = t.kind === "show", img = h("img.back", {src: t.fanart + "?small=1", alt: ""}); img.addEventListener("error", () => img.remove());
    dots.replaceChildren(...picks.map((x, i) => h("button", {"aria-label": x.title, "aria-current": i === n ? "true" : null, onclick: () => open(i).then(() => dots.children[i]?.focus())})));
    box.replaceChildren(img, h("div.feattext", {}, h("div.kick", {}, show_ ? "New on TV" : "New film"), titleMark(t),
      h("div.facts", {}, [t.year, !show_ && t.runtime ? t.runtime + " min" : null, t.cert, t.rating ? "★ " + t.rating : null, t.genres.slice(0, 3).join(", ")].filter(Boolean).join("  ·  ")), h("p", {}, t.overview),
      h("div.acts", {}, h("button.main", {onclick: () => it.pos ? openPlayer(t, it, f, it.pos) : playFilm(t, it, f)}, (it.pos ? "Resume" : "Play") + (show_ ? " " + epName(it) : "")), h("a.btn", {href: "#/title/" + t.id}, "More info"))), dots);
  };
  if (picks.length) open(0);
  turns(box, picks.length, () => open((cur + 1) % picks.length));
  return picks.length ? box : null;
}
// moves on by itself, unless someone's looking at it, using it, watching something, or would rather nothing moved
function turns(box, n, next) {
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  if (n > 1) { const timer = setInterval(() => { if (!box.isConnected) return clearInterval(timer);
    if (P || document.hidden || still.matches || look().calm || box.matches(":hover") || box.contains(document.activeElement)) return; next(); }, 9000); }
}
async function homeRows(recent) {
  const at = location.hash, rows = homeRowsOn(), get = (on, path, none) => on ? api(path).catch(() => none) : none;
  const [, because, season, sp] = await Promise.all([LIB.live ? liveLoad().catch(() => { live.list = []; }) : 0, get(rows.includes("because"), "home/because", []), get(rows.includes("season"), "home/season", {}), get(LIB.live && rows.includes("sport"), "live/sport", null)]);
  if (location.hash !== at || P || !LIB) return;
  const nf = recent("film").filter(t => !t.watched), ns = recent("show");
  const tvRows = [["recent", recentChans], ["onnow", onNow]].filter(([k]) => LIB.live && rows.includes(k)).map(([k, make]) => ({k, make, el: make()})), tvRow = k => tvRows.find(r => r.k === k)?.el;
  const by = new Map(LIB.titles.map(t => [t.id, t]));
  const make = {banner: () => feature([nf[0], ns[0], nf[1], ns[1], nf[2]].filter(Boolean)), continue: () => contShelf(), watchlist: () => slider("Watchlist", saved().slice(0, 20), {all: "#/watchlist"}), recent: () => tvRow("recent"), onnow: () => tvRow("onnow"), sport: () => sportRow(sp), night: () => nightCard(),
    because: () => because.map(b => slider("Because you watched " + b.title, poster(b.items.map(i => by.get(i)).filter(t => t && !t.watched).slice(0, 20)))),
    season: () => season.season ? [slider(season.name, poster(season.films.map(i => by.get(i)).filter(Boolean))),
      slider(season.episodes_name || "", season.episodes.map(e => seasonEp(e)), {wide: true})] : null,
    newfilms: () => newShelf("film"), newtv: () => newShelf("show"), soon: () => soonShelf(), rated: () => ratedShelf("film"), genres: () => genreShelves("film", 1)};
  show(rows.map(r => make[r]?.()).flat(), h("p.sub.homefoot", {}, LIB.role === "admin" ? [`${LIB.scan.titles} titles, ${LIB.scan.files} files. `, h("button.quiet", {onclick: rescan}, "Rescan library"), " "] : null,
    h("a.quietlink", {href: "#/account/home"}, "Change this page")));
  if (!tvRows.length) return;
  clearInterval(live.timer);
  live.timer = setInterval(async () => { if (!tvRows[0].el.isConnected || !LIB) return clearInterval(live.timer); if (P || document.hidden || tvRows.some(r => r.el.contains(document.activeElement))) return; try { await liveLoad(); } catch { return; }
    for (const r of tvRows) { const x = r.el.querySelector(".row")?.scrollLeft || 0, n = r.make(); r.el.replaceWith(n); r.el = n; if (n.querySelector(".row")) n.querySelector(".row").scrollLeft = x; } }, 60000);
}
// what's known about the release, soonest first
function soonWhen(t) {
  const n = new Date(), p = x => String(x).padStart(2, "0"), today = `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}`;
  const nice = s => s === today ? "today" : new Date(s + "T12:00").toLocaleDateString("en-GB", {day: "numeric", month: "short", ...(s.slice(0, 4) === today.slice(0, 4) ? {} : {year: "numeric"})});
  if (t.kind === "show") return t.home ? [(t.home >= today ? "Starts " : "Started ") + nice(t.home)] : [];
  const home = t.home ? t.home >= today ? "At home " + nice(t.home) : "Out now" : null, cinema = t.cinema ? t.cinema > today ? "In cinemas " + nice(t.cinema) : home === "Out now" ? null : "In cinemas now" : null;
  return t.cinema > today ? [cinema, home].filter(Boolean) : [home, cinema].filter(Boolean);
}
function soonPage(id) {
  const t = LIB.soon.find(x => x.id === +id);
  if (!t) return show(h("p.empty", {}, "That one isn't coming soon any more. It may already be in the library."));
  const f = {id: t.file}, it = {season: 0, ep: 0, files: [f]};
  show(backBtn(), h("section.hero", {}, picture(t), h("div", {}, h("h1", {}, t.title), h("div.mut", {}, [t.year, t.cert, t.runtime && t.kind === "film" ? t.runtime + " min" : null, t.genres.slice(0, 3).join(", ")].filter(Boolean).join("  ·  ")), h("div.mut", {}, soonWhen(t).join("  ·  ") || "No release date yet")),
    h("div.long", {}, h("p", {}, t.overview || "No description yet."), h("div.acts", {}, h("button.main", {onclick: () => openPlayer({title: t.title, year: "Trailer", kind: "film", items: [it]}, it, f, 0)}, "Play trailer"), listButton(t.id)))));
}
// each person's own list of what to watch, newest first; it may hold things that are still coming soon
const saved = () => { const by = new Map([...LIB.soon.map(t => [t.id, soonTile(t)]), ...LIB.titles.map(t => [t.id, tile(t)])]); return [...LIB.watchlist.map(i => by.get(i)).filter(Boolean), ...(LIB.watchlist_more || []).map(t => dTile(t))]; };
function listButton(id) {
  const on = () => LIB.watchlist.includes(id), b = h("button", {onclick: async () => { const add = !on(); b.disabled = true;
    try { await api("watchlist/" + id, {on: add}); LIB.watchlist = LIB.watchlist.filter(i => i !== id); if (add) LIB.watchlist.unshift(id); toast(add ? "Added to your watchlist." : "Removed from your watchlist."); } catch (e) { toast(e.message); } b.disabled = false; draw(); }}), draw = () => b.textContent = on() ? "Remove from watchlist" : "Add to watchlist";
  draw(); return b;
}
// ---------- own lists: any number, named by the person, e.g. "Christmas films" or "For the kids" ----------
const titleById = id => LIB.titles.find(t => t.id === id);
async function listCall(path, body) { const d = await api(path, body); LIB.lists = d.lists; return d; }
function addToList(id) {
  const pop = h("div.listpop", {hidden: true, role: "dialog", "aria-label": "Add to a list"});
  // fixed to the screen, so the title's backdrop can't cut it off
  const place = () => { const r = btn.getBoundingClientRect(), w = Math.min(320, innerWidth - 16); pop.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px"; pop.style.width = w + "px";
    const below = innerHeight - r.bottom; if (below > 260 || below > r.top) { pop.style.top = r.bottom + 8 + "px"; pop.style.bottom = ""; } else { pop.style.bottom = innerHeight - r.top + 8 + "px"; pop.style.top = ""; } };
  const close = () => { pop.hidden = true; document.removeEventListener("click", outside, true); removeEventListener("scroll", onScroll, true); removeEventListener("resize", close); }, outside = e => { if (!wrap.contains(e.target)) close(); }, onScroll = e => { if (!pop.contains(e.target)) close(); };
  const draw = () => {
    const name = h("input", {type: "text", maxlength: 60, placeholder: "New list name", "aria-label": "New list name"});
    const make = async () => { if (!name.value.trim()) return name.focus(); try { await listCall("lists", {name: name.value, add: id}); toast(`Added to ${name.value.trim()}.`); draw(); } catch (e) { toast(e.message); } };
    name.onkeydown = e => { if (e.key === "Enter") make(); };
    pop.replaceChildren(h("b", {}, "Add to a list"), ...(LIB.lists || []).map(l => { const on = l.items.includes(id), box = h("input", {type: "checkbox", checked: on});
      box.onchange = async () => { try { await listCall("lists/" + l.id, box.checked ? {add: id} : {drop: id}); toast(box.checked ? `Added to ${l.name}.` : `Taken off ${l.name}.`); } catch (e) { box.checked = !box.checked; toast(e.message); } };
      return h("label.tick", {}, box, l.name, h("span.mut", {}, " " + l.items.length)); }),
      h("div.newlist", {}, name, h("button.main", {type: "button", onclick: make}, "Make")));
  };
  const btn = h("button", {type: "button", "aria-haspopup": "dialog", onclick: () => { if (!pop.hidden) return close(); draw(); pop.hidden = false; place(); document.addEventListener("click", outside, true); addEventListener("scroll", onScroll, true); addEventListener("resize", close); pop.querySelector("input[type=text]")?.focus({preventScroll: true}); }}, "Add to list");
  pop.onkeydown = e => { if (e.key === "Escape") { close(); btn.focus(); } };
  const wrap = h("span.listwrap", {}, btn, pop);
  return wrap;
}
function listsPart() {
  const l = LIB.lists || [];
  if (!l.length) return h("p.empty", {}, "No lists yet. Open a film or show and press Add to list to start one.");
  return h("div.listcards", {}, l.map(x => { const pics = x.items.slice(0, 4).map(titleById).filter(Boolean);
    return h("a.listcard", {href: "#/list/" + x.id}, h("div.listpics", {style: `grid-template-columns:repeat(${Math.max(1, pics.length)},1fr)`}, pics.length ? pics.map(t => h("img", {src: t.poster, alt: "", loading: "lazy"})) : h("span.mut", {}, "Empty")),
      h("b", {}, x.name), h("div.sub", {}, x.items.length === 1 ? "1 title" : `${x.items.length} titles`)); }));
}
function listPage(lid) {
  const x = (LIB.lists || []).find(l => l.id === lid);
  if (!x) return show(h("p.empty", {}, "That list has gone. ", h("a", {href: "#/me/lists"}, "See your lists")));
  const name = h("h1", {}, x.name), again = () => listPage(lid);
  const rename = h("button.quiet", {type: "button", onclick: async () => { const n = prompt("New name for the list", x.name); if (!n || !n.trim()) return; try { await listCall("lists/" + lid, {name: n}); again(); } catch (e) { toast(e.message); } }}, "Rename");
  const gone = sure("Delete list", "Press again to delete", async () => { try { await listCall("lists/" + lid, {remove: true}); toast("List deleted."); location.hash = "#/me/lists"; } catch (e) { toast(e.message); } });
  const items = x.items.map(titleById).filter(Boolean).map(t => { const c = tile(t); c.classList.add("haswallx"); c.append(cornerRemove("Take off this list", async () => { try { await listCall("lists/" + lid, {drop: t.id}); again(); } catch (e) { toast(e.message); } })); return c; });
  show(h("div.bar", {}, name, h("span.mut", {}, x.items.length || ""), h("div.acts.right", {}, rename, gone)),
    h("p.sub", {}, h("a", {href: "#/me/lists"}, "‹ All your lists")),
    items.length ? h("div.grid", {}, items) : h("p.empty", {}, "Nothing on this list yet. Open a film or show and press Add to list."));
}
// ---------- My profile: a poster wall of what you've watched, your ratings and reviews, your watchlist ----------
const ME_TABS = {history: "Watch history", reviews: "Ratings & reviews", watchlist: "Watchlist", lists: "My lists"};
const meState = {kind: "all", shown: 60, sort: "new", open: new Set()};
// a corner ✕: the first press asks, the second does it
function cornerRemove(label, go) {
  const b = h("button.wallx", {type: "button", "aria-label": label, title: label, onclick: e => { e.preventDefault(); e.stopPropagation();
    if (b.dataset.sure) return go(); b.dataset.sure = 1; b.textContent = "Remove?"; setTimeout(() => { delete b.dataset.sure; b.textContent = "✕"; }, 4000); }}, "✕");
  return b;
}
function wallPic(x, wide) {
  const img = h("img", {src: wide ? `/api/art/${x.id}/e${x.season}x${x.ep}` : `/api/art/${x.id}/poster`, alt: "", loading: "lazy"}), box = h("div.wallpic", {}, h("span.walltitle", {}, x.title), img);
  const next = wide ? [`/api/art/${x.id}/fanart?small=1`, `/api/art/${x.id}/poster`] : [];      // the episode's picture, then the show's backdrop, then its poster
  img.addEventListener("error", () => { const n = next.shift(); if (!n) return img.remove(); if (n.endsWith("/poster")) img.classList.add("fit"); img.src = n; });
  return box;
}
async function mePage(tab) {
  if (!ME_TABS[tab]) tab = "history";
  const at = location.hash;
  let d; try { d = await api("me"); } catch (e) { return show(h("p.empty", {}, e.message)); }
  if (location.hash !== at) return;
  const st = d.stats, again = () => location.hash === at && mePage(tab), last = d.history[0];
  const fact = (n, label) => h("div.fact", {}, h("b", {}, n.toLocaleString()), h("span", {}, label));
  const bg = h("div.mebg"); if (last) { const i = new Image(); i.onload = () => bg.style.backgroundImage = `url("${i.src}")`; i.src = `/api/art/${last.id}/fanart?small=1`; }
  const banner = h("header.mebanner", {}, bg, h("div.meinner", {}, h("div.face.mine", {}, avatar()), h("div.meinfo", {}, h("h1", {}, myName()),
    h("p", {}, [d.since ? "Here since " + new Date(d.since * 1000).toLocaleDateString([], {month: "long", year: "numeric"}) : null, st.genres.length ? "Mostly " + st.genres.join(", ") : null].filter(Boolean).join(" · ")),
    h("div.facts", {}, fact(st.films, st.films === 1 ? "film" : "films"), fact(st.episodes, st.episodes === 1 ? "episode" : "episodes"), fact(st.hours, st.hours === 1 ? "hour" : "hours"), fact(d.reviews.length, d.reviews.length === 1 ? "review" : "reviews")))));
  const counts = {history: d.history.length, reviews: d.reviews.length, watchlist: LIB.watchlist.length + (LIB.watchlist_more || []).length, lists: (LIB.lists || []).length};
  const tabs = h("nav.metabs", {"aria-label": "My profile"}, Object.entries(ME_TABS).map(([k, n]) => h("a", {href: "#/me/" + k, "aria-current": k === tab ? "page" : null}, n, counts[k] ? h("span.count", {}, counts[k].toLocaleString()) : null)));
  const body = h("div.mebody"), fill = (...k) => body.replaceChildren(...k.flat(3).filter(x => x != null && x !== ""));
  const chips = (list, cur, set) => h("div.chips", {}, list.map(([k, n]) => h("button", {"aria-pressed": String(cur === k), onclick: () => set(k)}, n)));
  const dayName = t => new Date(t * 1000).getFullYear() === new Date().getFullYear() ? day(t) : new Date(t * 1000).toLocaleDateString([], {day: "numeric", month: "long", year: "numeric"});
  if (tab === "history") {
    const draw = () => {
      const l = d.history.filter(x => meState.kind === "all" || x.kind === meState.kind), groups = new Map();
      l.slice(0, meState.shown).forEach(x => { const k = dayName(x.at); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(x); });
      const card = x => { const wide = x.kind === "show" && x.season != null && !!x.ep, pic = wallPic(x, wide);
        if (x.done) pic.append(h("span.wallseen", {"aria-label": "Watched"}, "✓")); else pic.append(h("div.prog", {}, h("i", {"width%": 100 * x.pos / (x.dur || 1)})));
        pic.append(cornerRemove("Remove from history", async () => { try { await api("watched/" + x.id, {season: x.season, ep: x.ep, done: false}); toast("Removed from your history."); await load(); } catch (e) { toast(e.message); } again(); }));
        return h("a.wallcard" + (wide ? ".wide" : ""), {href: x.kind === "show" ? `#/title/${x.id}/${x.season}/${x.ep}` : `#/title/${x.id}`}, pic,
          h("div.name", {}, x.title), h("div.sub", {}, x.kind === "show" ? `${epName(x)}${x.ep_title ? " · " + x.ep_title : ""}` : x.year || ""),
          h("div.sub", {}, hm(x.at) + (x.done ? "" : ` · ${Math.round(100 * x.pos / (x.dur || 1))}%`))); };
      // a show's episodes from the same day fold into one card, opened with a tap
      const bunch = (k, xs) => { const out = [], by = new Map();
        xs.forEach(x => { if (x.kind !== "show") return out.push(x); const g = by.get(x.id); if (g) return g.push(x); const n = [x]; by.set(x.id, n); out.push(n); });
        return out.flatMap(x => !Array.isArray(x) ? [card(x)] : x.length === 1 || meState.open.has(k + "|" + x[0].id) ? x.map(card) : [group(k, x)]); };
      const group = (k, xs) => { const x = xs[0], pic = wallPic(x, true), seasons = new Set(xs.map(e => e.season)), eps = xs.map(e => e.ep);
        pic.append(h("span.wallcount", {}, plural(xs.length, "episode")));
        return h("button.wallcard.wide.wallgroup", {type: "button", "aria-expanded": "false", onclick: () => { meState.open.add(k + "|" + x.id); draw(); }}, pic, h("div.name", {}, x.title),
          h("div.sub", {}, seasons.size === 1 ? `S${x.season} E${Math.min(...eps)}–E${Math.max(...eps)}` : `${seasons.size} seasons`), h("div.sub", {}, `${hm(xs[xs.length - 1].at) === hm(x.at) ? hm(x.at) : hm(xs[xs.length - 1].at) + "–" + hm(x.at)} · tap to see them`)); };
      fill(chips([["all", "All"], ["film", "Films"], ["show", "TV"]], meState.kind, k => { meState.kind = k; meState.shown = 60; draw(); }),
        l.length ? [...groups].map(([k, xs]) => [h("h2.day", {}, k, h("span", {}, plural(xs.length, "item"))), h("div.wall", {}, bunch(k, xs))]) : h("p.empty", {}, "Nothing watched yet."),
        l.length > meState.shown ? h("button.showmore", {onclick: () => { meState.shown += 100; draw(); }}, `Show more (${(l.length - meState.shown).toLocaleString()} left)`) : "");
    };
    draw();
  } else if (tab === "reviews") {
    const draw = () => {
      const l = [...d.reviews].sort((a, b) => meState.sort === "stars" ? b.stars - a.stars || b.at - a.at : b.at - a.at);
      fill(chips([["new", "Newest"], ["stars", "Highest rated"]], meState.sort, k => { meState.sort = k; draw(); }),
        l.length ? h("div.wall.revwall", {}, l.map(r => { const pic = wallPic(r, false);
          pic.append(cornerRemove("Delete review", async () => { try { await api(`title/${r.id}/review`, {stars: 0}); toast("Review removed."); } catch (e) { toast(e.message); } again(); }));
          return h("a.wallcard", {href: `#/title/${r.id}`, title: "Open to change your review"}, pic, h("div.stars", {"aria-label": plural(r.stars, "star")}, "★".repeat(r.stars), h("span.off", {}, "★".repeat(5 - r.stars))),
            h("div.name", {}, r.title), r.text ? h("p.revtext", {}, r.text) : null, h("div.sub", {}, new Date(r.at * 1000).toLocaleDateString([], {day: "numeric", month: "short", year: "numeric"}))); }))
          : h("p.empty", {}, "No reviews yet. Open a film or show and give it some stars."));
    };
    draw();
  } else if (tab === "lists") {
    fill(listsPart());
  } else {
    const l = saved();
    fill(l.length ? [h("p.mut", {}, "Films leave the list once you've watched them."), h("div.grid", {}, l)] : h("p.empty", {}, "Nothing here yet. Open a film or show and press Add to watchlist."));
  }
  show(h("div.me", {}, banner, tabs, body));
}
function watchlistPage() {
  const l = saved();
  show(h("div.bar", {}, h("h1", {}, "Watchlist ", h("span.mut", {}, l.length || ""))), l.length ? [h("p.mut", {}, "Films leave the list once you've watched them."), h("div.grid", {}, l)] : h("p.empty", {}, "Nothing here yet. Open a film or show and press Add to watchlist."));
}
// "today at 9pm", "tomorrow", "Fri 9 Jan": for dates that are coming up
// reviews written here: yours first, with stars and a few words, then everyone else's
function ownReviews(t) {
  const mine = t.own_reviews.find(r => r.mine), others = t.own_reviews.filter(r => !r.mine);
  let stars = mine ? mine.stars : 0;
  const starBtns = [1, 2, 3, 4, 5].map(n => h("button.star", {type: "button", "aria-label": plural(n, "star"), onclick: () => { stars = n; paint(); }}, "★"));
  const paint = () => starBtns.forEach((b, i) => { b.classList.toggle("on", i < stars); b.setAttribute("aria-pressed", String(i < stars)); });
  const words = h("textarea", {rows: 3, maxlength: 2000, placeholder: "What did you think? (optional)", "aria-label": "Your review"}); words.value = mine ? mine.text : "";
  const send = async n => { try { await api(`title/${t.id}/review`, {stars: n, text: n ? words.value : ""}); toast(n ? "Review saved." : "Review removed."); location.hash.startsWith("#/title/") && route(); } catch (e) { toast(e.message); } };
  paint();
  const card = r => h("article.review", {}, h("div", {}, h("b", {}, r.by), h("div.sub", {}, new Date(r.at * 1000).toLocaleDateString("en-GB", {day: "numeric", month: "short", year: "numeric"}))),
    h("div.ownstars", {"aria-label": plural(r.stars, "star")}, "★".repeat(r.stars) + "☆".repeat(5 - r.stars)), r.text ? h("p", {}, r.text) : null);
  return h("section.ownrev", {}, h("h2", {}, "Reviews here"),
    h("div.revform", {}, h("div.stars", {}, starBtns), words, h("div.acts", {}, h("button.main", {type: "button", onclick: () => stars ? send(stars) : toast("Pick 1 to 5 stars first.")}, mine ? "Update review" : "Save review"),
      mine ? h("button.quiet", {type: "button", onclick: () => send(0)}, "Remove my review") : null)),
    others.length ? h("div.reviews.ownlist", {}, others.map(card)) : null);
}
function niceWhen(s) {
  const d = new Date(s.length > 10 ? s : s + "T12:00"), day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()), n = Math.round((day(d) - day(new Date())) / 864e5);
  const time = s.length > 10 ? " at " + d.toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"}) : "";
  return (n === 0 ? "today" : n === 1 ? "tomorrow" : d.toLocaleDateString("en-GB", {weekday: "short", day: "numeric", month: "short"})) + time;
}
// Calendar: a month at a time, with what's coming each day: new episodes of your shows, films in cinemas, new series
const CAL = {want: "all", month: null, day: null};
async function calendarPage(want = CAL.want, month = CAL.month, day = CAL.day) {
  const at = location.hash, sport = want === "sport" && LIB.live; if (want === "sport" && !sport) want = "all"; let d, sp = null;
  try { if (sport) { sp = await api("sports/calendar"); d = {items: sp.games.map(g => ({when: new Date(g.start * 1000).toISOString(), g, title: g.name}))}; } else d = await api("calendar"); } catch (e) { return show(h("p.empty", {}, e.message)); }
  if (location.hash !== at) return;
  const p2 = n => String(n).padStart(2, "0"), ymd = t => `${t.getFullYear()}-${p2(t.getMonth() + 1)}-${p2(t.getDate())}`;
  const local = x => ymd(new Date(x.when.length > 10 ? x.when : x.when + "T12:00"));
  const pick = x => sport || want === "all" || (want === "eps" ? x.kind === "episode" : want === "films" ? x.kind === "film" : x.kind === "show");
  const days = new Map();
  for (const x of d.items.filter(pick)) { const k = local(x); days.has(k) || days.set(k, []); days.get(k).push(x); }
  const now = new Date(), first = new Date(now.getFullYear(), now.getMonth(), 1), last = [...days.keys()].sort().pop();
  const shown = month || first, lastMonth = last ? new Date(+last.slice(0, 4), +last.slice(5, 7) - 1, 1) : first;
  Object.assign(CAL, {want, month: shown, day});
  const go = (m, dd = null) => calendarPage(want, m, dd);
  const href = x => x.kind === "episode" || x.id ? "#/title/" + x.id : "#/discover/" + enc(x.pick.key);
  const time = x => x.when.length > 10 ? new Date(x.when).toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"}) : "";
  const card = x => h("a.tile", {href: href(x)},
    picture({title: x.title, poster: x.poster}, x.kind === "film" ? h("span.tag", {}, x.what === "home" ? "Stream / buy" : "Cinema") : x.first ? h("span.tag", {}, x.kind === "show" ? "New series" : "New season") : null, x.kind !== "episode" ? h("div.badges.b", {}, dlTag(x.id, x.pick?.key)) : null),
    h("div.name", {}, x.title), h("div.sub", {}, [x.sub, time(x)].filter(Boolean).join("  ·  ")));
  // the month: Monday to Sunday, from the week the 1st is in to the week the last day is in
  const start = new Date(shown); start.setDate(1 - (shown.getDay() + 6) % 7);
  const end = new Date(shown.getFullYear(), shown.getMonth() + 1, 0), cells = [];
  for (const t = new Date(start); t <= end || (t.getDay() + 6) % 7; t.setDate(t.getDate() + 1)) {
    const k = ymd(t), l = days.get(k) || [], other = t.getMonth() !== shown.getMonth();
    const label = t.toLocaleDateString("en-GB", {weekday: "long", day: "numeric", month: "long"}) + (l.length ? ", " + plural(l.length, sport ? "game" : "thing") + " coming" : "");
    cells.push(h("button.calcell" + (other ? ".out" : "") + (k === ymd(now) ? ".today" : "") + (k === day ? ".sel" : "") + (l.length ? ".has" : ""),
      {type: "button", "aria-label": label, "aria-haspopup": l.length ? "dialog" : null, onclick: () => l.length && dayPopup(k, l)},
      h("span.num", {}, t.getDate()),
      l.slice(0, 3).map((x, i) => sport ? h("span.calent.game" + (i ? "" : ".lead"), {}, crests(x.g.sides, badge({name: x.g.league, badge: x.g.badge})), h("span", {}, x.title)) : h("span.calent" + (i ? "" : ".lead"), {}, h("img", {src: x.poster, alt: "", loading: "lazy"}), h("span", {}, x.title))),
      l.length > 3 ? h("span.calmore", {}, `+${l.length - 3} more`) : null));
  }
  const tab = (k, name) => h("button" + (want === k ? ".on" : ""), {type: "button", "aria-pressed": String(want === k), onclick: () => calendarPage(k, k === "sport" || sport ? null : shown, null)}, name);
  const again = () => calendarPage(want, shown, null);
  // 0.61: a day of games: who, when, on which channel, and Record when it's in the TV guide
  const gameLine = (x, box) => { const g = x.g, c = g.channels[0], t = Date.now() / 1000, on = c && c.start <= t && c.stop > t;
    return h("li.evline", {}, crests(g.sides, badge({name: g.league, badge: g.badge})), h("div", {}, h("b", {}, g.name), h("div.sub", {}, [g.league, g.timed ? hm(g.start) : "time not known yet", c ? g.channels.slice(0, 3).map(c => c.name).join(", ") + (g.channels.length > 3 ? ` and ${g.channels.length - 3} more` : "") : "not in the TV guide yet"].join("  ·  "))),
      h("div.acts", {}, on ? h("button.main", {onclick: async () => { box.close(); await liveLoad().catch(() => {}); watchEv(g, c); }}, "Watch") : null,
        LIB.record && c ? g.channels.some(c => c.rec) ? h("span.rec", {}, "● Booked") : h("button", {onclick: async e => { try { const r = await api("recordings", {channel: c.id, start: c.start}); c.rec = true; bookedToast(r, `${g.name} will be recorded.`); e.target.replaceWith(h("span.rec", {}, "● Booked")); } catch (x) { toast(x.message); } }}, "Record") : null,
        h("button.quiet", {onclick: () => whereDlg({name: g.name, start: g.start, stop: g.stop, timed: g.timed, league: g.league, fight: g.fight, own: g.channels}, () => { box.close(); again(); })}, "Where to watch"))); };
  const prev = new Date(shown.getFullYear(), shown.getMonth() - 1, 1), next = new Date(shown.getFullYear(), shown.getMonth() + 1, 1);
  // a popup with everything on the day picked
  const dayPopup = (k, l) => {
    const box = h("dialog.ask.calpop", {"aria-label": niceWhen(k)}, h("div.calpophead", {}, h("h2", {}, niceWhen(k).replace(/^./, c => c.toUpperCase())),
      h("button.quiet", {type: "button", "aria-label": "Close", onclick: () => box.close()}, "✕")),
      h("p.sub", {}, plural(l.length, sport ? "game" : "release")));
    box.append(sport ? h("ul.lines.gap", {}, l.map(x => gameLine(x, box))) : h("div.grid", {}, l.map(card)));
    box.addEventListener("close", () => box.remove()); box.addEventListener("click", e => { if (e.target === box || e.target.closest("a")) box.close(); });
    document.body.append(box); box.showModal();
  };
  show(h("div.bar", {}, h("h1", {}, "Calendar")), h("div.tabs.caltabs", {}, tab("all", "Everything"), tab("eps", "My shows"), tab("films", "Films"), tab("series", "New series"), LIB.live ? tab("sport", "Sport") : null),
    sport ? sportCalHead(sp, () => calendarPage("sport")) : null,
    h("div.calhead", {}, h("button.quiet", {type: "button", "aria-label": "Previous month", disabled: shown <= first, onclick: () => go(prev)}, "‹"),
      h("h2", {}, shown.toLocaleDateString("en-GB", {month: "long", year: "numeric"})),
      h("button.quiet", {type: "button", "aria-label": "Next month", disabled: next > lastMonth, onclick: () => go(next)}, "›")),
    h("div.calweek", {"aria-hidden": "true"}, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map(n => h("span", {}, n))),
    h("div.calgrid", {}, cells),
    h("p.mut.calhint", {}, days.size ? "Pick a day to see everything on it." + (sport ? " Record appears once a game is in the TV guide, a few days before." : "") : sport ? sp.following.length ? "No games found yet for what you follow." : "" : "Nothing coming up here in the next few weeks."));
}
function sportCalHead(sp, after) {
  const add = LIB.leagues ? h("button" + (sp.following.length ? ".quiet" : ".main"), {type: "button", onclick: () => leaguePicker(sp.following, null, after)}, "+ Add league") : null;
  return h("div.lgtitle", {}, h("p.mut", {}, !sp.following.length ? "Pick the leagues or teams you like, and their games show here." : (names(sp.following.map(f => f.teams.length ? f.teams.length > 2 ? `${f.name} (${plural(f.teams.length, "team")})` : f.teams.join(" and ") : f.name)) + ".") +
    (sp.looking.length ? ` Still getting games for ${names(sp.looking)}: look again in a few minutes.` : "") + (sp.nokey ? " Only games in the TV guide show" + (LIB.role === "admin" ? " until you add a TheSportsDB key in Settings > Live TV & DVR, under Sport." : ".") : "")), add);
}
// Discover: the latest films and series, whether they're here or not. Made every morning on the NAS.
const DISC = {at: 0, d: null};
async function discoverLoad(fresh) { if (fresh || !DISC.d || Date.now() - DISC.at > 300000) { DISC.d = await api("discover"); DISC.at = Date.now(); } return DISC.d; }
function dTile(t) {
  const tag = t.id ? h("span.tag.seen", {}, "In library") : t.request && t.request.state !== "declined" ? h("span.tag", {}, t.request.state === "available" ? "Downloaded" : t.request.state === "waiting" ? "Asked for" : "Requested") : null;
  const soon = t.kind === "film" ? t.cinema : t.started, ahead = soon && soon > new Date().toISOString().slice(0, 10);
  return h("a.tile", {href: t.id ? "#/title/" + t.id : "#/discover/" + enc(t.key)}, picture(t, [tag, h("div.badges.b", {}, dlTag(t.id, t.key))]), h("div.name", {}, t.title), h("div.sub", {}, ahead ? (t.kind === "film" ? "In cinemas " : "Starts ") + niceWhen(soon) : [t.year, t.kind === "show" ? "Series" : "Film"].filter(Boolean).join("  ·  ")));
}
async function discoverHome() {
  const at = location.hash; let d;
  try { d = await discoverLoad(); } catch (e) { return show(h("p.empty", {}, e.message)); }
  if (location.hash !== at) return;
  const rows = h("div", {}, d.rows.length ? d.rows.map(r => slider(r.name, r.items.map(dTile))) : h("p.empty", {}, !d.own ? "Nothing here yet. Discover fills in each morning." : d.search ? d.note || "Getting the latest films and series. This takes a minute or two…" :
    LIB.role === "admin" ? h("a.link", {href: "#/settings/connections/tmdb"}, "Add the free TMDB key in Settings > Connections to fill Discover.") : "Nothing here yet."));
  show(h("div.bar", {}, h("h1", {}, "Discover")), h("p.mut", {}, "New and popular films and series, whether they're in the library or not." + (d.may_request ? (d.wait ? " Open one to ask for it." : " Open one to request it.") : "")), d.own && d.may_request && LIB.role !== "admin" ? myRequests() : null,
    d.search ? discoverFind(rows) : null, rows);
  if (!d.rows.length && d.own && d.search && !d.note) setTimeout(() => { if (location.hash === at && LIB && !DFIND.q) { DISC.at = 0; discoverHome(); } }, 10000);
}
// what this person asked for, and how it's going
function myRequests() {
  const box = h("div");
  api("requests/mine").then(d => { if (d.items.length) box.replaceChildren(h("details.person", {}, h("summary", {}, h("b", {}, "Your requests"), h("span.sub", {}, [plural(d.items.length, "title"), d.left != null ? `${d.left} of ${d.most} left this week` : null].filter(Boolean).join("  ·  "))),
    h("ul.lines", {}, d.items.map(r => h("li", {}, h("div", {}, h("a.link", {href: "#/discover/" + r.ref}, r.title), h("div.sub", {}, r.said + (r.note ? ": " + r.note : ""))), h("span.sub", {}, ago(r.at))))))); }).catch(() => {});
  return box;
}
// 0.76: any film or series by name. What was typed is still there after going back
const DFIND = {q: "", n: 0};
function discoverFind(rows) {
  const out = h("div", {"aria-live": "polite"}), box = h("input", {type: "search", placeholder: "Search for any film or series", "aria-label": "Search for any film or series", autocomplete: "off", maxlength: 100, value: DFIND.q}); let t;
  const tile = x => h("a.tile", {href: x.id ? "#/title/" + x.id : "#/discover/" + x.ref}, picture({title: x.title, poster: tmdbPic(x.poster) || "data:,"}, [x.id ? h("span.tag.seen", {}, "In library") : x.state && x.state !== "declined" ? h("span.tag", {}, x.state === "available" ? "Downloaded" : x.state === "waiting" ? "Asked for" : "Requested") : null]),
    h("div.name", {}, x.title), h("div.sub", {}, [x.year, x.kind === "show" ? "Series" : "Film"].filter(Boolean).join("  ·  ")));
  const go = async () => { const q = DFIND.q = box.value.trim(), n = ++DFIND.n; rows.hidden = q.length > 1; if (q.length < 2) return out.replaceChildren();
    try { const d = await api("discover/search?q=" + enc(q)); if (n === DFIND.n) out.replaceChildren(d.items.length ? h("div.grid", {}, d.items.map(tile)) : h("p.empty", {}, `Nothing found for "${q}".`)); }
    catch (e) { if (n === DFIND.n) out.replaceChildren(h("p.empty", {}, e.message)); } };
  box.addEventListener("input", () => { clearTimeout(t); t = setTimeout(go, 400); }); box.addEventListener("search", () => { clearTimeout(t); go(); });
  if (DFIND.q) go();
  return h("form.sportfind", {role: "search", onsubmit: e => { e.preventDefault(); clearTimeout(t); go(); }}, box, out);
}
// 0.76: the box that opens on Request: the quality, and for a series which seasons
async function requestBox(t, done, approve) {          // approve: an admin answering what someone else asked for
  let d; try { d = await api((approve ? "requests" : "discover") + "/choices?key=" + enc(t.key)); } catch (e) { return toast(e.message); }
  const word = approve ? "Approve" : d.wait ? "Ask for it" : "Request";
  const err = h("p.err", {role: "alert"}), go = h("button.main", {}, word), sel = h("select", {}, (d.options.length ? d.options : [{v: d.pick, name: ""}]).map(o => h("option", {value: o.v, selected: o.v === d.pick}, o.name)));
  const seasons = h("div.rpicks"), more = h("input", {type: "checkbox", checked: !!approve?.more}); let ticks = [];
  const draw = () => {
    const l = d.seasons[sel.value.split(":")[0]] || []; ticks = l.map(s => { const full = s.of > 0 && s.have >= s.of, i = h("input", {type: "checkbox", checked: full || (approve ? approve.seasons.includes(s.n) : l.filter(x => x.n).length === 1 && s.n > 0), disabled: full}); return {s, i, full}; });
    const free = ticks.filter(x => !x.full && x.s.n), all = h("input", {type: "checkbox", onchange: () => free.forEach(x => x.i.checked = all.checked)});
    seasons.replaceChildren(...[free.length > 1 ? h("label.tick", {}, all, h("b", {}, "All seasons")) : null, ...ticks.map(x => h("label.tick", {}, x.i, x.s.n ? "Season " + x.s.n : "Specials",
      x.full ? h("span.sub", {}, "Already here") : x.s.have ? h("span.sub", {}, `${x.s.have} of ${x.s.of} here`) : x.s.asked ? h("span.sub", {}, "Already asked for") : null)), d.ended ? null : h("label.tick", {}, more, "New seasons when they come out")].filter(Boolean));
  };
  sel.addEventListener("change", draw);
  const box = h("dialog.ask", {"aria-label": "Request " + t.title}, h("form", {onsubmit: async e => { e.preventDefault(); err.textContent = ""; go.disabled = true; go.textContent = "Sending…";
      try { const r = await api(approve ? "requests/approve" : "discover/request", {key: t.key, pick: sel.value, seasons: ticks.filter(x => x.i.checked && !x.full).map(x => x.s.n), more: more.checked}); box.close(); DISC.at = 0; done(r); }
      catch (x) { err.textContent = x.message; go.disabled = false; go.textContent = word; } }},
    h("h2", {}, t.title), approve ? h("p.sub", {}, `${approve.who.join(" and ")} asked for this.`) : d.wait ? h("p.sub", {}, "An admin says yes or no first. You'll get a message.") : null, d.options.length ? field("Quality", sel) : null, d.left != null ? h("p.sub", {}, d.left ? `${plural(d.left, "request")} left this week.` : "You've none left this week.") : null, t.kind === "show" ? [h("h3", {}, "Seasons"), seasons] : null, err, h("div.acts", {}, go, h("button.quiet", {type: "button", onclick: () => box.close()}, "Cancel"))));
  if (t.kind === "show") draw();
  box.addEventListener("close", () => box.remove()); box.addEventListener("click", e => { if (e.target === box) box.close(); });
  document.body.append(box); box.showModal();
}
async function discoverPage(key) {
  const at = location.hash, ref = /^[mt]\d+$/.test(key); let d;
  try { d = ref ? await api("discover/title/" + key) : await discoverLoad(); } catch (e) { return show(h("p.empty", {}, e.message)); }
  if (location.hash !== at) return;
  const t = ref ? d : [...d.rows.flatMap(r => r.items), ...(d.more || [])].find(x => x.key === key);
  if (!t) return show(h("p.empty", {}, "That one has dropped out of Discover."));
  const day = s => s ? new Date(s + "T12:00").toLocaleDateString("en-GB", {day: "numeric", month: "short", year: "numeric"}) : "";
  const facts = [t.year, t.cert, t.kind === "film" && t.runtime ? t.runtime + " min" : null, t.kind === "show" && t.seasons ? plural(t.seasons, "season") : null, t.rating && !Object.keys(t.scores || {}).length ? "★ " + t.rating : null, t.genres.join(", ")].filter(Boolean).join("  ·  ");
  const when = (t.kind === "film" ? [t.cinema ? "In cinemas " + day(t.cinema) : "", t.home ? "To stream or buy " + day(t.home) : ""] : [t.network, t.latest ? "Latest: " + t.latest.replace(/(\d{4}-\d\d-\d\d)/, (_, x) => day(x)) : ""]).filter(Boolean).join("  ·  ");
  const said = h("p.mut", {role: "status"}, t.request ? t.request.said + (t.request.note ? ": " + t.request.note : "") : "");
  const sent = r => { t.request = r; said.textContent = r.said + (r.note ? ": " + r.note : ""); if (r.state !== "failed" && ask) { if (r.state === "waiting") { ask.remove(); t.ask = ""; route(); } else if (t.kind === "show") ask.textContent = "Request more seasons"; else ask.remove(); } };
  const keep = h("button", {onclick: async () => { const on = !t.saved; keep.disabled = true;
    try { await api("discover/watchlist", {key: t.key, on}); t.saved = on; await load(); toast(on ? "Added to your watchlist." : "Removed from your watchlist."); } catch (e) { toast(e.message); } keep.disabled = false; keep.textContent = t.saved ? "Remove from watchlist" : "Add to watchlist"; }},
    t.saved ? "Remove from watchlist" : "Add to watchlist");
  const ask = d.own ? d.may_request && t.ask ? h("button" + (t.id ? "" : ".main"), {onclick: async () => { ask.disabled = true; await requestBox(t, sent); ask.disabled = false; }}, (d.wait ? "Ask for " : "Request ").trim() + (t.ask === "more" ? " more seasons" : d.wait ? " it" : "")) : t.request?.state === "waiting" ? sure("Cancel my request", "Press again to cancel it", async () => { try { await api("requests/cancel", {key: t.key}); toast("Cancelled."); } catch (e) { toast(e.message); } DISC.at = 0; route(); }) : null
    : d.may_request && !t.id && (!t.request || t.request.state === "failed") ? h("button.main", {onclick: async () => { ask.disabled = true;
    try { const r = await api("discover/request", {key: t.key}); t.request = {state: r.state, said: r.said, note: ""}; said.textContent = r.said + ". It reaches Seerr within a minute."; ask.remove(); DISC.at = 0; }
    catch (e) { toast(e.message); ask.disabled = false; } }}, "Request") : null;
  const play = t.id ? h("a.btn.main", {href: "#/title/" + t.id}, "Play") : null;
  const trailer = t.trailer ? h("a.btn", {href: "https://www.youtube.com/watch?v=" + encodeURIComponent(t.trailer), target: "_blank", rel: "noopener noreferrer"}, "Trailer ↗") : null;
  const cast = t.cast.length ? h("p.mut", {}, "Starring " + t.cast.slice(0, 6).map(c => c.name).join(", ")) : null, rest = h("div"), marks = h("div");
  show(backBtn(), h("section.hero", {}, picture(t), h("div", {}, h("h1", {}, t.title), h("div.mut", {}, facts), when ? h("div.mut", {}, when) : null),
    h("div.long", {}, h("p", {}, t.overview || "No description yet."), cast, marks, h("div.acts", {}, play, ask, trailer, keep), said, dlLine(t.id, t.key))), rest);
  if (innerWidth > 700) { const hero = $("#page .hero"), l = hero.lastChild; hero.children[1].append(...l.childNodes); l.remove(); }
  // 0.76: everyone in it, the scores and what people thought, once the page is up
  try { const m = await api("discover/more?key=" + enc(t.key)); if (!rest.isConnected) return;
    marks.replaceChildren(...[scoreLine(m.scores)].filter(Boolean)); if (m.cast.length) cast?.remove();
    rest.replaceChildren(...[slider(t.kind === "film" ? "Actors" : "Cast", m.cast.map(p => h(p.known ? "a.actor" : "div.actor", p.known ? {href: personLink(p)} : {}, face(p), h("div.name", {}, p.name), h("div.sub", {}, p.role)))),
      slider("Reviews", m.latest.map(tmdbReview), {cls: "reviews"})].filter(Boolean)); } catch {}
}
// what a scan found: titles that weren't there, and ones with a newer file (a new episode, a better copy)
function scanFound(was, now) {
  const l = now.filter(t => !was.has(t.id) || t.added > was.get(t.id)), fresh = l.filter(t => !was.has(t.id)).length, names = l.slice(0, 3).map(t => t.title).join(", ") + (l.length > 3 ? ` and ${l.length - 3} more` : "");
  return !l.length ? "Nothing new. Your library is up to date." : (fresh === l.length ? "Added: " : fresh ? "New or updated: " : "New files for: ") + names + ".";
}
let scanning = false;
async function rescan() {
  if (scanning) return toast("Already scanning…");
  const was = new Map(LIB.titles.map(t => [t.id, t.added])), at = location.hash;
  scanning = true;
  try {
    await api("scan", {}); toast("Looking for new films and shows…");
    do { await new Promise(r => setTimeout(r, 1500)); await load(); } while (LIB.scan.running);
    toast(LIB.scan.error || scanFound(was, LIB.titles));
  } catch (e) { toast(e.message); }
  scanning = false;
  document.querySelectorAll(".scanbtn").forEach(b => { b.disabled = false; b.textContent = "Scan for new"; });
  if (location.hash === at) route();
}
const scanBtn = () => LIB.role === "admin" ? h("button.quiet.scanbtn", {type: "button", disabled: scanning, title: "Look in your folders for new films and shows now", onclick: e => { e.target.disabled = true; e.target.textContent = "Scanning…"; rescan(); }}, scanning ? "Scanning…" : "Scan for new") : null;
// the library's filters, remembered on this device; "only" is kept for the home page's "See all" links
const PREF0 = {sort: "title", genre: "", only: "", decade: "", q: "", chips: []};
const prefs = (() => { try { const p = JSON.parse(localStorage.getItem("tn-prefs") || "{}"); return {film: {...PREF0, ...p.film, q: ""}, show: {...PREF0, ...p.show, q: ""}}; } catch { return {film: {...PREF0}, show: {...PREF0}}; } })();
const keepPrefs = () => { try { localStorage.setItem("tn-prefs", JSON.stringify(prefs)); } catch {} };
let tileSize = localStorage.getItem("tn-size") || "m";
const CHIPS = {unwatched: ["Not watched", t => !t.watched], uhd: ["4K", t => t.uhd], hdr: ["HDR", t => t.hdr || t.dv], good: ["Rated 7+", t => (t.rating || 0) >= 7]};
function browse(kind) {
  const f = prefs[kind], all = LIB.titles.filter(t => t.kind === kind && !t.sport), grid = h("div.grid.size-" + tileSize), count = h("span.mut"), jump = h("nav.azjump", {"aria-label": "Jump to a letter"});
  if (f.only) { f.chips = [f.only === "4k" ? "uhd" : "unwatched"]; f.only = ""; }        // from older links
  const genres = [...new Set(all.flatMap(t => t.genres))].sort(), decades = [...new Set(all.map(t => t.year && Math.floor(t.year / 10) * 10).filter(Boolean))].sort((a, b) => b - a);
  const letter = t => { const c = t.title[0]?.toUpperCase() || "#"; return /[A-Z]/.test(c) ? c : "#"; };      // the same order the list is in
  const draw = () => {
    const q = f.q.trim().toLowerCase();
    let l = all.filter(t => (!f.genre || t.genres.includes(f.genre)) && (!f.decade || t.year && Math.floor(t.year / 10) * 10 === +f.decade) && f.chips.every(c => CHIPS[c][1](t)) && (!q || t.title.toLowerCase().includes(q)));
    if (f.sort === "added") l.sort((a, b) => b.added - a.added);
    if (f.sort === "year") l.sort((a, b) => (b.year || 0) - (a.year || 0));
    if (f.sort === "rating") l.sort((a, b) => (b.rating || 0) - (a.rating || 0));
    if (f.sort === "za") l.reverse();
    count.textContent = l.length.toLocaleString();
    const seen = new Set(), tiles = l.map(t => { const x = tile(t); if (f.sort === "title") { const c = letter(t); if (!seen.has(c)) { seen.add(c); x.id = "az-" + kind + "-" + c; } } return x; });
    grid.replaceChildren(...(l.length ? tiles : [h("p.empty", {}, "Nothing matches these filters. ", h("button.quiet", {onclick: () => { Object.assign(f, {genre: "", decade: "", chips: [], q: ""}); keepPrefs(); browse(kind); }}, "Clear them"))]));
    jump.hidden = f.sort !== "title" || l.length < 40;
    jump.replaceChildren(...["#", ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"].map(c => h("button", {type: "button", disabled: !seen.has(c), onclick: () => document.getElementById("az-" + kind + "-" + c)?.scrollIntoView({behavior: "smooth", block: "start"})}, c)));
    chipBar.querySelectorAll("button[data-chip]").forEach(b => b.setAttribute("aria-pressed", String(f.chips.includes(b.dataset.chip))));
    keepPrefs();
  };
  const pick = (k, label, opts) => h("select", {"aria-label": label, onchange: e => { f[k] = e.target.value; draw(); }}, opts.map(([v, n]) => h("option", {value: v, selected: String(f[k]) === String(v)}, n)));
  const find = h("input", {type: "search", placeholder: `Find in ${WORD[kind]}`, "aria-label": `Find in ${WORD[kind]}`, value: f.q, oninput: () => { f.q = find.value; draw(); }});
  const chipBar = h("div.chips.libchips", {}, Object.entries(CHIPS).filter(([k]) => kind === "film" || k !== "unwatched").map(([k, [n]]) => h("button", {type: "button", "data-chip": k, onclick: () => { f.chips = f.chips.includes(k) ? f.chips.filter(x => x !== k) : [...f.chips, k]; draw(); }}, n)));
  const sizes = h("div.sizes", {role: "group", "aria-label": "Poster size"}, [["s", "Small posters"], ["m", "Medium posters"], ["l", "Large posters"]].map(([k, n]) => h("button", {type: "button", "aria-label": n, title: n, "aria-pressed": String(tileSize === k),
    onclick: e => { tileSize = k; try { localStorage.setItem("tn-size", k); } catch {} saveLook({posters: {s: "small", l: "large"}[k] || "medium"}); grid.className = "grid size-" + k; sizes.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b === e.currentTarget))); }}, h("span.sz." + k))));
  show(tabs(kind, "library"), h("div.libbar", {}, h("h2", {}, "All " + WORD[kind] + " ", count), find,
    pick("genre", "Genre", [["", "All genres"], ...genres.map(g => [g, g])]), pick("decade", "Decade", [["", "Any year"], ...decades.map(d => [d, d + "s"])]),
    pick("sort", "Sort by", [["title", "A to Z"], ["za", "Z to A"], ["added", "Newest added"], ["year", "Release year"], ["rating", "Highest rated"]]), sizes), chipBar, h("div.libwrap", {}, grid, jump));
  draw();
}
// ---------- Back ----------
// Each page opened gets a number (kept by the browser with the page), so Back knows if there's a page to go back to, and where you were on it.
const TRAIL = {n: history.state?.n || 0, spots: {}, pages: {}, going: 0,
  moved() {
    const n = history.state?.n;
    if (n == null) { this.n++; this.spots = Object.fromEntries(Object.entries(this.spots).filter(([k]) => k < this.n)); history.replaceState({n: this.n}, ""); this.pages[this.n] = location.hash; return 0; }
    this.n = n; this.pages[n] = location.hash; return this.spots[n] || 0;
  },
  // a page that's still loading gets a moment to grow back to its height; touching the page stops that
  settle(to) {
    clearInterval(this.going); scrollTo(0, to); if (!to) return;
    const end = Date.now() + 2000, stop = () => { clearInterval(this.going); ["wheel", "touchstart", "keydown", "pointerdown"].forEach(e => removeEventListener(e, stop)); };
    ["wheel", "touchstart", "keydown", "pointerdown"].forEach(e => addEventListener(e, stop, {passive: true}));
    this.going = setInterval(() => { if (Math.abs(scrollY - to) > 2) scrollTo(0, to); else return stop(); if (Date.now() > end) stop(); }, 60);
  }};
TRAIL.pages[TRAIL.n] = location.hash;
addEventListener("scroll", () => { TRAIL.spots[TRAIL.n] = scrollY; }, {passive: true});
// other seasons of the same show count as one page
function backBtn(otherwise = "#/") {
  return h("button.goback", {type: "button", onclick: () => {
    const same = x => (x || "").split("/").slice(0, 3).join("/"), here = same(location.hash); let k = 1;
    while (TRAIL.pages[TRAIL.n - k] && same(TRAIL.pages[TRAIL.n - k]) === here) k++;
    if (TRAIL.n - k >= 0) history.go(-k); else location.hash = otherwise;
  }}, h("span", {"aria-hidden": "true"}, "‹"), "Back");
}
// ---------- Recommended, Library, Box sets (films only), Categories ----------
const WORD = {film: "films", show: "shows"}, some = (kind, n) => n + " " + (n === 1 ? kind : WORD[kind]), enc = encodeURIComponent;
const tabs = (kind, on) => h("div.tabbar", {}, h("h1", {}, kind === "film" ? "Films" : "TV Shows"), scanBtn(), h("nav.tabs", {"aria-label": kind === "film" ? "Films" : "TV Shows"},
  ["recommended", "library", ...(kind === "film" ? ["collections"] : []), "categories"].map(t => h("a", {href: `#/${WORD[kind]}/${t}`, "aria-current": t === on ? "page" : null}, t === "collections" ? "Box sets" : t[0].toUpperCase() + t.slice(1)))));
const ofKind = kind => LIB.titles.filter(t => t.kind === kind && !t.sport), best = l => [...l].sort((a, b) => (b.rating || 0) - (a.rating || 0)), poster = l => l.map(t => tile(t));
const mix = l => { const day = Math.floor(Date.now() / 864e5), k = t => (t.id * 9301 + day * 49297) % 233280; return [...l].sort((a, b) => k(a) - k(b)); };       // a different pick each day
const contShelf = kind => { const by = new Map(LIB.titles.map(t => [t.id, t])); return slider("Continue watching", LIB.continue.filter(c => !kind || by.get(c.id).kind === kind).map(c => contCard(by.get(c.id), c)), {wide: true}); };
const newShelf = kind => slider(kind === "film" ? "Newest films" : "Newest TV", poster(ofKind(kind).sort((a, b) => b.added - a.added).slice(0, 20)), {all: `#/${WORD[kind]}/library`, before: () => { Object.assign(prefs[kind], PREF0, {sort: "added", genre: "", only: ""}); }});
const soonShelf = kind => slider("Coming soon", LIB.soon.filter(t => !kind || t.kind === kind).map(soonTile));
function soonTile(t) { const d = soonWhen(t).length && (t.kind === "film" ? t.cinema || t.home : t.home), n = d ? Math.ceil((new Date(d + "T00:00") - new Date().setHours(0, 0, 0, 0)) / 864e5) : null;
  return h("a.tile", {href: "#/soon/" + t.id}, picture(t, [h("div.badges.l", {}, h("span.tag.acc", {}, n === 0 ? "Out today" : n === 1 ? "Tomorrow" : n > 1 && n <= 60 ? `In ${n} days` : "Coming soon")), h("div.badges.r", {}, h("span.tag", {}, "Trailer")), h("div.badges.b", {}, dlTag(t.id))]), h("div.name", {}, t.title), h("div.sub", {}, soonWhen(t)[0] || "No date yet")); }
const ratedShelf = kind => slider(kind === "film" ? "Highly rated films you haven't watched" : "Highly rated shows", poster(mix(ofKind(kind).filter(t => !t.watched && t.rating >= (kind === "film" ? 7.5 : 8))).slice(0, 20)));
function grouped(kind, of) { const m = new Map(); for (const t of ofKind(kind)) for (const g of of(t)) m.has(g) ? m.get(g).push(t) : m.set(g, [t]); return m; }
const genreMap = kind => grouped(kind, t => t.genres), collMap = kind => new Map([...grouped(kind, t => t.collection ? [t.collection] : [])].filter(([, l]) => l.length > 1));
const genreShelves = (kind, n) => mix([...genreMap(kind)].filter(([, l]) => l.length > 11).map(([g, l], i) => ({id: i + 1, g, l}))).slice(0, n).map(({g, l}) => slider(`${g} ${kind === "film" ? "films" : "shows"} to try`, poster(mix(l.filter(t => !t.watched)).slice(0, 20)), {all: `#/${WORD[kind]}/categories/${enc(g)}`}));

function recommended(kind) {
  const recent = ofKind(kind).filter(t => t.year).sort((a, b) => b.year - a.year || b.added - a.added).slice(0, 20), c = mix([...collMap(kind)].filter(([, l]) => l.length > 2).map(([n, l], i) => ({id: i + 1, n, l})))[0];
  show(tabs(kind, "recommended"), contShelf(kind), newShelf(kind), slider(kind === "film" ? "Latest releases" : "Latest shows", poster(recent)), ratedShelf(kind),
    c ? slider((kind === "film" ? "Box set: " : "From ") + c.n, poster(c.l.sort((a, b) => (a.year || 0) - (b.year || 0)).slice(0, 20)), kind === "film" ? {all: `#/films/collections/${enc(c.n)}`} : {}) : null, genreShelves(kind, 3), soonShelf(kind));
}
function collections(kind, name) {
  const all = collMap(kind), l = name && all.get(name), byYear = l => [...l].sort((a, b) => (a.year || 0) - (b.year || 0) || a.title.localeCompare(b.title));
  if (l) return group(kind, "collections", name, byYear(l));
  const names = [...all].sort((a, b) => a[0].localeCompare(b[0]));
  show(tabs(kind, "collections"), h("div.bar", {}, h("h2", {}, "Box sets ", h("span.mut", {}, names.length))),
    names.length ? h("div.grid", {}, names.map(([n, l]) => h("a.tile.stack", {href: `#/films/collections/${enc(n)}`}, picture({title: n, poster: LIB.sets?.includes(n) ? "/api/boxset?name=" + enc(n) : byYear(l)[0].poster}, h("span.tag", {}, l.length)), h("div.name", {}, n), h("div.sub", {}, some(kind, l.length)))))
      : h("p.empty", {}, "No box sets yet. One appears when you have two or more films that belong together."));
}
function categories(kind, name) {
  const all = genreMap(kind), l = name && all.get(name), used = new Set();
  if (l) return group(kind, "categories", name, best(l));
  show(tabs(kind, "categories"), all.size ? h("div.cats", {}, [...all].sort((a, b) => a[0].localeCompare(b[0])).map(([n, l]) => {
    const f = best(l).find(t => !used.has(t.id)) || l[0], img = h("img", {src: `/api/art/${f.id}/wide`, alt: "", loading: "lazy"}); used.add(f.id); img.addEventListener("error", () => img.remove());
    return h("a.cat", {href: `#/${WORD[kind]}/categories/${enc(n)}`}, img, h("span", {}, h("b", {}, n), h("span.sub", {}, some(kind, l.length)))); })) : h("p.empty", {}, "No categories yet."));
}
const group = (kind, tab, name, l) => show(tabs(kind, tab), h("div.bar", {}, h("h2", {}, name + " ", h("span.mut", {}, l.length)), h("a.quietlink", {href: `#/${WORD[kind]}/${tab}`}, tab === "categories" ? "All categories" : "All box sets")), h("div.grid", {}, poster(l)));
function section(kind, tab, name) {
  try { name = name && decodeURIComponent(name); } catch { name = ""; }
  if (tab === "library") browse(kind); else if (tab === "collections" && kind === "film") collections(kind, name); else if (tab === "categories") categories(kind, name); else recommended(kind);
}
const plain = s => s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
function search(q) {
  const words = plain(q).split(" "), l = LIB.titles.filter(t => { const n = plain(t.title + " " + (t.year || "")); return words.every(w => n.includes(w)); })
    .sort((a, b) => plain(b.title).startsWith(words[0]) - plain(a.title).startsWith(words[0]));
  show(h("div.bar", {}, h("h1", {}, "Results for “" + q + "”")), l.length ? h("div.grid", {}, l.slice(0, 200).map(t => tile(t))) : h("p.empty", {}, "Nothing found. Check the spelling, or try one word of the title."));
}

function face(p) {
  const img = p.photo ? h("img", {src: p.photo, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}) : null;
  img?.addEventListener("error", () => img.remove());
  return h("div.face", {}, p.name.split(/\s+/).map(w => w[0]).slice(0, 2).join(""), img);
}
const tmdbPic = p => p ? "https://image.tmdb.org/t/p/w342" + p : "";
// 0.76: a review from TMDB, and the scores, for titles here and in Discover
const tmdbReview = r => h("article.review", {}, h("div", {}, h("b", {}, r.by), h("div.sub", {}, [r.date ? new Date(r.date + "T12:00").toLocaleDateString("en-GB", {day: "numeric", month: "short", year: "numeric"}) : null, r.score ? `★ ${r.score}/10` : null].filter(Boolean).join("  ·  "))), h("p.clamp", {}, r.text),
  /^https:\/\//.test(r.link) ? h("a.quietlink", {href: r.link, target: "_blank", rel: "noopener noreferrer", "aria-label": `Read the full review by ${r.by}`}, "Full review on TMDB ↗") : null);
const scoreLine = sc => { const chip = (cls, name, val) => val ? h("span.score." + cls, {title: name}, h("b", {}, name), " " + val) : null;
  return Object.keys(sc).length ? h("div.scores", {}, chip("imdb", "IMDb", sc.imdb && sc.imdb.toFixed(1)), chip("rt", "Rotten Tomatoes", sc.rt && sc.rt + "%"), chip("mc", "Metacritic", sc.mc), chip("tmdb", "TMDB", sc.tmdb && sc.tmdb + "%")) : null; };
const personLink = (p, tid) => `#/person/${enc(p.name)}/` + (p.pid ? "p" + p.pid : "t" + tid);
const PSORT = {by: "new", side: false};
// 0.70: everyone in a title can be opened, and their page has everything they've made. ref: p + TMDB's number, or t + the title they were picked from
async function personPage(name, ref, more) {
  try { name = decodeURIComponent(name); } catch { }
  if (more && ref) return missingPage(name, ref.slice(1), more);
  const at = location.hash, here = () => location.hash === at && LIB; let d;
  const ask = () => api(`person?name=${enc(name)}` + (/^p\d+$/.test(ref || "") ? "&pid=" + ref.slice(1) : /^t\d+$/.test(ref || "") ? "&title=" + ref.slice(1) : ""));
  try { d = await ask(); } catch (e) { if (here()) show(h("p.empty", {}, e.message)); return; }
  if (!here()) return;
  drawPerson(d, name);
  for (let i = 0; d.state === "wait" && i < 15; i++) {           // being fetched: a few seconds, the first time only
    await new Promise(r => setTimeout(r, i < 4 ? 1000 : 2500)); if (!here()) return;
    let n; try { n = await ask(); } catch { continue; }
    if (!here()) return;
    if (n.state !== "wait") { d = n; drawPerson(d, name); return; }
  }
  if (d.state === "wait") drawPerson({...d, state: "off"}, name);
}
function drawPerson(d, name) {
  const by = new Map(LIB.titles.map(t => [t.id, t])), owned = d.titles.filter(x => by.has(x.id)), gone = d.missing || [], a = d.about, body = h("div");
  const date = s => s ? new Date(s + "T12:00").toLocaleDateString("en-GB", {day: "numeric", month: "long", year: "numeric"}) : "";
  const age = (from, to) => { const x = new Date(from), y = to ? new Date(to) : new Date(); return y.getFullYear() - x.getFullYear() - (y.getMonth() < x.getMonth() || y.getMonth() === x.getMonth() && y.getDate() < x.getDate() ? 1 : 0); };
  const facts = a ? [a.born ? `Born ${date(a.born)}` + (a.died ? "" : ` (${age(a.born)})`) : "", a.died ? `Died ${date(a.died)}` + (a.born ? ` (aged ${age(a.born, a.died)})` : "") : "", a.place].filter(Boolean).join("  ·  ") : "";
  const did = x => [x.role ? (/^(self|himself|herself|themselves)\b/i.test(x.role) ? "as themselves" : "as " + x.role) : "", (x.jobs || []).join(", ")].filter(Boolean).join("  ·  ");
  const order = l => [...l].sort((x, y) => PSORT.by === "best" ? (y.rating || 0) - (x.rating || 0) : (y.date || String(y.year || "")).localeCompare(x.date || String(x.year || "")));
  const line = d.total ? `You have ${owned.filter(x => !x.side).length} of ${d.total}` : plural(owned.length, "title") + " in your library";
  const mineTile = x => { const e = tile(by.get(x.id)), w = did(x); if (w) e.append(h("div.sub", {}, w)); return e; };
  const goneTile = x => h("a.tile", {href: `#/person/${enc(d.name || name)}/p${d.pid}/${x.t}${x.id}`}, picture({title: x.title, poster: tmdbPic(x.poster) || "data:,"}, [x.asked ? h("div.badges.l", {}, h("span.tag.acc", {}, "Requested")) : null, x.rating ? h("span.rate", {}, "★ " + x.rating) : null]),
    h("div.name", {}, x.title), h("div.sub", {}, x.year || "No date yet"), did(x) ? h("div.sub", {}, did(x)) : null);
  let all = false;
  const draw = () => {
    const fit = l => order(PSORT.side ? l : l.filter(x => !x.side)), mine = fit(owned), rest = fit(gone), side = [...owned, ...gone].filter(x => x.side).length;
    const tick = h("input", {type: "checkbox", checked: PSORT.side, onchange: () => { PSORT.side = tick.checked; draw(); }}); tick.checked = PSORT.side;
    body.replaceChildren(...[owned.length + gone.length > 1 && d.about ? h("div.psort", {}, h("div.seg", {role: "group", "aria-label": "Order"}, [["new", "Newest"], ["best", "Best rated"]].map(([k, n]) => h("button", {type: "button", "aria-pressed": String(PSORT.by === k), onclick: () => { PSORT.by = k; draw(); }}, n))),
        side ? h("label.tick", {}, tick, `Talk shows and as themselves (${side})`) : null) : null,
      mine.length ? [h("h2", {}, "In your library"), h("div.grid", {}, mine.map(mineTile))] : null,
      rest.length ? [h("h2", {}, "Not in your library"), h("div.grid", {}, (all ? rest : rest.slice(0, 36)).map(goneTile)), rest.length > 36 && !all ? h("button.gap", {onclick: () => { all = true; draw(); }}, `Show all ${rest.length}`) : null] : null].flat(2).filter(Boolean));
  };
  draw();
  const bio = a?.bio ? h("p.bio", {}, a.bio) : null, full = bio && a.bio.length > 330 ? h("button.quiet", {"aria-expanded": "false", onclick: () => { const on = bio.classList.toggle("open"); full.textContent = on ? "Less" : "Read more"; full.setAttribute("aria-expanded", String(on)); }}, "Read more") : null;
  show(backBtn(), h("div.who", {}, face({name: d.name || name, photo: d.photo}), h("div", {}, h("h1", {}, d.name || name), h("div.mut", {}, line), facts ? h("div.mut", {}, facts) : null, d.state === "wait" ? h("div.mut", {role: "status"}, "Getting the rest of their films and shows…") : null)),
    bio, full, body, slider("Often works with", (d.with || []).map(p => h("a.actor", {href: personLink(p)}, face(p), h("div.name", {}, p.name), h("div.sub", {}, `${p.n} together`)))));
}
// something they made that isn't in the library
async function missingPage(name, pid, ref) {
  const at = location.hash, here = () => location.hash === at && LIB, url = `person/${+pid}/title/${ref[0]}/${+ref.slice(1)}`; let d;
  try { d = await api(url); } catch (e) { if (here()) show(h("p.empty", {}, e.message)); return; }
  if (!here()) return;
  const acts = h("div.acts"), said = h("p.mut", {role: "status"});
  const draw = () => {
    said.textContent = d.request ? d.request.said + (d.request.note ? ": " + d.request.note : "") : d.wait ? "Checking whether it can be requested…" : "";
    const ask = d.own ? d.here ? null : h("a.btn.main", {href: `#/discover/${d.t}${d.id}`}, d.may_request ? "Request" : "More about it") : d.may_request && !d.here && d.key && (!d.request || d.request.state === "failed") ? h("button.main", {onclick: async () => { ask.disabled = true;
      try { const r = await api(url + "/request", {}); said.textContent = r.said + ". It reaches Seerr within a minute."; ask.remove(); DISC.at = 0; } catch (e) { toast(e.message); ask.disabled = false; } }}, "Request") : null;
    acts.replaceChildren(...[d.here ? h("a.btn.main", {href: "#/title/" + d.here}, "Open in your library") : null, ask, h("a.btn", {href: `#/person/${enc(name)}/p${+pid}`}, "‹ " + name)].filter(Boolean));
  };
  draw();
  const facts = [d.year || "No date yet", d.kind === "show" ? "Series" : "Film", d.rating ? "★ " + d.rating : null, d.genres.join(", ")].filter(Boolean).join("  ·  "), who = [d.role ? "as " + d.role : "", d.jobs.join(", ")].filter(Boolean).join("  ·  ");
  show(backBtn(), h("section.hero", {}, picture({title: d.title, poster: tmdbPic(d.poster) || "data:,"}), h("div", {}, h("h1", {}, d.title), h("div.mut", {}, facts), who ? h("div.mut", {}, `${name}  ·  ${who}`) : null, h("p", {}, d.overview || "No description yet."), acts, said)));
  for (let i = 0; d.wait && i < 12; i++) { await new Promise(r => setTimeout(r, 1500)); if (!here()) return; try { d = await api(url); } catch { continue; } if (!here()) return; if (!d.wait) draw(); }
  if (d.wait) { d.wait = false; draw(); said.textContent = "It can't be requested at the moment. Try again later."; }
}
// "Directed by", "Written by" and so on, each name opening their page
function crewLines(t) {
  const c = t.crew || [], line = (job, words) => { const l = c.filter(p => p.job === job); return l.length ? h("span", {}, words + " ", l.flatMap((p, i) => [i ? ", " : "", h("a", {href: personLink(p)}, p.name)])) : null; };
  const l = [c.some(p => p.job === "Creator") ? line("Creator", "Created by") : line("Director", "Directed by"), line("Writer", "Written by"), line("Cinematographer", "Filmed by"), line("Composer", "Music by")].filter(Boolean);
  return l.length ? h("p.mut.crew", {}, l) : t.directors.length ? h("p.mut", {}, "Directed by " + t.directors.join(", ")) : null;
}
async function titlePage(id, season, ep) {
  let t;
  try { t = await api("title/" + id); } catch (e) { if (LIB) show(h("p.empty", {}, e.message)); return; }
  if (!location.hash.startsWith("#/title/" + id)) return;
  const film = t.kind === "film", facts = [t.year, t.runtime && film ? t.runtime + " min" : null, t.cert, t.rating ? "★ " + t.rating : null, t.genres.slice(0, 3).join(", ")].filter(Boolean).join("  ·  ");
  const mark = async (it, done) => { await api("watched/" + t.id, {season: it.season, ep: it.ep, done}); await load(); titlePage(id, season, ep); };
  const rl = reportsLine(t);
  // the version menu; with only one version it's just text
  const buttons = it => {
    let f = it.files[0];
    const sel = it.files.length > 1 ? h("select", {"aria-label": "Version", onchange: e => f = it.files[e.target.value]}, it.files.map((x, i) => h("option", {value: i}, (x.uhd ? "4K · " : "") + x.label))) : null;
    const go = pos => openPlayer(t, it, f, pos);
    return [it.pos ? h("button.main", {onclick: () => go(it.pos)}, "Resume " + clock(it.pos)) : h("button.main", {onclick: () => film ? playFilm(t, it, f) : go(0)}, "Play"),
      it.pos && film ? h("button", {onclick: () => go(0)}, "Start again") : null, sel,
      h("button.watchbtn" + (it.done ? ".on" : ""), {type: "button", "aria-pressed": String(it.done), title: it.done ? "Watched. Press to mark it unwatched" : "Mark as watched",
        onclick: () => mark(it, !it.done)}, h("span.wtick", {"aria-hidden": "true"}, "✓"), it.done ? " Watched" : " Mark watched"),
      h("button.quiet.rbtn", {type: "button", "aria-label": `Report an issue with ${film ? t.title : epName(it)}`, onclick: () => reportBox(f, film ? t.title : `${t.title} ${epName(it)}`, rl.reload)}, "Report an issue")];
  };
  const body = [];
  const extra = x => { const f = {id: x.id}, it = {season: 0, ep: 0, files: [f]}; openPlayer({title: t.title, year: x.name, kind: "film", items: [it]}, it, f, 0); };
  const trailer = t.extras.find(x => x.name === "Trailer"), tb = trailer ? h("button", {onclick: () => extra(trailer)}, "Trailer") : null;
  const again = () => titlePage(id, season, ep);
  if (film) { const b = buttons(t.items[0]).filter(Boolean); b.splice(1, 0, tb, listButton(t.id), addToList(t.id), tripButton(t.id)); b.push(...posterButtons(t, again)); body.push(h("div.acts", {}, b)); } else {
    const all = async done => { try { await api("watched/" + t.id, {done, whole: true}); await load(); titlePage(id, season, ep); toast(`The whole show is marked as ${done ? "watched" : "unwatched"}.`); } catch (e) { toast(e.message); } };
    body.push(h("div.acts", {}, tb, t.ref ? h("a.btn", {href: "#/discover/" + t.ref}, "More seasons") : null, listButton(t.id), addToList(t.id), tripButton(t.id), t.items.some(i => !i.done) ? h("button.quiet", {onclick: () => all(true)}, "Mark whole show watched") : null,
      t.items.some(i => i.done || i.pos) ? sure("Mark whole show unwatched", "Press again to mark it all unwatched", () => all(false)) : null, ...posterButtons(t, again))); }
  const by = new Map(LIB.titles.map(x => [x.id, x]));
  const more = [
    slider(film ? "Actors" : "Cast", t.cast.map(p => h("a.actor", {href: personLink(p, t.id)}, face(p), h("div.name", {}, p.name), h("div.sub", {}, p.role)))),
    ownReviews(t),
    slider("Latest reviews", t.latest.map(tmdbReview), {cls: "reviews"}),
    slider("Critics' reviews", t.reviews.map(r => h("article.review", {}, h("div", {}, h("b", {}, r.by), h("div.sub", {}, r.source)), r.good == null ? null : h("div.verdict" + (r.good ? ".good" : ".bad"), {}, r.good ? "Positive" : "Negative"), h("p", {}, r.text),
      /^https?:\/\//.test(r.link) ? h("a.quietlink", {href: r.link, target: "_blank", rel: "noopener noreferrer", "aria-label": `Read the full review by ${r.by}`}, "Full review ↗") : null)), {cls: "reviews"}),
    slider("Extras", t.extras.map(x => wideCard(`Play ${x.name}: ${t.title}`, h("img", {src: `/api/art/${t.id}/wide`, alt: "", loading: "lazy"}), t.title, x.name, t.title, null, () => extra(x))), {wide: true}),
    slider(film ? "Similar films" : "Similar shows", poster(t.similar.map(i => by.get(i)).filter(Boolean)))];
  if (t.seasons && isMain()) more.push(seasonPick(t));
  const nx = t.next, nextLine = nx ? h("div.next", {}, (nx.ep === 1 ? (nx.season === 1 ? "New series " : `Season ${nx.season} starts `) : `Next episode, S${nx.season} E${nx.ep}, `) + niceWhen(nx.at)) : null;
  const scoreRow = scoreLine(t.scores || {});
  // a full-width backdrop, with the poster, the logo and everything else over it
  const back = h("img.back", {src: t.fanart + "?small=1", alt: ""}); back.addEventListener("error", () => back.remove()); back.addEventListener("load", () => back.classList.add("in"));
  const hero = h("section.tophero", {}, back, backBtn(t.sport ? "#/sports" : film ? "#/films" : "#/shows"), h("div.heroin", {}, picture(t), h("div.heroinfo", {}, titleMark(t), h("div.facts", {}, facts), scoreRow, nextLine, dlLine(t.id), rl,
    h("p.over", {}, t.overview || "No description yet."), crewLines(t), body)));
  if (film) return show(hero, more);
  const seasons = [...new Set(t.items.map(i => i.season))].sort((a, b) => (a || 999) - (b || 999));
  const next = t.items.find(i => i.pos) || t.items.find(i => i.season && !i.done) || t.items[0];
  const sport = LIB.titles.find(x => x.id === t.id)?.sport;              // sports open on the newest year
  const list = h("ol.eps"), want = season != null ? +season : sport && seasons.length ? Math.max(...seasons) : next.season;
  const draw = s => list.replaceChildren(...t.items.filter(i => i.season === s).map(i => h("li", {id: `e${i.season}-${i.ep}`}, h("span.n", {}, i.ep + (i.ep_end > i.ep ? "–" + i.ep_end : "")),
    h("button.stillbox" + (i.done ? ".seen" : ""), {type: "button", "aria-label": `Play ${i.title || "episode " + i.ep}`, onclick: () => openPlayer(t, i, i.files[0], i.pos || 0)},
      h("img.still", {src: i.still || `/api/art/${t.id}/wide`, alt: "", loading: "lazy", onerror: e => { e.target.onerror = null; e.target.src = t.poster; }}),
      h("span.playico", {"aria-hidden": "true"}, "▶"), i.done ? h("span.wallseen", {"aria-hidden": "true"}, "✓") : null,
      i.pos && i.dur ? h("div.prog", {}, h("i", {"width%": 100 * i.pos / i.dur})) : null),
    h("div.about", {}, h("b", {}, i.title || "Episode " + i.ep, i.done ? h("span.sub", {}, "  Watched") : null), i.overview ? h("p", {}, i.overview) : null,
      i.pos && i.dur ? h("div.sub", {}, `${clock(i.dur - i.pos)} left`) : null), h("div.acts", {}, buttons(i)))));
  const sname = s => s ? (sport ? String(s) : "Season " + s) : "Specials", head = h("h2.seasonhead", {}, sname(want));
  const cards = (t.season_cards || seasons.map(s => ({season: s, eps: t.items.filter(i => i.season === s).length, watched: 0, poster: t.poster}))).map(x =>
    h("button.tile.season" + (x.season === want ? ".on" : ""), {type: "button", "aria-pressed": String(x.season === want), onclick: e => {
      draw(x.season); head.textContent = sname(x.season); e.currentTarget.parentNode.querySelectorAll(".season").forEach(b => { const on = b === e.currentTarget; b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); }); }},
      picture({title: sname(x.season), poster: x.poster}, x.watched && x.watched === x.eps ? h("span.tag.seen", {}, "Watched") : null),
      h("div.name", {}, sname(x.season)), h("div.sub", {}, plural(x.eps, "episode") + (x.watched && x.watched < x.eps ? `  ·  ${x.watched} watched` : ""))));
  show(hero, seasons.length > 1 ? slider("Seasons", cards) : null, head, list, more);
  draw(want);
  if (ep != null) document.getElementById(`e${season}-${ep}`)?.scrollIntoView({block: "center"});
}

// ---------- Chromecast ----------
// Google's sender script only loads where casting can work: Chrome on Android or a computer, at an https address.
// Safari, and every browser on an iPhone or iPad, can't cast from a web page.
const CAST = {ok: false, ctx: null, rp: null, rc: null, state: "", hooks: new Set()};
CAST.connected = () => CAST.ok && CAST.state === "CONNECTED";
CAST.devices = () => CAST.ok && !!CAST.state && CAST.state !== "NO_DEVICES_AVAILABLE";
CAST.name = () => CAST.ctx?.getCurrentSession()?.getCastDevice()?.friendlyName || "the TV";
CAST.tell = (field, value) => CAST.hooks.forEach(fn => { try { fn(field, value); } catch (e) { console.error(e); } });
if (isSecureContext && window.chrome && !/iPhone|iPad|iPod/.test(navigator.userAgent)) {
  window.__onGCastApiAvailable = ok => {
    if (!ok || !window.cast?.framework) return;
    const f = cast.framework, ctx = CAST.ctx = f.CastContext.getInstance();
    ctx.setOptions({receiverApplicationId: chrome.cast.media.DEFAULT_MEDIA_RECEIVER_APP_ID, autoJoinPolicy: chrome.cast.AutoJoinPolicy.ORIGIN_SCOPED});
    CAST.rp = new f.RemotePlayer(); CAST.rc = new f.RemotePlayerController(CAST.rp); CAST.ok = true;
    ctx.addEventListener(f.CastContextEventType.CAST_STATE_CHANGED, e => { CAST.state = e.castState; CAST.tell("state"); });
    CAST.rc.addEventListener(f.RemotePlayerEventType.ANY_CHANGE, e => CAST.tell(e.field, e.value));
    CAST.state = ctx.getCastState(); CAST.tell("state");
  };
  document.head.append(h("script", {src: "https://www.gstatic.com/cv/js/sender/v1/cast_sender.js?loadCastFramework=1", async: true}));
}

// ---------- AirPlay (Safari on iPhone, iPad and Mac) ----------
// The page plays through hls.js, which hides AirPlay. So the video also gets a plain HLS address with its own key:
// the Apple TV is handed that one and fetches the same stream itself.
const AIRPLAY = !!window.WebKitPlaybackTargetAvailabilityEvent;
function airplayFor(v, me, url, restart) {
  if (!AIRPLAY || !url) return;
  v.querySelectorAll("source[data-air]").forEach(x => x.remove());
  v.disableRemotePlayback = false;
  v.append(h("source", {type: "application/x-mpegURL", src: url, "data-air": ""}));
}
function airplayButton(v, me, restart) {
  const b = h("button.airbtn", {hidden: true, onclick: () => { try { v.webkitShowPlaybackTargetPicker(); } catch { toast("AirPlay isn't available here."); } }}, "AirPlay");
  if (!AIRPLAY) return b;
  v.addEventListener("webkitplaybacktargetavailabilitychanged", e => { b.hidden = e.availability !== "available"; });
  v.addEventListener("webkitcurrentplaybacktargetiswirelesschanged", () => {
    if (P !== me) return;
    const on = !!v.webkitCurrentPlaybackTargetIsWireless; if (on === !!me.airplay) return;
    me.airplay = on; b.textContent = on ? "AirPlay: on TV" : "AirPlay";
    if (on) { me.hls?.stopLoad(); me.say("Playing on the TV with AirPlay"); }
    else { me.say(""); me.retries = 0; restart(); }            // back from the TV: carry on here
  });
  return b;
}

// ---------- player ----------
const MS = window.ManagedMediaSource || window.MediaSource, can = c => !!(MS && MS.isTypeSupported(`video/mp4; codecs="${c}"`));
const CAPS = {hevc: can("hvc1.1.6.L123.B0"), hevc10: can("hvc1.2.4.L153.B0")};

// Automatic quality: a step down when the film keeps stopping to load, and back up after five good minutes. The Apple TV app does the same.
class Pace {
  constructor() { this.waiting = null; this.played = false; this.stalls = []; this.clean = null; this.tried = null; this.gaveUp = false; }
  began() { this.waiting = null; this.played = false; }
  tick(t, waiting, speed, need) {                   // need: kbit/s for the next step up, or null at the top
    this.clean ??= t;
    if (waiting) {
      if (this.waiting == null) { this.waiting = this.clean = t; if (this.played) this.stalls.push(t); }
      this.stalls = this.stalls.filter(x => t - x < 120);
      if (t - this.waiting < (this.played ? 5 : 20) && this.stalls.length < 3) return null;
      if (this.tried != null && t - this.tried < 180) this.gaveUp = true;
      this.stalls = []; this.clean = t; this.began(); return "down";
    }
    this.waiting = null; this.played = true;
    if (need != null && !this.gaveUp && t - this.clean >= 300 && speed >= need * 1.8) { this.tried = this.clean = t; this.began(); return "up"; }
    return null;
  }
}
// Sleep timer: carries on through the next episode or a change of channel.
const nap = {at: 0, end: false, mins: 0, due: () => nap.at && Date.now() >= nap.at, off() { nap.at = 0; nap.end = false; nap.mins = 0; }};
function napPick(film) {
  const s = h("select", {"aria-label": "Sleep timer"}, [["", "Off"], ["30", "30 minutes"], ["60", "1 hour"], ["90", "1½ hours"], ...(film ? [["end", "End of this"]] : [])].map(([v, n]) => h("option", {value: v, selected: v === (nap.end ? "end" : nap.mins ? String(nap.mins) : "")}, n)));
  s.onchange = () => { nap.off(); if (s.value === "end") nap.end = true; else if (s.value) { nap.mins = +s.value; nap.at = Date.now() + nap.mins * 60000; } if (s.value) toast(nap.end ? "Stopping at the end of this one." : `Stopping at ${hm(nap.at / 1000)}.`); };
  return opt("Sleep timer", s);
}
// 0.73: the player's controls: pictures for the everyday ones, and everything else under Subtitles and Settings
const PICS = {play: '<path d="M7 4.5v15l12.5-7.5z" fill="currentColor" stroke="none"/>', pause: '<path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" fill="currentColor" stroke="none"/>',
  back: '<path d="M4 12a8 8 0 1 0 2.6-5.9M4 4v4.5h4.5"/>', on: '<path d="M20 12a8 8 0 1 1-2.6-5.9M20 4v4.5h-4.5"/>', next: '<path d="M6 5v14l10-7z" fill="currentColor" stroke="none"/><path d="M18.5 5v14"/>',
  loud: '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/><path d="M15.500 9a4.200 4.200 0 0 1 0 6M18 6.500a8 8 0 0 1 0 11"/>', mute: '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/><path d="m16 9.500 5 5M21 9.500l-5 5"/>',
  subs: '<rect x="3" y="5" width="18" height="14" rx="2.500"/><path d="M6.500 12h4M13.500 12h4M6.500 15.500h7M16 15.500h1.500"/>', gear: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  pip: '<rect x="3" y="5" width="18" height="14" rx="2"/><rect x="12" y="11.500" width="6.500" height="5" fill="currentColor"/>', full: '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>'};
const pic = (name, word, n) => { const e = document.createElementNS("http://www.w3.org/2000/svg", "svg"); e.setAttribute("viewBox", "0 0 24 24"); e.setAttribute("aria-hidden", "true"); e.innerHTML = PICS[name]; return [e, n ? h("b", {"aria-hidden": "true"}, n) : null, word ? h("span", {}, word) : null].filter(Boolean); };
const picB = (name, label, onclick, o = {}) => h("button.pb" + (o.cls || ""), {type: "button", "aria-label": label, title: label, onclick}, ...pic(name, o.word, o.n));
const playPic = (b, paused) => { b.replaceChildren(...pic(paused ? "play" : "pause")); b.ariaLabel = b.title = paused ? "Play" : "Pause"; b.setAttribute("aria-label", b.title); };
// the loudness slider with its speaker, which switches the sound off and on
function volPart(vol) {
  let was = +vol.value || 1; const b = picB("loud", "Mute", () => { if (+vol.value) { was = +vol.value; vol.value = 0; } else vol.value = was; vol.oninput(); said(); }, {cls: ".mute"});
  const said = () => { const off = !+vol.value; b.replaceChildren(...pic(off ? "mute" : "loud")); b.title = off ? "Sound on" : "Mute"; b.setAttribute("aria-label", b.title); };
  vol.addEventListener("input", said); said(); return h("span.volpart", {}, b, vol);
}
// the lists that open above the controls: one at a time. Escape, a press on the picture or the same button closes them
function panels(wake) {
  const all = [], shut = () => { const was = all.some(p => !p.box.hidden); all.forEach(p => { p.box.hidden = true; p.b.setAttribute("aria-expanded", "false"); }); return was; };
  return {shut, open: () => all.some(p => !p.box.hidden), add(name, word, rows) {
    const box = h("div.ctlpanel", {hidden: true, role: "group", "aria-label": word}, h("div.phead", {}, h("b", {}, word), h("button.pb", {type: "button", "aria-label": "Close " + word.toLowerCase(), onclick: () => { shut(); b.focus(); wake(); }}, "✕")), ...rows);
    const b = picB(name, word, () => { const was = !box.hidden; shut(); if (!was) { box.hidden = false; b.setAttribute("aria-expanded", "true"); } wake(); }, {cls: ".word", word}); b.setAttribute("aria-expanded", "false"); all.push({box, b}); return [b, box]; }};
}
const opt = (name, el, hidden) => h("label.ctlrow", {hidden}, h("span", {}, name), el);
// what each size needs, at the picture quality chosen on the Transcoding page; no smaller sizes when nothing may be converted
const sizes = () => [["1080", 8000], ["720", 4000], ["480", 1500]].map(([a, k]) => [a, k * (LIB?.rate || 1)]), stepsBelow = size => sizes().filter(([a]) => +a < size * .9);
// 0.70: trailers before a film, for people who switched them on. Only when a film from the library is started from the beginning, and never on a Chromecast.
async function playFilm(t, it, f) {
  const film = () => openPlayer(t, it, f, 0, {keep: true}), n = LIB.menu?.trailers || 0, at = location.hash;
  if (!n || t.kind !== "film" || CAST.connected()) return film();
  let l; try { l = (await api(`title/${t.id}/before`)).trailers; } catch { l = []; }
  if (location.hash !== at || P && !P.mini) return;               // they went somewhere else meanwhile
  const next = i => { const x = l[i]; if (!x || CAST.connected()) return film();
    const file = {id: x.id}, item = {season: 0, ep: 0, files: [file]}; openPlayer({title: x.title, year: l.length > 1 ? `Coming soon, trailer ${i + 1} of ${l.length}` : "Coming soon", kind: "trailer", items: [item]}, item, file, 0, {keep: true, after: () => next(i + 1), film}); };
  next(0);
}
function openPlayer(title, item, file, pos, o = {}) {
  closePlayer(o.keep);
  const v = h("video", {playsinline: true}), note = h("div.note", {role: "status"}, "Starting…");
  const seek = h("input", {type: "range", min: 0, max: 1, step: 1, value: 0, "aria-label": "Position"}), now = h("span", {}, "0:00"), total = h("span", {}, "");
  const playB = picB("pause", "Pause", () => toggle(), {cls: ".big1"}), subS = h("select", {"aria-label": "Subtitles"}), audS = h("select", {"aria-label": "Audio"});
  const qS = h("select", {"aria-label": "Quality"}, [["auto", "Automatic"], ["best", "Best picture"], ["1080", "1080p"], ["720", "720p"], ["480", "480p"]].filter(([a]) => !+a || !LIB.never && (!LIB.most || +a <= LIB.most)).map(([a, b]) => h("option", {value: a}, b)));
  const vol = h("input.vol", {type: "range", min: 0, max: 1, step: .05, value: localStorage.vol || 1, "aria-label": "Volume"});
  // 0.66: how the sound is mixed, and subtitles that come too early or too late
  const sndS = h("select", {"aria-label": "Sound"}, [["normal", "Normal"], ["clear", "Clearer speech"], ["night", "Night"]].map(([a, b]) => h("option", {value: a, selected: a === (LIB.menu?.sound || "normal")}, b)));
  const timeSaid = h("b", {role: "status"}), timeReset = h("button", {onclick: () => nudge(0)}, "Reset");
  const timeRow = h("div.subtime", {hidden: true, role: "group", "aria-label": "Subtitle timing"}, h("button", {onclick: () => nudge(-.5)}, "◀ Earlier"), timeSaid, h("button", {onclick: () => nudge(.5)}, "Later ▶"), timeReset, h("button", {onclick: () => { timeRow.hidden = true; timing(); wake(); }}, "Done"));
  const timeB = h("button", {hidden: true, "aria-expanded": "false", onclick: () => { lists.shut(); timeRow.hidden = !timeRow.hidden; helpRow.hidden = true; timing(); wake(); }}, "Subtitle timing");
  // 0.69: no subtitles, or bad ones: Bazarr looks for others or matches their timing to the sound
  const helpSaid = h("span", {role: "status"}), fixB = h("button", {onclick: () => askSubs("sync")}, "Fix the timing"), otherB = h("button", {onclick: () => askSubs("other")}, "Try different ones"), undoB = h("button", {onclick: () => askSubs("undo")}, "Put the old ones back");
  const helpRow = h("div.subtime", {hidden: true, role: "group", "aria-label": "Subtitles wrong?"}, helpSaid, fixB, otherB, undoB, h("button", {onclick: () => { helpRow.hidden = true; helping(); wake(); }}, "Done"));
  const helpB = h("button", {hidden: true, onclick: () => { if (finding()) return askSubs("find"); lists.shut(); helpRow.hidden = !helpRow.hidden; timeRow.hidden = true; helpSaid.textContent = ""; timing(); wake(); }}, "Subtitles wrong?");
  const i = title.items.indexOf(item), nextItem = title.kind === "show" ? title.items.slice(i + 1).find(x => x.season >= item.season && item.season) : null;
  const goNext = () => openPlayer(title, nextItem, nextItem.files.find(f => f.uhd === file.uhd) || nextItem.files[0], 0);
  const info = h("span.sub"), soonB = h("button.main", {onclick: () => goNext()}), soon = h("div.nextup", {hidden: true}, h("div.sub", {}, "Next episode"), h("b", {}, nextItem ? epName(nextItem) + "  " + (nextItem.title || "") : ""),
    h("div.acts", {}, soonB, h("button", {onclick: () => { me.declined = true; soon.hidden = true; }}, "Cancel")));
  const castB = h("button.castbtn", {hidden: !CAST.devices(), onclick: () => castToggle()}, "Cast");
  let airB;
  // chapters: marks on the bar and a list to jump to
  const chapS = h("select", {"aria-label": "Chapters", onchange: () => { if (chapS.value !== "") go(+chapS.value); chapS.value = ""; }}), chapL = opt("Chapters", chapS, true), marks = h("div.chmarks", {"aria-hidden": "true"});
  const thumb = h("div.thumb", {hidden: true, "aria-hidden": "true"}, h("i"), h("span")), skipB = h("button.main.skipin", {hidden: true, onclick: () => { skipB.hidden = true; go(me.intro[1]); }}, "Skip Intro");
  // a film's credits: jump to the end, which counts it as watched
  const creditsB = h("button.main.skipin", {hidden: true, onclick: () => { creditsB.hidden = true; const p = rolling(at()); if (p && me.dur - p[1] > 8) return go(p[1]); me.skippedCredits = true; go(Math.max(0, me.dur - 2)); }}, "Skip credits");
  // picture in picture: keep watching in a small window while using the rest of the page or other apps
  const pipOK = document.pictureInPictureEnabled || HTMLVideoElement.prototype.webkitSupportsPresentationMode;
  const pip = () => { try { if (document.pictureInPictureElement) document.exitPictureInPicture(); else if (v.requestPictureInPicture) v.requestPictureInPicture().catch(e => toast("Picture in picture isn't available here.")); else v.webkitSetPresentationMode?.(v.webkitPresentationMode === "picture-in-picture" ? "inline" : "picture-in-picture"); } catch { toast("Picture in picture isn't available here."); } };
  const lists = panels(() => wake()), reportB = file.id > 0 && title.kind !== "trailer" ? h("button", {onclick: () => { lists.shut(); if (!me.casting) v.pause(); reportBox(file, title.kind === "show" ? `${title.title} ${epName(item)}` : title.title); }}, "Report an issue") : null;
  const [subsB, subsP] = lists.add("subs", "Subtitles", [opt("Subtitles", subS), h("div.pacts", {}, timeB, helpB)]); subsB.hidden = true;
  const [setB, setP] = lists.add("gear", "Settings", [opt("Quality", qS), info, opt("Language", audS), opt("Sound", sndS), chapL, napPick(true), reportB ? h("div.pacts", {}, reportB) : null]);
  const ui = h("div.ui", {}, h("div.head", {}, h("button", {onclick: () => leave()}, "‹ Back"), h("div", {}, h("b", {}, title.title), h("div.sub", {}, title.kind === "show" ? epName(item) + "  " + (item.title || "") : title.year || ""))),
    h("div.foot", {}, timeRow, helpRow, h("div.seek", {}, now, h("div.track", {}, thumb, marks, seek), total), subsP, setP, h("div.ctl", {}, picB("back", "Back 10 seconds", () => jump(-10), {n: "10"}), playB, picB("on", "Forward 30 seconds", () => jump(30), {n: "30"}), nextItem ? picB("next", "Next episode", goNext) : null, volPart(vol), h("span.gap"),
      castB, airB = h("span.airslot"), subsB, setB, pipOK ? picB("pip", "Picture in picture: keep watching in a small window", pip, {cls: ".pip"}) : null, picB("full", "Full screen", () => full()))));
  // a trailer before a film: Skip goes on, and so does anything that goes wrong
  const onward = o.after && (() => { if (P === me) { nap.end ? leave() : o.after(); } }), passB = o.after && h("button.main.skipin", {onclick: () => { if (P === me) o.film(); }}, "Skip to the film");
  if (o.after) setTimeout(() => { if (P === me && !me.began) onward(); }, 15000);
  box.replaceChildren(...[v, ui, note, soon, skipB, creditsB, passB].filter(Boolean)); box.hidden = false; document.body.style.overflow = "hidden";
  const me = P = {v, sid: null, offset: 0, dur: 0, hls: null, gen: 0, dragging: false, beat: 0, hide: 0, retries: 0, sub: "", forceConvert: false, started: false, file, item, level: null, pace: new Pace(), declined: false,
    casting: CAST.connected(), castT: 0, castConvert: false, subList: []};
  const rolling = t => (me.parts || []).find(([a, b]) => t >= a && t < b - 3);        // 0.75.6: a scene after the credits isn't skipped
  const at = () => me.seekTo ?? me.offset + (me.casting ? me.castT : v.currentTime);
  me.at = at;
  v.volume = +vol.value;

  const say = me.say = t => { note.textContent = t || ""; note.hidden = !t; };
  airB.replaceWith(airB = airplayButton(v, me, () => start(at())));
  async function start(t, opts = {}) {
    const gen = ++me.gen; me.seekTo = t; say(me.started ? "Loading…" : "Starting…");
    if (me.hls) { me.hls.destroy(); me.hls = null; } v.pause();
    const old = me.sid; me.sid = null;
    let d;
    const casting = me.casting;
    if (casting) { v.removeAttribute("src"); v.load(); }
    try { await stopping; d = await api("play/" + file.id, {start: t, quality: casting && me.castConvert ? "1080" : me.level || qS.value, audio: opts.audio ?? (audS.value ? +audS.value : null), replaces: old,
      hevc: CAPS.hevc && !me.forceConvert, hevc10: CAPS.hevc10 && !me.forceConvert, cast: casting, airplay: AIRPLAY && !casting, burn: me.burn ?? null, sound: sndS.value}); }
    catch (e) { if (gen === me.gen && P === me) { if (timesUpErr(e)) return; if (o.after) return onward(); say(e.message); wake(true); } return; }
    if (gen !== me.gen || P !== me || casting !== me.casting) { fetch("/api/stop/" + d.sid, {method: "POST"}); if (gen === me.gen && P === me) start(t); return; }
    Object.assign(me, {sid: d.sid, offset: d.offset, dur: d.duration, seekTo: casting ? t : null});
    seek.max = Math.floor(d.duration); total.textContent = clock(d.duration);
    info.textContent = me.level ? d.size + "p, slower connection" : d.mode !== "copy" ? d.size + "p converted" : d.size < d.best * .9 ? d.size + "p copy" : "Original picture";
    Object.assign(me, {size: d.size, best: d.best, need: d.need, sheets: d.previews, intro: d.intro, credits: d.credits, parts: d.credit_parts}); me.pace.began();
    const ch = d.chapters || [], len = d.duration || 0;
    chapL.hidden = !ch.length;
    chapS.replaceChildren(h("option", {value: ""}, "Jump to…"), ...ch.map((c, n) => h("option", {value: c.t}, `${c.title || "Chapter " + (n + 1)}  ${clock(c.t)}`)));
    marks.replaceChildren(...(len ? ch.slice(1).map(c => { const i = h("i"); i.style.left = (c.t / len * 100).toFixed(2) + "%"; return i; }) : []));      // the page's rules block style="…"
    if (!me.started) {
      audS.replaceChildren(...d.audios.map(a => h("option", {value: a.index, selected: a.index === d.audio}, a.name)));
      fillSubs(d.subs, d.sub || "");
      audS.parentNode.hidden = d.audios.length < 2; me.started = true; sndS.parentNode.hidden = !d.sound;
    }
    me.help = d.subhelp || null; timing();
    if (casting) return castLoad(d, gen);
    if (window.Hls && Hls.isSupported()) {
      const hl = me.hls = new Hls({startPosition: 0, maxBufferLength: 40, backBufferLength: 30, maxBufferSize: 120e6});
      hl.on(Hls.Events.ERROR, (_, e) => { if (e.fatal && me.hls === hl && !me.airplay) broken(e.type); });
      hl.on(Hls.Events.FRAG_BUFFERED, () => { me.retries = Math.max(0, me.retries - .1); });
      hl.loadSource(d.url); hl.attachMedia(v); airplayFor(v, me, d.airplay);
      if (me.airplay) hl.stopLoad();         // already on the TV: it takes the new address
    } else v.src = d.airplay || d.url;
    subtitles(gen);
    v.play().catch(() => { say(""); wake(true); playPic(playB, true); });
  }
  // ---- on a Chromecast: the TV fetches the video itself, this page is the remote control ----
  async function castLoad(d, gen) {
    const m = chrome.cast.media, url = d.cast.url, mi = new m.MediaInfo(url, "application/x-mpegurl");
    Object.assign(mi, {contentUrl: url, streamType: m.StreamType.BUFFERED, duration: Math.max(1, d.duration - d.offset),
      hlsSegmentFormat: m.HlsSegmentFormat?.FMP4 || "fmp4", hlsVideoSegmentFormat: m.HlsVideoSegmentFormat?.FMP4 || "fmp4"});
    const md = title.kind === "show" ? Object.assign(new m.TvShowMediaMetadata(), {seriesTitle: title.title, title: item.title || epName(item), season: item.season, episode: item.ep})
      : Object.assign(new m.MovieMediaMetadata(), {title: title.title, subtitle: title.year ? String(title.year) : ""});
    if (d.cast.poster) md.images = [new chrome.cast.Image(d.cast.poster)];
    mi.metadata = md;
    const req = new m.LoadRequest(mi); req.currentTime = 0; req.autoplay = true;
    const sub = me.sub && me.subList.find(x => x.id === me.sub);
    if (sub) {                          // only once it's ready: a Chromecast won't wait for subtitles to be read out of the video
      const r = await fetch(`/api/subs/${file.id}/${sub.id}?offset=${d.offset}&shift=${sub.shift || 0}`).catch(() => null);
      if (r?.status === 200) {
        const tr = new m.Track(1, m.TrackType.TEXT);
        Object.assign(tr, {trackContentId: `${d.cast.subs}${sub.id}.vtt?offset=${d.offset}&shift=${sub.shift || 0}`, trackContentType: "text/vtt", subtype: m.TextTrackType.SUBTITLES, name: sub.name, language: sub.lang || "en"});
        mi.tracks = [tr]; req.activeTrackIds = [1];
      } else toast("Those subtitles are still being read. Turn them off and on again in a minute or two.");
    }
    if (gen !== me.gen || P !== me) return;
    say(`Sending to ${CAST.name()}…`); wake(true);
    try { await CAST.ctx.getCurrentSession().loadMedia(req); }
    catch (e) {
      if (gen !== me.gen || P !== me || !me.casting) return;
      if (!me.castConvert && d.mode === "copy") { me.castConvert = true; return start(me.seekTo ?? at()); }        // it couldn't show the original: convert it
      me.seekTo = null; say(`${CAST.name()} couldn't play this. Press Stop casting to watch it here.`); return;
    }
    if (gen !== me.gen || P !== me) return;
    me.castT = 0; me.seekTo = null; playPic(playB, false); say(`Playing on ${CAST.name()}`); castB.textContent = "Stop casting";
    if (CAST.rp && Math.abs(CAST.rp.volumeLevel - vol.value) > .01) vol.value = CAST.rp.volumeLevel;
  }
  async function castToggle() {
    if (me.casting) { CAST.ctx.endCurrentSession(true); return; }       // the hook below brings it back here
    if (!CAST.connected()) { try { await CAST.ctx.requestSession(); } catch { return; } }
    if (P !== me || !CAST.connected()) return;
    const t = at(); me.casting = true; me.castConvert = false; castB.textContent = "Stop casting"; if (me.hls) { me.hls.destroy(); me.hls = null; } v.pause(); start(t);
  }
  function castHook(field, value) {
    if (P !== me) return;
    if (field === "state") {
      castB.hidden = !CAST.devices() && !me.casting;
      if (me.casting && !CAST.connected() && CAST.state !== "CONNECTING") { me.casting = false; castB.textContent = "Cast"; say(""); start(at()); toast("Carrying on here."); }
      return;
    }
    if (!me.casting) return;
    if (field === "currentTime" && me.seekTo == null && typeof value === "number") { me.castT = value; tick(); }
    else if (field === "isPaused") { playPic(playB, value); if (value) save(); }
    else if (field === "volumeLevel" && typeof value === "number") vol.value = value;
    else if (field === "playerState" && value === "IDLE" && me.seekTo == null && me.sid) {
      const why = CAST.ctx.getCurrentSession()?.getMediaSession()?.idleReason;
      if (why === "FINISHED" || at() > me.dur - 15) ended();
      else if (why === "ERROR") say(`${CAST.name()} stopped playing. Press Play to try again.`);
    }
  }
  me.castHook = castHook; CAST.hooks.add(castHook);
  function broken(type) {
    if (o.after && me.retries) return onward();
    if (++me.retries > 3) { say("Playback stopped. Go back and try again, or pick a lower quality."); wake(true); return; }
    if (type === "mediaError") me.forceConvert = true;      // this browser said it could show the original, but can't
    start(at());
  }
  v.addEventListener("error", () => { if (!me.hls && me.sid && P === me && !me.airplay) broken("mediaError"); });
  async function subtitles(gen) {
    [...v.querySelectorAll("track")].forEach(t => t.remove());
    const id = me.sub, turn = me.subTurn = (me.subTurn || 0) + 1; if (!id) return;
    const src = `/api/subs/${file.id}/${id}?offset=${me.offset}&shift=${me.subList.find(x => x.id === id)?.shift || 0}&v=${me.subList.find(x => x.id === id)?.v || 0}`;
    for (let n = 0; n < 200 && P === me && gen === me.gen && turn === me.subTurn; n++) {
      const r = await fetch(src).catch(() => null);
      if (r && r.status === 200) {
        if (P !== me || gen !== me.gen || turn !== me.subTurn) return;
        const tr = h("track", {kind: "subtitles", src, default: true, label: "Subtitles"});
        tr.onload = cuePlace; v.append(tr); tr.track.mode = "showing"; return;
      }
      if (!r || (r.status !== 202 && r.status !== 503)) return toast("Those subtitles couldn't be loaded.");
      if (n === 1) toast("Reading subtitles from the video. The first time can take a minute or two.");
      await new Promise(x => setTimeout(x, 3000));
    }
  }
  function fillSubs(list, pick) {
    me.subList = list; me.sub = pick; subS.parentNode.hidden = !list.length;
    subS.replaceChildren(h("option", {value: ""}, "Off"), ...list.map(s => h("option", {value: s.id, selected: s.id === pick}, s.name)));
  }
  const finding = () => !!me.help?.find && !me.sub;
  function helping() {
    const s = me.sub && me.subList.find(x => x.id === me.sub), can = me.help && (finding() || s);
    helpB.hidden = !can; subsB.hidden = subS.parentNode.hidden && !can; if (!can || finding()) helpRow.hidden = true;
    helpB.textContent = me.asking ? me.asking === "find" ? "Looking…" : "Working…" : finding() ? "Find subtitles" : "Subtitles wrong?";
    if (finding()) helpB.removeAttribute("aria-expanded"); else helpB.setAttribute("aria-expanded", String(!helpRow.hidden));
    fixB.hidden = !s?.ours; undoB.hidden = !me.help?.undo; [fixB, otherB, undoB].forEach(b => b.disabled = !!me.asking); helpB.disabled = !!me.asking && finding();
  }
  async function askSubs(what) {
    if (me.asking) return;
    me.asking = what; helpSaid.textContent = {find: "", other: "Looking for different ones…", sync: "Listening to the sound…", undo: "Putting them back…"}[what]; helping(); wake();
    if (what === "find") toast("Looking for subtitles. You can keep watching.");
    let d, bad = 0;
    try {
      const {job} = await api(`subs/${file.id}/help`, {what, sub: me.sub || ""});
      do {
        await new Promise(x => setTimeout(x, 2000)); if (P !== me) return;
        try { d = await api(`subs/${file.id}/help/${job}`); bad = 0; } catch (e) { if (++bad > 5) throw e; }
      } while (!d || d.wait);
    } catch (e) { d = {note: e.message}; }
    if (P !== me) return;
    me.asking = null; helpSaid.textContent = d.note; if (helpRow.hidden) toast(d.note);
    if (d.subs) {
      const was = me.subList.find(x => x.id === me.sub), list = d.subs.concat(me.subList.filter(x => x.pic)), stay = was?.file ? list.find(x => x.file === was.file)?.id : me.sub, burnt = me.burn != null && !!d.sub;
      me.help = d.subhelp; if (burnt) me.burn = null;
      fillSubs(list, d.sub || stay || "");
      if (burnt || me.casting && d.changed) start(at()); else if (!me.casting && me.burn == null && (d.changed || me.sub !== was?.id)) subtitles(me.gen);
    }
    timing(); wake();
  }
  function timing() {                   // only for subtitles that are text: the others are part of the picture
    const s = me.sub && me.subList.find(x => x.id === me.sub), n = s?.shift || 0;
    timeB.hidden = !s; if (!s) timeRow.hidden = true; timeB.setAttribute("aria-expanded", String(!timeRow.hidden));
    timeSaid.textContent = n ? `${Math.abs(n)} s ${n > 0 ? "later" : "earlier"}` : "Usual timing"; timeReset.hidden = !n; helping(); cuePlace();
  }
  // while the timing is being set, the subtitles go to the top: at the bottom the buttons would cover them
  function cuePlace() { const up = !timeRow.hidden || !helpRow.hidden; v.querySelectorAll("track").forEach(t => [...(t.track.cues || [])].forEach(c => { c.snapToLines = !up; c.line = up ? 14 : "auto"; })); }
  let nudgeT;
  function nudge(by) {                  // several quick presses make one change
    const s = me.subList.find(x => x.id === me.sub); if (!s) return;
    s.shift = by ? Math.max(-120, Math.min(120, (s.shift || 0) + by)) : 0; timing(); wake(); clearTimeout(nudgeT);
    nudgeT = setTimeout(() => {
      api(`subs/${file.id}/${s.id}/shift`, {shift: s.shift}).catch(e => toast(e.message));
      if (P !== me || me.sub !== s.id) return;
      if (me.casting) start(at()); else subtitles(me.gen);          // a Chromecast only takes subtitles with the video
    }, me.casting ? 1500 : 500);
  }
  function go(t) {
    t = Math.max(0, Math.min(t, me.dur - 5)); const local = t - me.offset;
    if (me.airplay) {                  // on the TV: jump within what's made, otherwise start again from there
      const sk = v.seekable, end = sk.length ? sk.end(sk.length - 1) : 0;
      if (me.seekTo == null && local >= 0 && local < end - 1) v.currentTime = local; else start(t);
      return;
    }
    if (me.casting) {                  // the part already made can be jumped to; further on needs a fresh start
      if (me.seekTo == null && local >= 0 && local <= me.castT + 45) { me.castT = local; CAST.rp.currentTime = local; CAST.rc.seek(); tick(); } else start(t);
      return;
    }
    for (let n = 0; n < v.buffered.length; n++) if (me.seekTo == null && local >= v.buffered.start(n) && local < v.buffered.end(n) - 1) { v.currentTime = local; return; }
    start(t);
  }
  function peek(t) {                    // the little picture above the bar
    const s = me.sheets; thumb.hidden = !s || t == null || !me.dur; if (thumb.hidden) return;
    const n = Math.max(0, Math.floor(t / s.every)), per = s.side * s.side, i = Math.min(s.sheets - 1, Math.floor(n / per)), k = n % per, pic = thumb.firstChild;
    pic.style.cssText = `width:${s.w}px;height:${s.h}px;background:#000 url("/api/play/${file.id}/sheet/${i}?v=${s.v}") -${k % s.side * s.w}px -${Math.floor(k / s.side) * s.h}px`;
    thumb.lastChild.textContent = clock(t); thumb.style.left = `clamp(${s.w / 2}px, ${t / me.dur * 100}%, calc(100% - ${s.w / 2}px))`;
  }
  seek.onpointermove = e => { if (e.pointerType === "mouse" && !me.dragging) { const r = seek.getBoundingClientRect(); peek(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * me.dur); } };
  seek.onpointerleave = () => { if (!me.dragging) peek(null); };
  let jumpT, target = null;
  function jump(d) { target = Math.max(0, Math.min((target ?? at()) + d, me.dur - 5)); now.textContent = clock(target); seek.value = target; peek(target); clearTimeout(jumpT); jumpT = setTimeout(() => { const t = target; target = null; peek(null); if (P === me) go(t); }, 350); wake(); }
  function toggle() { if (me.casting) { if (me.sid && me.seekTo == null) CAST.rc.playOrPause(); else if (!me.sid) start(at()); } else if (v.paused) v.play().catch(() => {}); else v.pause(); wake(me.casting); }
  function full() {
    if (document.fullscreenElement) document.exitFullscreen();
    else if (box.requestFullscreen) box.requestFullscreen().catch(() => {});
    else if (v.webkitEnterFullscreen) v.webkitEnterFullscreen();
  }
  function wake(stay) { stay = stay || me.casting || lists.open() || !timeRow.hidden || !helpRow.hidden; ui.classList.remove("off"); clearTimeout(me.hide); if (!stay) me.hide = setTimeout(() => { if (!v.paused && !me.dragging && !ui.contains(document.activeElement?.closest("select"))) ui.classList.add("off"); }, 3500); }
  function save() { if (me.dur && me.started && me.seekTo == null) return api("progress/" + file.id, {pos: at(), dur: me.dur, sid: me.sid}).catch(() => {}); }
  async function leave() { const s = save(); closePlayer(); await s; try { await load(); } catch { return; } if (!P) route(); }
  Object.assign(me, {save, leave, toggle, jump, full, wake, shut: lists.shut});
  subS.onchange = () => {            // a picture subtitle is drawn into the video, so the video starts again with it (or without it)
    const burn = subS.value.startsWith("p") ? +subS.value.slice(1) : null;
    if (burn !== (me.burn ?? null)) { me.burn = burn; me.sub = burn === null ? subS.value : ""; if (burn !== null) toast("Putting the subtitles into the picture. It takes a few seconds."); timing(); return start(at()); }
    me.sub = subS.value; timing(); subtitles(me.gen); };
  sndS.onchange = () => { (LIB.menu ||= {}).sound = sndS.value; api("account/sound", {sound: sndS.value}).catch(() => {}); start(at()); };
  audS.onchange = () => start(at()); qS.onchange = () => { me.level = null; me.pace = new Pace(); start(at()); };
  function quality() {                  // Automatic: is this the right size for the connection?
    if (LIB.never || me.casting || me.airplay || qS.value !== "auto" || !me.sid || me.seekTo != null || v.paused || document.hidden) return;
    const ups = stepsBelow(me.best), i = ups.findIndex(([a]) => a === me.level), up = me.level ? ups[i - 1] || [null, me.need] : null;
    const c = me.pace.tick(performance.now() / 1000, v.readyState < 3, (me.hls?.bandwidthEstimate || 0) / 1000, up && up[1]);
    if (c === "up") me.level = up[0]; else if (c === "down" && stepsBelow(me.size).length) me.level = stepsBelow(me.size)[0][0]; else return;
    start(at()); say(c === "up" ? "Back to a better picture…" : `Slower connection, changing to ${me.level}p…`);
  }
  vol.oninput = () => { if (me.casting) { CAST.rp.volumeLevel = +vol.value; CAST.rc.setVolumeLevel(); return; } v.volume = +vol.value; localStorage.vol = vol.value; };
  seek.oninput = () => { me.dragging = true; now.textContent = clock(seek.value); peek(+seek.value); };
  seek.onchange = () => { me.dragging = false; peek(null); go(+seek.value); wake(); };
  const tick = v.ontimeupdate = () => { const left = me.dur - at(); soon.hidden = !(nextItem && !me.declined && !nap.end && me.sid && me.dur > 180 && (left <= 20 || me.credits && at() >= me.credits[0])); if (!soon.hidden) soonB.textContent = left > 20 ? "Play now" : `Play now (${Math.max(1, Math.ceil(left))})`;
    const t = at(); skipB.hidden = !(me.intro && me.sid && t >= me.intro[0] && t < me.intro[1] - 2);
    creditsB.hidden = !(title.kind === "film" && me.sid && !me.skippedCredits && rolling(t) && t < me.dur - 15);
    if (me.dragging || target != null || me.seekTo != null) return; now.textContent = clock(at()); seek.value = at(); };
  v.onplaying = () => { if (me.casting) return v.pause(); me.began = true; say(""); playPic(playB, false); wake(); };
  v.onwaiting = () => { if (me.sid && !me.casting) say("Loading…"); };
  v.onpause = () => { if (me.casting) return; playPic(playB, true); wake(true); if (me.sid) save(); };
  const ended = v.onended = async () => { if (me.sid && at() > me.dur - 15) { await api("progress/" + file.id, {pos: me.dur, dur: me.dur, sid: me.sid}).catch(() => {}); if (P !== me) return; const stop = nap.end; if (stop) nap.off(); nextItem && !me.declined && !stop ? goNext() : o.after && !stop ? o.after() : leave(); } };
  v.onclick = () => { if (ui.classList.contains("off") || lists.shut()) wake(); else toggle(); };
  box.onmousemove = () => wake();
  ui.onclick = e => { if (e.target === ui && lists.shut()) wake(); };       // the see-through layer over the picture
  if (me.casting) { castB.textContent = "Stop casting"; castB.hidden = false; }
  me.beat = setInterval(save, 10000); me.watch = setInterval(() => { if (nap.due()) { nap.off(); leave(); toast("Sleep timer: stopped, and your place is saved."); return; } quality(); }, 500);
  start(pos || 0);
}
function closePlayer(stayFull) {
  if (!P) return;
  const p = P; P = null; p.gen++; clearInterval(p.beat); clearInterval(p.watch); clearTimeout(p.hide);
  if (p.castHook) { CAST.hooks.delete(p.castHook); if (p.casting && CAST.connected()) CAST.rc.stop(); }
  if (p.hls) p.hls.destroy();
  p.v.pause(); p.v.removeAttribute("src"); p.v.load();
  if (p.sid) stopping = fetch("/api/stop/" + p.sid, {method: "POST", keepalive: true}).catch(() => {});
  if (document.fullscreenElement && !stayFull) document.exitFullscreen().catch(() => {});
  box.hidden = true; box.classList.remove("mini"); box.removeAttribute("style"); box.replaceChildren(); document.body.style.overflow = "";
}
addEventListener("pagehide", () => { if (P?.sid && !P.casting && !P.airplay) navigator.sendBeacon("/api/stop/" + P.sid); });       // a Chromecast carries on
addEventListener("keydown", e => {
  if (!P || P.mini || /SELECT/.test(e.target.tagName) && e.key !== "Escape") return;
  const k = {" ": P.toggle, k: P.toggle, ArrowLeft: () => P.jump(-10), ArrowRight: () => P.jump(30), ArrowUp: P.zap && (() => P.zap(1)), ArrowDown: P.zap && (() => P.zap(-1)), f: P.full, Escape: () => { if (P.shut?.()) P.wake?.(); else if (!document.fullscreenElement) P.leave(); }}[e.key];
  if (!k || (e.key === " " && e.target.tagName === "BUTTON")) return;
  e.preventDefault(); k();
});

// ---------- live TV ----------
const hm = t => new Date(t * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
const live = {list: [], error: null, group: localStorage.liveGroup || "", q: "", timer: 0};
const liveShown = () => {
  const words = plain(live.q).split(" ");
  return live.list.filter(c => (live.q || !sportOnly() || c.sport) && (live.q || !live.group || (live.group === "*" ? c.fav : c.group === live.group)) &&
    (!live.q || words.every(w => plain([c.num, c.name, c.now?.title, c.next?.title].join(" ")).includes(w))));
};
async function liveLoad(at) { const d = await api("live" + (at ? "?list=" + at : "")); live.list = d.channels; live.error = d.error; live.lists = d.lists || []; live.at = at && d.list === at ? at : 0; }
const country = () => +localStorage.liveList || 0;        // 0.65: the list picked in Live TV, on this device. The home page and Sports use the main one
// one page for Live TV and its guide. The channel you were watching carries on in the corner until you pick another.
const onLive = () => location.hash === "#/live", small_ = () => !!P?.mini;
function fitGuide() {                  // the guide fills what's left of the window
  const g = $(".tvg"); if (g) g.style.maxHeight = innerWidth > 1000 ? Math.max(320, innerHeight - g.getBoundingClientRect().top - scrollY - 56) + "px" : "";
}
function placeMini() {                 // the picture sits over the space kept for it at the top of the page
  if (!small_()) return; const r = $("#corner")?.getBoundingClientRect(); if (!r) return;
  Object.assign(box.style, {left: r.left + "px", top: r.top + "px", width: r.width + "px", height: r.height + "px"});
}
addEventListener("resize", () => { fitGuide(); placeMini(); }); addEventListener("scroll", placeMini, {passive: true});
function setMini(on) {
  P.mini = on; box.classList.toggle("mini", on); document.body.style.overflow = on ? "" : "hidden";
  if (on) { if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); } else box.removeAttribute("style");
}
function openLive(ch, mini) {
  if (small_() && P.ch.id === ch.id && P.sid) { if (!mini) { setMini(false); P.wake(); } return; }
  const keep = P?.live ? {quality: P.quality, sid: P.sid, level: P.level} : {}; if (P) P.sid = null;      // changing channel hands the old stream over
  const inFull = !!document.fullscreenElement; closePlayer(inFull);
  const v = h("video", {playsinline: true}), note = h("div.note", {role: "status"}, "Tuning…"), name = h("b"), on = h("div.sub"), info = h("span.sub");
  const playB = picB("pause", "Pause", () => toggle(), {cls: ".big1"}), liveB = h("button", {onclick: () => edge()}, "Go to live"); let airB;
  const recB = h("button", {onclick: async () => { recB.disabled = true; try { const r = await api("recordings", {channel: ch.id, start: ch.now.start}); ch.now.rec = true; bookedToast(r, `Recording ${ch.now.title} until ${hm(ch.now.stop)}.`); } catch (e) { toast(e.message); } title(); }}, "Record");
  const qS = h("select", {"aria-label": "Quality"}, [["auto", "Automatic"], ["1080", "1080p"], ["720", "720p"], ["480", "480p"]].filter(([a]) => a === "auto" || !LIB.most || +a <= LIB.most).map(([a, b]) => h("option", {value: a, selected: a === keep.quality}, b)));
  const audS = h("select", {"aria-label": "Sound"}), audL = opt("Sound", audS, true);
  const vol = h("input.vol", {type: "range", min: 0, max: 1, step: .05, value: localStorage.vol || 1, "aria-label": "Volume"});
  const lists = panels(() => wake()), [setB, setP] = lists.add("gear", "Settings", [opt("Quality", qS), info, audL, napPick(false)]);
  const ui = h("div.ui", {}, h("div.head", {}, h("button", {onclick: () => leave()}, "‹ Back"), h("div", {}, name, on)),
    h("div.foot", {}, setP, h("div.ctl", {}, playB, h("button", {onclick: () => zap(-1)}, "Channel −"), h("button", {onclick: () => zap(1)}, "Channel +"), liveB, volPart(vol), h("span.gap"),
      airB = h("span.airslot"), recB, setB, picB("full", "Full screen", () => full()))));
  const big = h("button.big", {onclick: () => { if (me.sid) { setMini(false); wake(); } else start(); }});
  box.replaceChildren(v, ui, note, big); box.hidden = false; localStorage.lastChannel = ch.id;
  const me = P = {v, live: true, sid: null, hls: null, gen: 0, beat: 0, hide: 0, quality: qS.value, ch, retries: 0, since: 0, level: keep.level || null, pace: new Pace(), audio: null, sound: "", top: 0};
  setMini(!!mini); v.volume = +vol.value;
  const say = me.say = t => { note.replaceChildren(t || ""); note.hidden = !t;
    if (t && t !== "Tuning…" && ch.alt) note.append(h("br"), h("button.main.alt", {onclick: e => { e.stopPropagation(); openLive(ch.alt()); }}, "Try another channel")); };      // 0.56: from Sports search
  airB.replaceWith(airB = airplayButton(v, me, () => start()));
  const title = () => { big.setAttribute("aria-label", `Make ${ch.name} bigger`); recB.hidden = !LIB.record || !ch.now; recB.disabled = !!ch.now?.rec; recB.textContent = ch.now?.rec ? "● Recording" : "Record"; name.textContent = `${ch.num}  ${ch.name}`; on.textContent = ch.now ? `${ch.now.title}  ${hm(ch.now.start)}–${hm(ch.now.stop)}` + (ch.next ? `   Next: ${ch.next.title}` : "") : ""; };
  title();
  // 0.61: a game with more channels showing it: when this one doesn't work, the next is tried without asking
  const onward = why => { if (!ch.auto || !ch.alt) return false; const n = ch.alt(); toast(`${ch.name} isn't working. Trying ${n.name}.`); openLive(n); return true; };
  async function start(old) {
    const gen = ++me.gen; if (me.hls) { me.hls.destroy(); me.hls = null; } old = old || me.sid; me.sid = null; say("Tuning…");
    let d;
    try { await stopping; d = await api(`live/${ch.id}/play`, {quality: me.level || qS.value, replaces: old || null, audio: me.audio, airplay: AIRPLAY}); }
    catch (e) { if (gen === me.gen && P === me) { if (timesUpErr(e)) return; if (e.status === 415 && onward()) return; say(e.message); wake(true); } return; }
    if (gen !== me.gen || P !== me) { fetch("/api/stop/" + d.sid, {method: "POST"}); return; }
    me.sid = d.sid; me.since = Date.now(); me.pace.began(); sounds(d);
    api(`live/${d.sid}/sound`).then(x => { if (P === me && me.sid === d.sid) sounds(x); }).catch(() => {});
    if (window.Hls && Hls.isSupported()) {
      const hl = me.hls = new Hls({liveSyncDurationCount: 2, maxBufferLength: 20, backBufferLength: 60});
      hl.on(Hls.Events.ERROR, (_, e) => { if (e.fatal && me.hls === hl && !me.airplay) again(); });
      hl.loadSource(d.url); hl.attachMedia(v); airplayFor(v, me, d.airplay);
      if (me.airplay) hl.stopLoad();
    } else v.src = d.airplay || d.url;
    v.play().catch(() => { say(""); wake(true); playPic(playB, true); });
  }
  const describe = () => { info.textContent = [v.videoHeight ? v.videoHeight + "p" + (me.level ? ", slower connection" : "") : "", me.sound].filter(Boolean).join("  ·  "); };
  function sounds(d) {
    me.sound = d.sound; audL.hidden = !d.audios.length;
    audS.replaceChildren(...d.audios.map(a => h("option", {value: a.index, selected: a.index === d.audio}, a.name))); describe();
  }
  function quality() {                  // Automatic, as for films. A channel that stutters by itself isn't the connection's fault.
    if (me.airplay || qS.value !== "auto" || !me.sid || v.paused || document.hidden) return;
    if (!me.level && v.videoHeight) me.top = v.videoHeight;
    const size = me.level ? +me.level : me.top || 1080, ups = stepsBelow(me.top || 1080), i = ups.findIndex(([a]) => a === me.level);
    const up = me.level ? ups[i - 1] || [null, sizes()[0][1]] : null, speed = (me.hls?.bandwidthEstimate || 0) / 1000;
    const c = me.pace.tick(performance.now() / 1000, v.readyState < 3, speed, up && up[1]);
    if (c === "up") me.level = up[0]; else if (c === "down" && stepsBelow(size).length && speed < 1.5 * (sizes().find(([a]) => +a <= size)?.[1] || 0)) me.level = stepsBelow(size)[0][0]; else return;
    start();
  }
  function again() {                 // the stream broke: tune in again, but give up if it keeps breaking
    if (P !== me) return;
    if (Date.now() - me.since > 60000) me.retries = 0;
    if (++me.retries > 3) { if (onward()) return; say("This channel keeps dropping out. Try another one."); wake(true); if (me.sid) fetch("/api/stop/" + me.sid, {method: "POST"}); me.sid = null; return; }
    start();
  }
  const end = () => me.hls ? me.hls.liveSyncPosition : v.seekable.length ? v.seekable.end(v.seekable.length - 1) - 4 : null;
  function edge() { if (!me.sid) return start(); const e = end(); if (e != null) v.currentTime = e; v.play().catch(() => {}); wake(); }
  function toggle() { if (!me.sid) start(); else if (v.paused) v.play().catch(() => {}); else v.pause(); wake(); }
  let zapT, to = null;
  function zap(d) {
    const l = liveShown(), i = l.findIndex(c => c.id === (to || ch).id); if (!l.length) return;
    to = l[(i + d + l.length) % l.length]; name.textContent = `${to.num}  ${to.name}`; on.textContent = to.now?.title || ""; wake();
    clearTimeout(zapT); zapT = setTimeout(() => { if (P === me && to.id !== ch.id) openLive(to); else to = null; }, 700);      // hop past several without opening each one
  }
  function full() { if (document.fullscreenElement) document.exitFullscreen(); else if (box.requestFullscreen) box.requestFullscreen().catch(() => {}); else if (v.webkitEnterFullscreen) v.webkitEnterFullscreen(); }
  function wake(stay) { stay = stay || !!lists?.open(); ui.classList.remove("off"); clearTimeout(me.hide); if (!stay) me.hide = setTimeout(() => { if (!v.paused) ui.classList.add("off"); }, 3500); }
  function leave() {                    // back to the guide, still playing in the corner
    if (!onLive() || !me.sid) { closePlayer(); if (onLive()) gridPage(); return; }
    clearTimeout(zapT); to = null; title(); setMini(true); if (v.paused) v.play().catch(() => {}); gridPage();
  }
  Object.assign(me, {leave, wake, toggle, full, zap, jump: () => {}, shut: lists.shut});
  qS.onchange = () => { me.quality = qS.value; me.level = null; me.pace = new Pace(); start(); }; audS.onchange = () => { me.audio = +audS.value; start(); };
  vol.oninput = () => { v.volume = +vol.value; localStorage.vol = vol.value; };
  let pausedT;
  v.onplaying = () => { clearTimeout(pausedT); say(""); playPic(playB, false); describe(); wake(); };
  v.onwaiting = () => { if (me.sid) say("Loading…"); };
  v.onpause = () => { playPic(playB, true); wake(true); clearTimeout(pausedT);       // only about 5 minutes are kept: then give the stream back
    pausedT = setTimeout(() => { if (P !== me || !me.sid) return; fetch("/api/stop/" + me.sid, {method: "POST"}); me.sid = null; me.gen++; if (me.hls) { me.hls.destroy(); me.hls = null; } say("Paused for 4 minutes, so the stream was released. Press Play to return to live."); }, 240000); };
  v.onended = () => { if (!me.airplay) again(); };
  v.addEventListener("error", () => { if (!me.hls && me.sid && !me.airplay) again(); });
  v.onclick = () => { if (ui.classList.contains("off") || lists.shut()) wake(); else toggle(); };
  box.onmousemove = () => wake();
  ui.onclick = e => { if (e.target === ui && lists.shut()) wake(); };       // the see-through layer over the picture
  if (mini) gridPage(true);
  me.watch = setInterval(() => { if (nap.due()) { nap.off(); closePlayer(); location.hash = "#/"; toast("Sleep timer: stopped."); return; } quality(); }, 500);
  me.beat = setInterval(async () => {
    if (me.sid) api("beat/" + me.sid, {}).catch(() => {});
    if (ch.now && Date.now() / 1000 > ch.now.stop) { try { await liveLoad(live.at); } catch { return; } ch = me.ch = live.list.find(c => c.id === ch.id) || ch; if (to == null) title(); }
  }, 10000);
  wake(); start(keep.sid);
}

// ---------- TV guide: the same grid as Tunerkit ----------
const sportOnly = () => localStorage.liveSport === "1" && live.list.some(c => c.sport);        // 0.61: Live TV without everything that isn't sport
const tvg = {start: 0, run: 0, all: false, d: null, timer: 0, scroll: 0, at: null};        // at: the section it was last opened on
async function gridPage(quiet) {
  clearInterval(tvg.timer); const run = ++tvg.run;
  const here = () => onLive() && (!P || P.mini) && LIB && run === tvg.run;
  try { const [, d] = await Promise.all([liveLoad(country()), api("live/guide?start=" + tvg.start + (country() ? "&list=" + country() : ""))]); tvg.d = d; } catch (e) { if (here() && !quiet) return show(h("p.empty", {}, e.message)); }
  if (!here() || !tvg.d) return;
  const d = tvg.d, now = Date.now() / 1000, span = d.stop - d.start, pc = t => 100 * (t - d.start) / span, put = (e, left, width) => { e.style.left = left + "%"; if (width != null) e.style.width = width + "%"; return e; };
  const go = t => { tvg.start = t; gridPage(); }, at = (days, hour) => { const x = new Date(); x.setDate(x.getDate() + days); if (hour != null) x.setHours(hour, 0, 0, 0); return Math.floor(x / 1000); };
  const listed = c => c.now || c.next || d.rows[c.id], groups = [...new Set(live.list.map(c => c.group))];
  if (live.group && live.group !== "*" && !groups.includes(live.group)) live.group = "";
  // 0.64: DAZN, PPV: a section of its own. All its channels show. 0.75.7: in number order, and it opens at the first event that's on or coming
  const sections = [...new Set(live.list.filter(c => c.slot != null).map(c => c.group))], section = sections.includes(live.group);
  const only = sportOnly(), inGroup = live.list.filter(c => !only || c.sport).filter(c => !live.group || (live.group === "*" ? c.fav : c.group === live.group)), normal = section ? inGroup : inGroup.filter(c => tvg.all || listed(c)), off = section ? 0 : inGroup.filter(c => !listed(c)).length;
  const pick = (g, name) => h("button.pill", {"aria-pressed": String(live.group === g), onclick: () => { live.q = ""; live.group = localStorage.liveGroup = g; if (sections.includes(g)) localStorage.liveSport = ""; tvg.scroll = 0; tvg.at = null; gridPage(); }}, name);
  const press = (c, p) => { const t = Date.now() / 1000; if (p.start <= t && t < p.stop) { openLive(c); return; } showDialog(c, p); };
  const showDialog = (c, p) => {
    const over = p.stop <= Date.now() / 1000, book = async series => { box.close(); try { await api("recordings", {channel: c.id, start: p.start, series}); toast(series ? `Every new ${p.title} on ${c.name} will be recorded.` : `${p.title} will be recorded.`); } catch (e) { toast(e.message); } gridPage(); };
    const box = h("dialog.ask", {"aria-label": p.title}, h("h2", {}, p.title), p.sub ? h("div.sub", {}, p.sub) : null, h("div.sub", {}, `${c.name}, ${day(p.start)} ${hm(p.start)}–${hm(p.stop)}`), p.descr ? h("p", {}, p.descr) : null,
      h("div.acts", {}, LIB.record && !over ? [p.rec ? h("span.rec", {}, "● Booked") : h("button.main", {onclick: () => book(false)}, "Record"), h("button", {onclick: () => book(true)}, "Record series")] : null, h("button.quiet", {onclick: () => box.close()}, "Close")));
    box.addEventListener("close", () => box.remove()); box.addEventListener("click", e => { if (e.target === box) box.close(); });
    document.body.append(box); box.showModal();
  };
  const line = c => {
    const star = h("button.quiet.star", {"aria-label": "Favourite " + c.name, "aria-pressed": String(c.fav), onclick: async () => {
      try { await api(`live/${c.id}/fav`, {on: !c.fav}); c.fav = !c.fav; star.setAttribute("aria-pressed", String(c.fav)); star.textContent = c.fav ? "★" : "☆"; } catch (e) { toast(e.message); } }}, c.fav ? "★" : "☆");
    const logo = c.logo ? h("img", {src: c.logo, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}) : null; logo?.addEventListener("error", () => logo.remove());
    const cells = (d.rows[c.id] || []).map(p => { const a = Math.max(p.start, d.start), b = Math.min(p.stop, d.stop), on = p.start <= now && now < p.stop;
      return put(h("button.cell" + (on ? ".on" : p.stop <= now ? ".past" : "") + (p.rec ? ".booked" : ""), {title: `${p.title}${p.sub ? " – " + p.sub : ""} (${hm(p.start)}–${hm(p.stop)})${p.descr ? "\n" + p.descr : ""}`, onclick: () => press(c, p)}, h("b", {}, (p.rec ? "● " : "") + p.title), h("small", {}, hm(p.start))), pc(a), 100 * (b - a) / span); });
    return h("div.gridrow", {}, h("div.gridch", {}, star, h("button.gridname", {title: "Watch " + c.name, onclick: () => openLive(c)}, h("span.num", {}, c.num), h("span.logo", {}, logo), h("span.nm", {}, c.name))),
      h("div.gridline", {}, now >= d.start && now < d.stop ? put(h("i.nowline"), pc(now)) : null, cells.length ? cells : h("button.none", {onclick: () => openLive(c)}, c.coming ? `${c.coming.title} · ${day(c.coming.start)} ${hm(c.coming.start)}` : c.slot === 4 ? "No event · watch" : "No listings · watch")));
  };
  const marks = []; for (let t = d.start; t < d.stop; t += 1800) marks.push(put(h("span", {}, hm(t)), pc(t)));
  const head = h("div.gridrow.gridhead", {}, h("div.gridch"), h("div.gridline", {}, marks)), grid = h("div.tvg", {tabindex: "-1"}), none = h("p.empty");
  const fill = () => { const rows = live.q ? liveShown() : normal; grid.replaceChildren(head, ...rows.map(line)); grid.hidden = !rows.length; none.hidden = !!rows.length;
    none.textContent = live.q ? "No channel or programme matches." : live.group === "*" ? "No favourites yet. Press ☆ next to a channel to add it." : only ? "No sports channels in this group." : "None of these channels has a guide."; };
  fill(); grid.onscroll = () => { grid.classList.toggle("scrolled", grid.scrollTop > 0); if (!live.q) tvg.scroll = grid.scrollTop; };
  const find = h("input", {type: "search", placeholder: "Channel or programme", "aria-label": "Find a channel or programme", value: live.q, oninput: () => { live.q = find.value.trim(); fill(); }});
  // the corner: what's playing, else the last channel watched
  const last = P ? P.ch : live.list.find(c => c.id === +localStorage.lastChannel), cur = last && (live.list.find(c => c.id === last.id) || last);
  const corner = cur ? h("div.cornerbox", {}, h("div", {id: "corner"}, P ? null : h("button.again", {onclick: () => openLive(cur, true)}, cur.logo ? h("img", {src: cur.logo, alt: "", referrerpolicy: "no-referrer"}) : null, h("span", {}, "▶ Carry on watching " + cur.name)))) : null;
  const pn = cur && ((d.rows[cur.id] || []).find(p => p.start <= now && now < p.stop) || cur.now);
  const playing = cur && P ? h("div.cornerline", {}, h("h2", {}, pn ? pn.title : cur.name), pn?.sub ? h("div.psub", {}, pn.sub) : null,
    h("div.sub", {}, cur.name + (pn ? `  ·  ${hm(pn.start)}–${hm(pn.stop)}  ·  ${Math.max(1, Math.round((pn.stop - now) / 60))} min left` : "")), pn?.descr ? h("p", {}, pn.descr) : null, h("button", {onclick: () => { closePlayer(); gridPage(); }, "aria-label": "Stop " + cur.name}, "Stop")) : null;
  const ago = Math.floor(now / 1800) * 1800;
  show(h("div.livetop" + (P ? ".playing" : ""), {}, h("div.livebits", {}, h("div.bar", {}, h("h1", {}, "Live TV"), find),
    playing, live.lists.length > 1 ? h("div.pills.countries", {role: "group", "aria-label": "Channel list"}, live.lists.map(l => h("button.pill", {"aria-pressed": String(live.at ? l.id === live.at : l.main), onclick: () => {
      localStorage.liveList = l.main ? "" : l.id; live.q = ""; live.group = localStorage.liveGroup = ""; localStorage.liveSport = ""; tvg.scroll = 0; gridPage(); }}, l.name))) : null, h("div.pills", {role: "group", "aria-label": "Channel group"}, pick("", "All channels"), live.list.some(c => c.sport) ? h("button.pill.sportonly", {"aria-pressed": String(only), onclick: () => { live.q = ""; localStorage.liveSport = only ? "" : "1"; if (!only) live.group = localStorage.liveGroup = ""; tvg.scroll = 0; gridPage(); }}, "Sports only") : null, [...sections, ...groups.filter(g => !sections.includes(g))].map(g => pick(g, g)), pick("*", "★ Favourites"), off ? h("button.pill", {onclick: () => { tvg.all = !tvg.all; gridPage(); }}, tvg.all ? "Hide channels without a guide" : `Show ${off} without a guide`) : null),
    h("div.when", {}, h("button", {disabled: d.start <= ago - 7200, onclick: () => go(d.start - 7200)}, "◀ Earlier"), h("button", {onclick: () => { tvg.scroll = 0; tvg.at = null; go(0); }}, "Now"), h("button", {onclick: () => go(Math.max(at(0, 19), Math.floor(now)))}, "Tonight"), h("button", {onclick: () => go(at(1))}, "Tomorrow"), h("button", {onclick: () => go(d.start + 7200)}, "Later ▶"), h("b", {}, `${day(d.start)} ${hm(d.start)}`))), corner),
    live.error ? h("p.mut", {}, live.error) : null,
    grid, none,
    h("p.sub", {}, "Press a programme that's on now to watch it, or a later one to see more and record it. Go back and your channel carries on in the corner."));
  fitGuide(); const place = country() + "|" + live.group, first = section && !live.q && tvg.at !== place ? normal.findIndex(c => c.slot < 2) : -1; tvg.at = place;
  if (first > 0) tvg.scroll = grid.children[first + 1].offsetTop - grid.children[1].offsetTop;
  grid.scrollTop = tvg.scroll; placeMini();
  tvg.timer = setInterval(() => { if (!onLive() || !LIB) return clearInterval(tvg.timer); if ((!P || P.mini) && !document.hidden && !document.querySelector("dialog") && !grid.contains(document.activeElement) && document.activeElement !== find && !live.q) gridPage(true); }, 60000);
}

// ---------- guide and recordings ----------
const day = t => { const d = new Date(t * 1000), n = new Date(), k = Math.round((new Date(d).setHours(0, 0, 0, 0) - n.setHours(0, 0, 0, 0)) / 864e5); return k === 0 ? "Today" : k === 1 ? "Tomorrow" : k === -1 ? "Yesterday" : d.toLocaleDateString([], {weekday: "long", day: "numeric", month: "long"}); };
async function guidePage(id) {
  let d;
  try { d = await api(`live/${id}/guide`); } catch (e) { if (LIB) show(h("p.empty", {}, e.message)); return; }
  if (location.hash !== "#/guide/" + id) return;
  const out = []; let last;
  const book = async (p, series) => { try { const r = await api("recordings", {channel: +id, start: p.start, series}); bookedToast(r, series ? `Every new ${p.title} on ${d.channel.name} will be recorded.` : `${p.title} will be recorded.`); guidePage(id); } catch (e) { toast(e.message); } };
  for (const p of d.programmes) {
    if (day(p.start) !== last) { last = day(p.start); out.push(h("h2", {}, last)); }
    out.push(h("div.slot", {}, h("span.num", {}, hm(p.start)), h("div", {}, h("b", {}, p.title), p.sub ? h("span.sub", {}, "  " + p.sub) : null, p.descr ? h("p", {}, p.descr) : null),
      LIB.record ? h("div.acts", {}, p.rec ? h("span.rec", {}, "● Booked") : h("button", {onclick: () => book(p, false)}, "Record"), h("button.quiet", {onclick: () => book(p, true)}, "Record series")) : null));
  }
  show(h("div.bar", {}, h("h1", {}, `${d.channel.num}  ${d.channel.name}`), h("button.main", {onclick: async () => { await liveLoad(country()).catch(() => {}); const c = live.list.find(x => x.id === +id); if (c) openLive(c); }}, "Watch live")), out.length ? out : h("p.empty", {}, "There's no guide for this channel."));
}
const gb = n => n >= 1e12 ? (n / 1e12).toFixed(1) + " TB" : n >= 1e9 ? (n / 1e9).toFixed(1) + " GB" : Math.round(n / 1e6) + " MB";
let recTimer;
// 0.55: sport recordings go after a while: a badge once a week is left, and Keep to hold on to one
const goesIn = at => { if (!at) return null; const d = Math.ceil((at - Date.now() / 1000) / 86400); return d > 7 ? null : d <= 0 ? "Deletes today" : d === 1 ? "Deletes tomorrow" : `Deletes in ${d} days`; };
// 0.59: two people recording the same programme share one recording
const names = l => l.length > 1 ? l.slice(0, -1).join(", ") + " and " + l.at(-1) : l[0] || "", sharedWith = r => r.mine && r.with?.length ? "shared with " + names(r.with) : "";
const bookedToast = (r, msg) => toast(r?.shared ? `${r.shared} is recording this too, so you'll share it.` : msg), goneToast = (r, msg) => toast(r?.still?.length ? `Taken off your list. ${names(r.still)} still ${r.still.length > 1 ? "have" : "has"} it.` : msg);
const goesTag = r => { const t = goesIn(r.deletes); return t ? h("span.tag.goes", {}, t) : r.kept ? h("span.tag.kept", {}, "Kept") : r.held ? h("span.tag.kept", {}, "Kept by " + (r.with?.length === 1 ? r.with[0] : "someone else")) : null; };
function keepBtn(r, after) {
  if (!r.sport) return null;
  return h("button" + (r.kept ? ".on" : ""), {"aria-pressed": String(!!r.kept), onclick: async () => { try { await api(`recordings/${r.id}/keep`, {keep: !r.kept}); toast(r.kept ? "It'll be deleted with the other sport recordings." : r.status === "scheduled" || r.status === "recording" ? "It'll be kept once it's recorded." : "Kept. It won't be deleted."); } catch (e) { toast(e.message); } after(); }}, r.kept ? "✓ Kept" : "Keep");
}
async function recordingsPage() {
  clearTimeout(recTimer);
  let d;
  try { d = await api("recordings"); } catch (e) { if (LIB) show(h("p.empty", {}, e.message)); return; }
  if (location.hash !== "#/recordings" || P) return;
  const act = async (path, msg) => { try { goneToast(await api(path, {}), msg); setTimeout(recordingsPage, 400); } catch (e) { toast(e.message); } };
  const by = s => d.items.filter(i => i.status === s), line = (r, ...right) => h("li", {}, h("div", {}, h("b", {}, r.title), goesTag(r), r.sub ? h("span.sub", {}, "  " + r.sub) : null,
    h("div.sub", {}, `${r.chname}, ${day(r.start)} ${hm(r.start)}–${hm(r.stop)}` + (r.dur ? `, ${Math.round(r.dur / 60)} min, ${gb(r.size)}` : "") + (r.seen ? ", watched" : "") + (sharedWith(r) ? ", " + sharedWith(r) : LIB.role === "admin" && !r.mine ? `, by ${names([r.username, ...(r.with || [])])}` : "")),
    r.error ? h("div.sub.warn", {}, r.error) : null), h("div.acts", {}, right));
  const part = (name, rows) => rows.length ? [h("h2", {}, name), h("ul.lines", {}, rows)] : [];
  const play = (r, pos) => { const f = {id: -r.id}, it = {season: 0, ep: 0, files: [f]}; openPlayer({title: r.title, year: r.chname, kind: "film", items: [it]}, it, f, pos); };
  const secs = [part("Recording now", by("recording").map(r => line(r, keepBtn(r, recordingsPage), sure(sharedWith(r) ? "Leave" : "Stop", sharedWith(r) ? "Press again to leave it" : "Press again to stop", () => act(`recordings/${r.id}/remove`, "Stopped. What was recorded is being saved."))))),
    part("Recorded", by("done").reverse().map(r => line(r, h("button.main", {onclick: () => play(r, r.pos)}, r.pos ? "Resume " + clock(r.pos) : "Play"), r.pos ? h("button", {onclick: () => play(r, 0)}, "Start again") : null, keepBtn(r, recordingsPage), sure("Delete", "Press again to delete", () => act(`recordings/${r.id}/remove`, "Deleted."))))),
    part("Coming up", by("scheduled").map(r => line(r, keepBtn(r, recordingsPage), h("button.quiet", {onclick: () => act(`recordings/${r.id}/remove`, "Cancelled.")}, "Cancel")))),
    part("Series", d.rules.map(r => h("li", {}, h("div", {}, h("b", {}, r.title), h("div.sub", {}, r.chname)), sure("Stop recording series", "Press again to stop it", () => act(`rules/${r.id}/remove`, "That series won't be recorded any more."))))),
    part("Didn't work", by("failed").reverse().map(r => line(r, h("button.quiet", {onclick: () => act(`recordings/${r.id}/remove`, "Removed.")}, "Remove"))))].flat();
  show(h("div.bar.recbar", {}, h("h1", {}, "Recordings"), LIB.record ? h("span.mut", {}, gb(d.free) + " free") : null), secs.length ? secs : h("p.empty", {}, "Nothing recorded yet. Press Record while watching a channel, or pick a later programme in Live TV."));
  recTimer = setTimeout(() => { if (location.hash === "#/recordings" && !P && LIB && !document.hidden && !document.querySelector("[data-sure]")) recordingsPage(); }, by("recording").length ? 10000 : 60000);
}

// ---------- accounts ----------
// two presses to do something that can't be undone
const sure = (label, again, go) => { const b = h("button.quiet", {type: "button", onclick: () => { if (b.dataset.sure) return go(); b.dataset.sure = 1; b.textContent = again; b.classList.add("warn"); setTimeout(() => { delete b.dataset.sure; b.textContent = label; b.classList.remove("warn"); }, 4000); }}, label); return b; };
let installer = null;
addEventListener("beforeinstallprompt", e => { e.preventDefault(); installer = e; });
if (isSecureContext && navigator.serviceWorker) navigator.serviceWorker.register("/sw.js").catch(() => {});
function phoneHelp() {
  if (matchMedia("(display-mode: standalone)").matches || navigator.standalone) return [];
  const ios = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1), android = /Android/.test(navigator.userAgent);
  if (!isSecureContext && LIB.url) return [h("h2", {}, "Put it on your home screen"), h("p.mut", {}, "Open the player at ", h("a.link", {href: LIB.url}, LIB.url.replace("https://", "")), " on your phone or tablet first, then come back to Account there.")];
  return [h("h2", {}, "Put it on your home screen"), installer ? h("button", {onclick: async () => { const i = installer; installer = null; await i.prompt(); accountPage("devices"); }}, "Install the app") :
    h("p.mut", {}, ios ? "In Safari, press the Share button, then Add to Home Screen. You'll sign in once more inside the app." : android ? "In Chrome, open the ⋮ menu, then Add to home screen." : "Open this page on your phone or tablet, then come back to Account to see the steps.")];
}
const field = (label, input) => h("label.field", {}, label, input);
// a form that shows the server's reason when something's wrong
function form(kids, button, send) {
  const err = h("p.err", {role: "alert"}), b = h("button.main", {}, button);
  return h("form.panel", {onsubmit: async e => { e.preventDefault(); err.textContent = ""; b.disabled = true; try { await send(); } catch (x) { err.textContent = x.message; } b.disabled = false; }}, kids, err, b);
}
const secret = auto => h("input", {type: "password", autocomplete: auto, required: true, minlength: auto === "new-password" ? 10 : null});
async function invitePage(token) {
  closePlayer(); $("#top").hidden = true;
  let d;
  try { d = await api("invite/check", {token}); } catch (e) { return show(h("div.login", {}, h("h1", {}, "Invite"), h("p", {}, e.message), h("a", {href: "#/"}, "Go to sign in"))); }
  const u = h("input", {autocomplete: "username", autocapitalize: "none", required: true, value: ""}), p = secret("new-password"), p2 = secret("new-password");
  const f = form([h("h1", {}, d.note ? "Welcome, " + d.note : "Welcome"), h("p.mut", {}, "Choose a username and password to finish setting up your account."), field("Username", u), field("Password (10 or more characters)", p), field("Password again", p2)], "Create account", async () => {
    if (p.value !== p2.value) throw new Error("The two passwords don't match.");
    await api("invite/accept", {token, username: u.value.trim(), password: p.value}); history.replaceState(null, "", "#/"); await load(); route();
  });
  f.className = "login"; show(f); u.focus();
}
// ---------- 0.53: first-run setup (a new install only) and Radarr/Sonarr connections ----------
const SETUP = {quick: true};           // 0.71: Quick is the account and the folders; Full also connects the apps
const steps = n => h("ol.steps", {"aria-label": "Setup steps"}, (SETUP.quick ? ["Your account", "Media folders", "Posters", "Done"] : ["Your account", "Media folders", "Posters", "Your apps", "Done"]).map((t, i) => h("li", {class: i === n ? "on" : i < n ? "done" : "", "aria-current": i === n ? "step" : null}, t)));
function setupPage() {
  closePlayer(); $("#top").hidden = true;
  const code = h("input", {autocomplete: "off", autocapitalize: "characters", spellcheck: "false", maxlength: 12, placeholder: "ABCD-EFGH", required: true});
  const u = h("input", {autocomplete: "username", autocapitalize: "none", required: true}), p = secret("new-password"), p2 = secret("new-password");
  const f = form([h("img", {src: "/static/icon.svg", width: 56, height: 56, alt: ""}), h("h1", {}, "Welcome to Tellynest"), steps(0),
    h("p.mut", {}, "First, your own account. You'll be the admin."),
    field("Setup code", code), h("p.sub", {}, "It's in the server's log, on the line that says \"setup code\". With Docker: docker logs tellynest"),
    field("Username", u), field("Password (10 or more characters)", p), field("Password again", p2)], "Next", async () => {
    if (p.value !== p2.value) throw new Error("The two passwords don't match.");
    await api("setup/admin", {code: code.value.trim(), username: u.value.trim(), password: p.value}); await load(); $("#top").hidden = true; setupKind();
  });
  f.className = "login setup"; show(f); code.focus();
}
function setupKind() {
  const pick = (quick, name, ...about) => h("button.setkind" + (quick ? ".main" : ""), {type: "button", onclick: () => { SETUP.quick = quick; setupFolders(); }}, h("b", {}, name), about.map(x => h("span", {}, x)));
  show(h("div.login.setup", {}, h("h1", {}, "How would you like to set it up?"),
    pick(true, "Quick setup", "Pick your film and TV folders, then start watching. Everything else is set up for you."),
    pick(false, "Full setup", "Also connects Radarr, Sonarr and Sportarr. Choose this if you already use them."),
    h("p.sub", {}, "Either way you can change everything later, in Settings.")));
}
async function setupFolders() {
  const d = await api("setup/folders"), sum = f => [f.films ? plural(f.films, "film") : "", f.shows ? plural(f.shows, "show") : ""].filter(Boolean).join(", ") || "nothing found";
  const libs = [["movies", "Films"], ["tv", "TV shows"], ["movie4k", "Films in 4K"], ["tv4k", "TV shows in 4K"]];
  const sel = libs.map(([k, n]) => [k, h("select", {"aria-label": n}, h("option", {value: ""}, "None"), d.found.map(f => h("option", {value: f.folder, selected: d.pick[k] === f.folder}, `${f.folder} (${sum(f)})`)))]);
  const again = h("button", {type: "button", onclick: setupFolders}, "Look again");
  const kids = [h("h1", {}, "Your films and shows"), steps(1)];
  if (!d.found.length) {
    kids.push(h("p", {}, `There's nothing in ${d.media} yet.`), h("p.mut", {}, "In compose.yaml, the line under volumes that ends in :/media:ro should point at the folder that holds your films and TV folders. Change it, run docker compose up -d again, then press Look again."), again);
    return show(h("div.login.setup", {}, kids));
  }
  kids.push(h("p.mut", {}, `In ${d.media} there ${d.found.length === 1 ? "is one folder" : `are ${d.found.length} folders`}. Pick which one holds what. Each film needs its own folder, and each show its own folder with its episodes in it, the way Radarr and Sonarr lay them out.`),
    ...sel.map(([k, s]) => field(libs.find(l => l[0] === k)[1], s)));
  if (d.loose) kids.push(h("p.warn", {}, `There ${d.loose === 1 ? "is a video" : `are ${d.loose} videos`} straight in ${d.media}. Put each film in a folder inside a Films folder, or it won't be found.`));
  const f = form(kids, "Next", async () => { await api("setup/folders", {pick: Object.fromEntries(sel.map(([k, s]) => [k, s.value]))}); setupTmdb(); });
  f.className = "login setup"; f.append(again); show(f);
}
// 0.61: Sportarr: its address and key once, then the leagues come over by themselves and its IPTV provider can be added
async function sportarrPart(after, wizard) {
  const d = await api("settings/sportarr"), head = h("h2", {}, wizard ? "Sportarr" : "Connect Sportarr");
  if (d.host) return [head, h("p.mut", {}, "This server's own jobs bring over Sportarr's leagues and teams here, so there's nothing to set.")];
  const url = h("input", {value: d.url, placeholder: "http://192.168.1.20:1867", autocomplete: "off", spellcheck: "false", "aria-label": "Sportarr address"});
  const key = h("input", {type: "password", autocomplete: "off", placeholder: d.key ? "Kept (leave empty to keep it)" : "API key", "aria-label": "Sportarr API key"}), said = h("span.sub", {"aria-live": "polite"});
  const test = h("button", {type: "button", onclick: async () => { said.textContent = "Trying…"; test.disabled = true;
    try { const r = await api("settings/sportarr/test", {url: url.value.trim(), key: key.value.trim()}); said.textContent = (r.ok ? "✓ " : "✗ ") + r.said; } catch (e) { said.textContent = "✗ " + e.message; } test.disabled = false; }}, "Test");
  const f = form([field("Address", url), field("API key", key), h("div.acts", {}, test, said)], d.key ? "Save" : "Connect", async () => {
    const r = await api("settings/sportarr", {url: url.value.trim(), key: key.value.trim()}); await load(); if (wizard) $("#top").hidden = true; toast(r.error || (r.key ? `Connected. ${r.leagues.toLocaleString()} leagues brought over.` : "Disconnected.")); after(); });
  const out = [head, h("p.mut", {}, "Optional. Type its address and API key once (in Sportarr: Settings > General). Tellynest then uses its leagues, teams and badges, and the games it knows are coming. It only looks: nothing is added or downloaded in Sportarr. Without it, the popular leagues are built in."), f];
  if (d.key) {
    out.push(h("p.sub", {}, `${d.leagues.toLocaleString()} leagues` + (d.at ? `, updated ${ago(d.at)}` : "") + "."), ...(d.error ? [h("p.warn", {}, d.error)] : []));
    const tv = h("div", {"aria-live": "polite"}, h("p.mut", {}, "Looking…"));
    out.push(h("h2", {}, "Its IPTV"), h("p.mut", {}, "Bring over the IPTV provider that's set up in Sportarr, login included, so you don't type it again."), tv);
    if (!wizard) out.push(sure("Disconnect Sportarr", "Press again to disconnect", async () => { try { await api("settings/sportarr", {url: "", key: ""}); toast("Disconnected."); } catch (e) { toast(e.message); } after(); }));
    api("settings/sportarr/iptv").then(l => tv.replaceChildren(l.length ? h("ul.lines", {}, l.map(s => h("li", {}, h("div", {}, h("b", {}, s.name), h("div.sub", {}, [s.kind === "xtream" ? "Xtream" : "M3U", s.server, s.max ? plural(s.max, "connection") : null].filter(Boolean).join("  ·  "))),
      h("div.acts", {}, s.have ? h("span.sub", {}, "✓ Already in Tellynest") : h("button.main", {onclick: async e => { const b = e.target; b.disabled = true; b.textContent = "Checking the login…";
        try { const r = await api("settings/sportarr/iptv", {id: s.id}); if (r.on) { await load(); if (wizard) $("#top").hidden = true; } toast(`${r.name} added${r.guides ? ", with its TV guide" : ""}. In a minute or two its channels are in Settings > Live TV & DVR, switched off: turn on the ones you want.`); after(); } catch (x) { toast(x.message); b.disabled = false; b.textContent = "Bring it over"; } }}, "Bring it over")))))
      : h("p.mut", {}, "Sportarr has no IPTV provider set up."))).catch(e => tv.replaceChildren(h("p.mut", {}, e.message)));
    if (wizard) out.push(h("div.acts", {}, h("button.main", {type: "button", onclick: setupDone}, "Next")));
  }
  return out;
}
// 0.61.3: TheSportsDB, with the owner's own key
async function sportsdbPart(after) {
  const d = await api("settings/sportsdb"), key = h("input", {type: "password", autocomplete: "off", placeholder: d.key ? "Kept (leave empty to keep it)" : "Your key", "aria-label": "TheSportsDB key"}), photos = h("input", {type: "checkbox", checked: d.photos});
  const site = h("a", {href: "https://www.thesportsdb.com/pricing", target: "_blank", rel: "noopener noreferrer"}, "thesportsdb.com");
  return [h("h2", {}, "Coming games (TheSportsDB)"), h("p.mut", {}, "Optional. With your own key, the sports calendar shows the games that are coming for the leagues and teams people follow. Without one, live sport still comes from your TV guide. Get a key at ", site, "."),
    form([field("Key", key), h("label.tick", {}, photos, "Show its photos and logos on the My Sports page"), h("p.sub", {}, "TheSportsDB doesn't say what licence its photos and its league and team logos have. Leave this off if anyone outside your home can see your server.")], "Save",
      async () => { await api("settings/sportsdb", {key: key.value.trim(), photos: photos.checked}); toast("Saved."); after(); }),
    d.key ? sure("Forget the key", "Press again to forget it", async () => { try { await api("settings/sportsdb", {forget: true}); toast("Forgotten."); } catch (e) { toast(e.message); } after(); }) : null].filter(Boolean);
}
async function setupSportarr() {
  show(h("div.login.setup", {}, h("h1", {}, "Sportarr"), steps(3), await sportarrPart(setupSportarr, true), h("button", {onclick: setupDone}, "Skip this")));
}
async function setupArrs() {
  const done = () => setupSportarr();
  const part = await arrsPart(done, true);
  show(h("div.login.setup", {}, h("h1", {}, "Radarr and Sonarr"), steps(3), part, h("button", {onclick: done}, "Skip this")));
}
function setupDone() {
  show(h("div.login.setup", {}, h("h1", {}, "All set"), steps(SETUP.quick ? 3 : 4), h("p", {}, "Tellynest is looking through your folders now. Films and shows appear as it finds them."),
    h("details.person", {}, h("summary", {}, h("b", {}, "Coming from Tunerkit?")), importPart(() => setupDone())),
    h("p.mut", {}, "Live TV, inviting the family and watching away from home can wait. They're on a short list in Settings > Dashboard."),
    h("button.main", {onclick: async () => { history.replaceState(null, "", "#/"); await load(); route(); }}, "Start watching")));
}
// 0.72: the free TMDB key: descriptions, posters and people pages, without Radarr or Sonarr
async function tmdbPart(after, wizard) {
  const d = await api("settings/tmdb"), key = h("input", {type: "password", autocomplete: "off", placeholder: d.key ? "Kept (type a new one to change it)" : "API key", "aria-label": "TMDB API key"});
  const site = h("a", {href: "https://www.themoviedb.org/settings/api", target: "_blank", rel: "noopener noreferrer"}, "themoviedb.org");
  const credit = h("p.sub", {}, "This product uses the TMDB API but is not endorsed or certified by TMDB."), n = x => x.toLocaleString(), lost = d.info.lost;
  const far = !d.on ? d.host ? "This server's own job for it isn't running at the moment." : "" : d.done < d.titles ? `${n(d.done)} of ${n(d.titles)} titles looked up so far.` : `All ${n(d.titles)} titles are looked up.`;
  const about = d.host ? "Press an actor, director or writer to see everything they've made, with what's in your library first."
    : "Posters, descriptions, episode names and who's in it, for everything in your folders. It also lets you press an actor to see what else they've made.";
  return [wizard ? null : h("h2", {}, d.host ? "People pages" : "Posters and descriptions"), h("p.mut", {}, about), far && !wizard ? h("p.mut", {}, far) : null,
    ...[...new Set([d.note, d.info.note])].filter(Boolean).map(x => h("p.warn", {}, x)),
    lost.length ? h("details.person", {}, h("summary", {}, h("b", {}, `${plural(lost.length, "title")} not found`)), h("p", {}, lost.join(", ")), h("p.sub", {}, "Name the folder like \"Sintel (2010)\". If it's still not found, or it's the wrong one, put TMDB's number at the end: \"Sintel (2010) {tmdb-45745}\".")) : null,
    d.host ? null : h("p.mut", {}, "It needs a free key. Make an account at ", site, ", go to Settings > API, and copy the API key here."),
    d.host ? null : form([field("TMDB key", key)], "Save", async () => { if (!key.value.trim()) throw new Error(wizard ? "Paste the key first, or press Skip this." : "Paste the key first."); const x = await api("settings/tmdb", {key: key.value.trim()}); toast(x.said); after(); }),
    d.key && !wizard ? sure("Take the key away", "Press again to take it away", async () => { await api("settings/tmdb", {key: ""}); toast("Taken away."); after(); }) : null, credit].filter(Boolean);
}
async function setupTmdb() {
  const next = () => SETUP.quick ? setupDone() : setupArrs();
  show(h("div.login.setup", {}, h("h1", {}, "Posters and descriptions"), steps(2), await tmdbPart(next, true), h("button", {type: "button", onclick: next}, "Skip this"), h("p.sub", {}, "You can add it later in Settings > Connections. Pictures called poster.jpg in a film's own folder are used without a key.")));
}
// Radarr/Sonarr: the address and key of each, kept on the server; the key is never shown again
async function arrsPart(after, wizard) {
  const d = await api("settings/arrs");
  if (d.host) return [h("h2", {}, "Radarr & Sonarr"), h("p.mut", {}, "This server's own jobs look after Radarr and Sonarr here, so there's nothing to set.")];
  const rows = Object.entries(d.arrs).map(([k, a]) => {
    const url = h("input", {value: a.url, placeholder: a.app === "radarr" ? "http://192.168.1.20:7878" : "http://192.168.1.20:8989", autocomplete: "off", spellcheck: "false", "aria-label": a.name + " address"});
    const key = h("input", {type: "password", autocomplete: "off", placeholder: a.key ? "Kept (leave empty to keep it)" : "API key", "aria-label": a.name + " API key"});
    const said = h("span.sub", {"aria-live": "polite"});
    const test = h("button", {type: "button", onclick: async () => { said.textContent = "Trying…"; test.disabled = true;
      try { const r = await api("settings/arrs/test", {kind: k, url: url.value.trim(), key: key.value.trim()}); said.textContent = (r.ok ? "✓ " : "✗ ") + r.said; } catch (e) { said.textContent = "✗ " + e.message; }
      test.disabled = false; }}, "Test");
    return {k, url, key, box: h("div.arrrow", {}, h("b", {}, a.name), field("Address", url), field("API key", key), h("div.acts", {}, test, said))};
  });
  const f = form(rows.map(r => r.box), wizard ? "Save and finish" : "Save", async () => {
    await api("settings/arrs", {change: Object.fromEntries(rows.map(r => [r.k, {url: r.url.value.trim(), key: r.key.value.trim()}]))}); toast("Saved."); after();
  });
  return [h("h2", {}, "Radarr & Sonarr"), h("p.mut", {}, "Optional. With these, you can request films and series in Discover, posters show what's downloading, \"Report an issue\" can fetch a new copy, and films and shows get their descriptions and posters from them. The API key is in each one under Settings > General. Leave the 4K ones empty if you don't have them."), f];
}
// sign a TV in with the code it shows
function tvPart(code) {
  const list = h("div"), ask = h("div", {"aria-live": "polite"}), i = h("input", {value: code || "", autocomplete: "off", autocapitalize: "characters", spellcheck: "false", maxlength: 12, placeholder: "ABC-DEF", required: true});
  const day = t => new Date(t * 1000).toLocaleDateString([], {day: "numeric", month: "long"});
  const fill = async () => { const l = await api("tvs").catch(() => []); list.replaceChildren(...(l.length ? [h("ul.libcards", {}, l.map(t => h("li.libcard", {}, tintIcon("devices", "#6cb4ff"), h("div.lwhat", {}, h("b", {}, t.name), h("div.sub", {}, `Added ${day(t.created)}, last used ${day(t.used)}`)),
    h("div.acts", {}, sure("Remove", "Press again to sign it out", async () => { try { await api(`tvs/${t.id}/remove`, {}); toast(t.name + " was signed out."); } catch (e) { toast(e.message); } fill(); })))))] : [])); };
  const f = form([field("Code on the TV", i)], "Continue", async () => {
    const c = i.value, d = await api("tv/find", {code: c}), err = h("p.err", {role: "alert"}), back = () => { ask.replaceChildren(); f.hidden = false; i.value = ""; };
    f.hidden = true;
    ask.replaceChildren(h("div.panel", {}, h("p", {}, "Sign in ", h("b", {}, d.name), ` as ${LIB.user}?`), h("p.mut", {}, "Only say yes if this code is on your own TV right now. It will be able to watch everything your account can."), err,
      h("div.btns", {}, h("button.main", {type: "button", onclick: async e => { e.target.disabled = true; try { await api("tv/approve", {code: c}); toast(d.name + " is signed in."); back(); setTimeout(fill, 4000); } catch (x) { err.textContent = x.message; e.target.disabled = false; } }}, "Yes, sign it in"),
        h("button", {type: "button", onclick: back}, "No"))));
  });
  fill();
  return [h("h2", {}, "Sign in a TV"), h("p.mut", {}, "Open Tellynest on the TV, then type the code it shows."), f, ask, list];
}
function languagesPart() {
  let l = {...LIB.languages}, going = Promise.resolve(); const pick = (list, v) => h("select", {}, list.map(([k, n]) => h("option", {value: k, selected: k === v}, n)));
  const audio = pick([...LIB.language_choices, ["file", "Whatever the film starts with"]], l.audio), subs = pick([["off", "Off"], ["foreign", "Only when it's in another language"], ["always", "Always on"]], l.subs), lang = pick(LIB.language_choices, l.sublang), langF = pickLine("sort", "#a594ff", "Subtitle language", "The one to look for first", lang);
  const show = () => { audio.value = l.audio; subs.value = l.subs; lang.value = l.sublang; langF.hidden = l.subs === "off"; }; show();
  // saved as it's picked, one at a time; what's shown goes back if it wasn't saved
  const put = change => going = going.then(async () => { try { const x = {...l, ...change}; await api("languages", x); l = x; if (LIB) LIB.languages = {...x}; toast("Saved."); } catch (e) { toast(e.message); } show(); });
  audio.onchange = () => put({audio: audio.value}); subs.onchange = () => put({subs: subs.value}); lang.onchange = () => put({sublang: lang.value});
  return [h("h2", {}, "Languages"), h("p.mut", {}, "What films and shows start with, for you, on all your devices. You can still change it while you watch."),
    h("div.vrows", {}, pickLine("audio", "#3fd0b6", "Sound", "If a film doesn't have it, you get the sound it comes with", audio), pickLine("cc", "#6cb4ff", "Subtitles", "Picture subtitles, as on some discs, can't be shown", subs), langF)];
}
// ---------- profiles: "Who's watching?", and managing them from the account's own profile ----------
const AGE = {0: "U", 8: "PG", 12: "12", 15: "15", 18: "18"};
async function whoPage() {
  closePlayer(); meMenu(false);
  let d; try { d = await api("profiles"); } catch (e) { return toast(e.message); }
  $("#top").hidden = true;
  const err = h("p.err", {role: "alert"}), pinBox = h("div.pinbox", {hidden: true});
  const go = async (p, pin) => {
    err.textContent = "";
    try { await api("profiles/switch", {name: p.name, pin: pin || ""}); } catch (e) { err.textContent = e.message; return; }
    await load(); history.replaceState(null, "", "#/"); route(); toast(`Watching as ${p.display}.`);
  };
  const ask = p => {
    const i = h("input.pin", {type: "password", inputmode: "numeric", pattern: "[0-9]*", maxlength: 4, autocomplete: "off", "aria-label": `PIN for ${p.display}`});
    i.oninput = () => { i.value = i.value.replace(/\D/g, ""); if (i.value.length === 4) { const v = i.value; i.value = ""; go(p, v); } };
    pinBox.replaceChildren(h("p", {}, `PIN for ${p.display}`), i, h("button.quiet", {type: "button", onclick: () => { pinBox.hidden = true; err.textContent = ""; }}, "Cancel"));
    pinBox.hidden = false; err.textContent = ""; i.focus();
  };
  const tiles = d.profiles.map(p => h("button.ptile" + (p.name === d.current ? ".on" : ""), {type: "button", onclick: () => p.pin && p.name !== d.current ? ask(p) : go(p)},
    h("div.face", {}, h("span", {"aria-hidden": "true"}, p.display[0].toUpperCase())), h("b", {}, p.display),
    h("span.sub", {}, [p.maxage != null ? `Up to ${AGE[p.maxage]}` : "", p.pin ? "PIN" : ""].filter(Boolean).join("  ·  ") || "\u00a0")));
  show(h("div.whopick", {}, h("img", {src: "/static/icon.svg", width: 48, height: 48, alt: ""}), h("h1", {}, "Who's watching?"), h("div.ptiles", {}, tiles), pinBox, err,
    h("button.quiet", {type: "button", onclick: () => { $("#top").hidden = false; route(); }}, "Cancel")));
}
function profilesPart() {
  const box = h("div"), opened = new Set(); let adding = false;            // what's open stays open when it's drawn again
  const ageSel = v => h("select", {"aria-label": "Age limit"}, [["", "No limit"], ["0", "U"], ["8", "PG"], ["12", "12"], ["15", "15"], ["18", "18"]].map(([a, b]) => h("option", {value: a, selected: String(v ?? "") === a}, b)));
  const pinIn = label => h("input", {type: "password", inputmode: "numeric", pattern: "[0-9]*", maxlength: 4, autocomplete: "new-password", placeholder: "4 numbers", "aria-label": label});
  async function draw() {
    let d; try { d = await api("profiles"); } catch (e) { return box.replaceChildren(h("p.err", {}, e.message)); }
    const act = async (p, body, said) => { try { await api(`profiles/${encodeURIComponent(p.name)}`, body); toast(said); draw(); } catch (e) { toast(e.message); } };
    const pinCtl = p => { const i = pinIn(`New PIN for ${p.display}`);
      return h("div.pinctl", {}, i, h("button.btn", {type: "button", onclick: () => act(p, {pin: i.value}, p.pin ? "PIN changed." : "PIN set.")}, p.pin ? "Change PIN" : "Set PIN"),
        p.pin ? sure("Remove PIN", "Press again to remove it", () => act(p, {pin: ""}, "PIN removed.")) : null); };
    const [me, ...rest] = d.profiles;
    const n = h("input", {maxlength: 24, required: true}), a = ageSel(8), pin = pinIn("PIN, if you want one"), lv = h("input", {type: "checkbox"});
    const card = (p, k, sub, ...body) => { const c = foldCard({open: opened.has(p.name), ontoggle: () => c.open ? opened.add(p.name) : opened.delete(p.name)}, faceIcon(p.display, k), [h("div.srcname", {}, h("b", {}, p.display), p.pin ? h("span.state", {}, "PIN") : null, p.name === d.current ? h("span.state", {}, "You") : null), h("div.sub", {}, sub)], ...body); return c; };
    const add = h("details.person", {open: adding || !rest.length, ontoggle: () => { adding = add.open; }}, h("summary", {}, h("b", {}, "Add a profile")), form([field("Name", n), field("Age limit", a), field("PIN (optional)", pin), h("label.inline", {}, lv, " Live TV")], "Add profile", async () => {
        await api("profiles", {display: n.value, maxage: a.value === "" ? null : +a.value, pin: pin.value, live: lv.checked}); toast(n.value + " added."); adding = false; await load(); draw(); }));
    box.replaceChildren(h("div.ucards", {}, card(me, 0, "The account itself", h("p.sub", {}, me.pin ? "Nobody on another profile can switch to this one without the PIN." : rest.length ? "No PIN yet, so anyone on another profile can switch to this one. Set a PIN to stop that." : "A PIN stops other profiles switching to this one."), pinCtl(me)),
      rest.map((p, k) => {
        const age = ageSel(p.maxage), un = h("input", {type: "checkbox"}), live = h("input", {type: "checkbox"}); un.checked = p.unrated; live.checked = p.live;
        const keep = (el, body) => el.onchange = async () => { el.disabled = true; await act(p, body(), "Saved."); draw(); };              // drawn again either way, so it shows what was really saved
        keep(age, () => age.value === "" ? {nolimit: true} : {maxage: +age.value}); keep(un, () => ({unrated: un.checked})); keep(live, () => ({live: live.checked}));
        return card(p, k + 1, [p.maxage != null ? `Up to ${AGE[p.maxage]}` : "No age limit", p.live ? "Live TV" : null, p.today && p.today.left != null ? mins(p.today.left) + " left today" : null].filter(Boolean).join(" · "),
          pickLine("masks", "#f0a63a", "Age limit", "Only films and shows rated up to this", age), pickLine("film", "#6cb4ff", "Also ones with no age rating", "Some films and shows haven't been given one", un), pickLine("live", "#ff8a7a", "Live TV", "Channels have no age ratings", live),
          h("div.pinrow", {}, h("b", {}, "PIN"), pinCtl(p)), screenCtl(p, me, draw),
          h("div.acts.uacts", {}, sure("Remove profile", `Press again to remove ${p.display} and its history`, async () => { try { await api(`profiles/${encodeURIComponent(p.name)}/delete`, {}); toast(p.display + " removed."); await load(); draw(); } catch (e) { toast(e.message); } })));
      })), add);
  }
  draw();
  return [h("h2", {}, "Profiles"), h("p.mut", {}, "Each profile has its own Continue watching, watchlist and languages. One with an age limit only sees films and shows rated up to that age, and has no Discover, Calendar or recording."), box];
}
// the side menu in this person's own order, without what they've hidden
const MENUNAMES = {night: "Movie night", home: "Home", discover: "Discover", calendar: "Calendar", watchlist: "Watchlist", films: "Films", shows: "TV Shows", sports: "My Sports", live: "Live TV", recordings: "Recordings"};
// Sports: Sportarr's leagues, each like a show, with the newest events first
// ---------- 0.51: live sport from the TV guide, on the Sports page and the home page ----------
// the channel showing it right now (an event can move from one channel to another), else the first
const evCh = e => { const t = Date.now() / 1000; return e.channels.find(c => c.start <= t && c.stop > t) || e.channels[0]; };
// an event's channels, one after another: the first that works is watched
const watchEv = (e, first) => { const t = Date.now() / 1000, on = e.channels.filter(c => c.start <= t && c.stop > t && c.id !== first.id).map(c => live.list.find(x => x.id === c.id)).filter(Boolean);
  const go = (x, rest) => ({...x, auto: true, ...(rest.length ? {alt: () => go(rest[0], rest.slice(1))} : {})}), c = live.list.find(x => x.id === first.id); if (c) openLive(go(c, on)); else toast("That channel isn't in your list."); };
const watchCh = id => { const c = live.list.find(x => x.id === id); if (c) openLive(c); else toast("That channel isn't in your list."); };
function sportRow(d) {
  // 0.60.2: someone who follows sports always has the row: what's on now, then their next games, even days away
  if (d?.following?.length && d.banner?.length) {
    const now = Date.now() / 1000, on = e => e.start <= now && e.stop > now, rank = e => on(e) ? e.live ? 0 : 1 : e.start ? 2 : 3;
    const l = [...d.banner].sort((a, b) => rank(a) - rank(b) || a.start - b.start);
    return slider("My sports", l.map(e => { const o = on(e), ch = e.channels.length ? evCh(e) : null, when = !e.start ? "Nothing in the TV guide yet" : o ? (e.live ? "Live now" : "On now") + ", until " + hm(e.stop) : day(e.start) + (e.timed ? ", " + hm(e.start) : "");
      return wideCard(`${e.title}, ${when}${ch ? " on " + ch.name : ""}`, e.pic ? h("img", {src: e.pic, alt: "", loading: "lazy"}) : e.sides?.length ? crests(e.sides) : e.badge ? h("img.logo", {src: e.badge, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}) : null, e.pic || e.badge || e.sides?.length ? "" : e.league,
        e.title, [when, ch?.name || (e.league === e.title ? null : e.league)].filter(Boolean).join("  ·  "), o ? Math.min(100, 100 * (now - e.start) / (e.stop - e.start)) : null, () => o && ch ? watchCh(ch.id) : location.hash = "#/sports"); }), {wide: true, all: "#/sports"});
  }
  const t = Date.now() / 1000, end = new Date().setHours(23, 59, 59, 0) / 1000, until = Math.max(end, t + 6 * 3600);
  const l = (d?.events || []).filter(e => e.live && e.stop > t && e.start < until && wantsSport(d, e)).slice(0, 20);       // only what this person wants; replays of fights stay on the Sports page
  return l.length ? slider("Live sport today", l.map(e => { const on = e.start <= t, ch = evCh(e);
    return wideCard(`${e.name}, ${on ? "on now" : "at " + hm(e.start)} on ${ch.name}`, e.pic ? h("img", {src: e.pic, alt: "", loading: "lazy"}) : ch.logo ? h("img.logo", {src: ch.logo, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}) : null, e.pic || ch.logo ? "" : ch.name,
      e.name, `${e.kind}  ·  ${on ? "on now, until " + hm(e.stop) : hm(e.start)}  ·  ${ch.name}`, on ? Math.min(100, 100 * (t - e.start) / (e.stop - e.start)) : null,
      () => on ? watchCh(ch.id) : location.hash = "#/sports"); }), {wide: true, all: "#/sports"}) : null;
}
let sportKind = "";
// 0.58: each account's sports folder: how full it is, and what's in it
const fullness = f => f.limit ? Math.min(100, 100 * f.used / f.limit) : 0, folderCls = f => !f.limit ? "" : f.used + f.booked >= f.limit * .98 ? ".full" : f.used + f.booked >= f.limit * .8 ? ".near" : "";
const folderBar = f => f.limit ? h("div.fmeter" + folderCls(f), {role: "meter", "aria-label": "Sports folder", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(fullness(f))}, h("i", {"width%": fullness(f)}), h("i.bk", {"width%": Math.min(100 - fullness(f), 100 * f.booked / f.limit)})) : null;
const folderText = f => f.limit ? `${f.used ? gb(f.used) : "0 GB"} of ${gb(f.limit).replace(".0 ", " ")} used` : `${gb(f.used)} used, no limit`;
let folderOpen = false;
// 0.60: "Show me around": a walk through the pages, pointing at one thing at a time. Steps for things this person hasn't got are left out
const inMenu = m => { const a = $(`#top nav a[data-m="${m}"]`); return !!a && !a.hidden && a.offsetParent !== null; };
const TOUR = [
  {title: "Welcome to Tellynest", text: "Here's a quick look round. Press Next to go on, or Stop at any time."},
  {go: "#/", at: "#top nav", title: "The menu", text: "Everything is in here: films, TV shows, sports, live TV and your recordings."},
  {at: "#search", title: "Search", text: "Type a film, a show or an actor's name to find it."},
  {at: ".feat", title: "What's new", text: "The latest films and episodes. Press Play to start one, or More info to read about it."},
  {if: () => inMenu("discover"), go: "#/discover", at: "#page .row .tile, #page .tile", title: "Discover", text: () => "Popular films and series, including ones that aren't here yet." + (LIB.role === "admin" || LIB.menu ? " Open one to see if you can ask for it." : "")},
  {if: () => LIB.leagues && inMenu("sports"), go: "#/sports", at: ".lgtitle", title: "Pick your sports", text: "Press + Add league and choose the leagues or teams you like. After that, this page only shows those."},
  {if: () => LIB.live && inMenu("sports"), go: "#/sports", at: ".sfeat", title: "Your games", text: "What's on now and coming up for the sports you picked, with buttons to watch or record."},
  {if: () => LIB.record && inMenu("sports"), at: ".sfolder", title: "Your sports folder", text: "Sport you record is kept here. The bar shows how full it is. When it's full, delete something to make room."},
  {if: () => LIB.leagues && inMenu("sports"), at: ".calbtn", title: "Your calendar", text: "A month view of the games coming up for the teams and leagues you picked."},
  {if: () => LIB.live && inMenu("live"), go: "#/live", at: "#page .cell", title: "Live TV", text: () => "The TV guide. Press a programme that's on now to watch it" + (LIB.record ? ", or a later one to record it." : ".")},
  {if: () => LIB.recs && inMenu("recordings"), go: "#/recordings", at: "#page h1", title: "Recordings", text: "Everything you've recorded or booked. If someone else records the same programme, you share it and the file is only saved once."},
  {at: "#bell", title: "Notices", text: "A dot here means there's news, such as something you asked for being ready."},
  {at: "#me", title: "You", text: "Your profile, your own settings, and signing out."},
  {go: "#/", at: "#tour", title: "That's it", text: "Press this button whenever you want to look round again."}];
let touring = null;
const tourKey = () => "tour:" + LIB.user;
function tour() {
  touring?.end();
  const steps = TOUR.filter(s => !s.if || s.if()), hole = h("div.tourhole", {"aria-hidden": "true"}), box = h("div.tourbox", {role: "dialog", "aria-label": "Show me around", tabindex: "-1"}), root = h("div.tour", {}, hole, box), by = document.activeElement;
  let n = -1, el = null, run = 0, alive = true;
  try { localStorage.setItem(tourKey(), "1"); } catch {}
  const place = () => { if (!alive) return; requestAnimationFrame(place);
    if (el && !el.isConnected) el = document.querySelector(steps[n].at);
    const r = el?.getBoundingClientRect(), W = innerWidth, H = innerHeight, bw = box.offsetWidth, bh = box.offsetHeight;
    if (!r || !r.width) { hole.style.cssText = `left:${W / 2}px;top:${H / 2}px;width:0;height:0;border:0`; box.style.left = (W - bw) / 2 + "px"; box.style.top = (H - bh) / 2 + "px"; return; }
    const x = Math.max(4, r.left - 6), y = Math.max(4, r.top - 6), x2 = Math.min(W - 4, r.right + 6), y2 = Math.min(H - 4, r.bottom + 6);
    hole.style.cssText = `left:${x}px;top:${y}px;width:${Math.max(0, x2 - x)}px;height:${Math.max(0, y2 - y)}px`;
    let left = Math.min(Math.max(12, x), W - bw - 12), top = y2 + 12;
    if (top + bh > H - 12) top = y - bh - 12;                          // no room under it: above, else beside, else over its lower part
    if (top < 12) { top = Math.max(12, Math.min(y + 12, H - bh - 12)); if (x2 + bw + 24 < W) left = x2 + 12; else if (x - bw - 12 > 12) left = x - bw - 12; else top = H - bh - 12; }
    box.style.left = left + "px"; box.style.top = top + "px"; };
  const step = async (to, dir) => {
    const mine = ++run;
    for (;; to += dir) {
      if (to < 0) return; if (to >= steps.length) return end();
      const s = steps[to], page = [...steps.slice(0, to + 1)].reverse().find(x => x.go)?.go;
      if (page && (location.hash || "#/") !== page) location.hash = page;
      let f = null;
      for (let i = 0; s.at && i < 40; i++) {                        // the page may still be loading
        f = [...document.querySelectorAll(s.at)].find(x => x.getClientRects().length);
        if (f || i > 12 && $("#page")?.children.length) break;
        await new Promise(r => setTimeout(r, 100)); if (mine !== run || !alive) return; }
      if (s.at && !f) continue;                                      // not on this person's page
      n = to; el = f; f?.scrollIntoView({block: "center"}); break; }
    const s = steps[n], last = n === steps.length - 1;
    const next = h("button.main", {type: "button", onclick: () => { if (last) return end(); next.disabled = true; step(n + 1, 1); }}, last ? "Done" : n ? "Next" : "Show me");
    box.replaceChildren(h("div.sub", {}, `${n + 1} of ${steps.length}`), h("h2", {}, s.title), h("p", {"aria-live": "polite"}, typeof s.text === "function" ? s.text() : s.text),
      h("div.acts", {}, next, ...(n ? [h("button", {type: "button", onclick: () => step(n - 1, -1)}, "Back")] : []), ...(last ? [] : [h("button.quiet", {type: "button", onclick: () => end()}, "Stop")])));
    next.focus({preventScroll: true}); };
  const key = e => { if (e.key === "Escape") { e.stopPropagation(); end(); } else if (e.key === "Tab") {         // the keyboard stays in the box
    const b = [...box.querySelectorAll("button")], i = b.indexOf(document.activeElement); e.preventDefault(); b[(i + (e.shiftKey ? -1 : 1) + b.length) % b.length]?.focus(); } };
  const end = () => { if (!alive) return; alive = false; touring = null; root.remove(); document.removeEventListener("keydown", key, true); if (by?.isConnected) by.focus?.({preventScroll: true}); };
  touring = {end}; document.addEventListener("keydown", key, true); document.body.append(root); place(); step(0, 1);
}
function tourBtn() {
  if ($("#tour")) return;
  $("#setlink").before(h("button.cbtn", {id: "tour", type: "button", "aria-label": "Show me around", title: "Show me around", onclick: tour}, "?"));
  let seen = true; try { seen = !!localStorage.getItem(tourKey()); } catch {}
  if (seen || P) return;                                              // offered once on each device
  const no = () => { try { localStorage.setItem(tourKey(), "1"); } catch {} ask.remove(); }, ask = h("div.tourask", {role: "region", "aria-label": "New here?"}, h("b", {}, "New here?"), h("p", {}, "See what everything does in about a minute."),
    h("div.acts", {}, h("button.main", {type: "button", onclick: () => { no(); tour(); }}, "Show me around"), h("button.quiet", {type: "button", onclick: no}, "No thanks")));
  document.body.append(ask);
}
// 0.60: the sports someone follows, in big pictures at the top, like the home page's banner
let sportAt = 0;
function sportFeature(l, book) {
  if (!l?.length) return null;
  const box = h("section.feat.sfeat", {"aria-label": "My sports"}), dots = h("div.dots");
  const open = n => {
    const e = l[sportAt = n], t = Date.now() / 1000, on = e.stop > t && e.start <= t, ch = e.channels.length ? evCh(e) : null;
    const blank = () => h("div.back.plain", {"aria-hidden": "true"}, crests(e.sides, badge({name: e.league, badge: e.badge}))); let img = blank();
    if (e.pic) { img = h("img.back" + (e.poster ? ".poster" : ""), {src: e.pic, alt: ""}); img.addEventListener("error", () => img.replaceWith(blank())); }
    const when = !e.start ? "Nothing in the TV guide yet" : on ? "On now, until " + hm(e.stop) : e.timed ? `${day(e.start)}, ${hm(e.start)}` : day(e.start);
    dots.replaceChildren(...l.map((x, i) => h("button", {"aria-label": x.title, "aria-current": i === n ? "true" : null, onclick: () => { open(i); dots.children[i]?.focus(); }})));
    box.replaceChildren(img, h("div.feattext", {}, h("div.kick", {}, [on ? e.live ? "Live now" : "On now" : e.start ? "Coming up" : "Following", e.league === e.title ? null : e.league].filter(Boolean).join("  ·  ")), e.pic ? crests(e.sides, null) : null, h("h1", {}, e.title),
      h("div.facts", {}, [when, ch ? e.channels.slice(0, 3).map(c => c.name).join(", ") : e.start ? "Not in the TV guide yet" : null].filter(Boolean).join("  ·  "), e.start && e.timed !== false ? countdown(e.start) : null), e.sub ? h("p", {}, e.sub) : null,
      ch ? h("div.acts", {}, on ? h("button.main", {onclick: () => watchEv(e, ch)}, e.live ? "Watch live" : "Watch") : null, LIB.record ? e.channels.some(c => c.rec) ? h("span.rec", {}, "● Booked") : h("button", {onclick: () => book({...e, name: e.title})}, "Record") : null) : null), ...(l.length > 1 ? [dots] : []));
  };
  open(sportAt % l.length);
  turns(box, l.length, () => open((sportAt + 1) % l.length));
  return box;
}
// 0.76: a picture of someone's own for a recording; the ones with a picture get a tile on My Sports
function recPicture(r, after) {
  const save = async d => { try { await api(`recordings/${r.id}/picture`, {picture: d}); toast(d ? "Picture saved." : "Picture taken off."); after(); } catch (e) { toast(e.message); } };
  const pick = h("input", {type: "file", accept: "image/jpeg,image/png,image/webp", hidden: true, onchange: async () => { const f = pick.files[0]; pick.value = ""; if (f) try { await save(await posterFrom(f)); } catch (e) { toast(e.message); } }});
  return [h("button.quiet", {type: "button", onclick: () => pick.click()}, r.pic ? "Change picture" : "Add a picture"), r.pic ? h("button.quiet", {type: "button", onclick: () => save("")}, "Take picture off") : null, pick];
}
const recTiles = (l, play) => l.length ? [h("h2", {}, "Recorded matches"), h("div.grid", {}, l.map(r => h("a.tile", {href: "#/sports", "aria-label": `Play ${r.title}`, onclick: e => { e.preventDefault(); play({...r, name: r.title}); }}, picture({title: r.title, poster: r.pic}), h("div.name", {}, r.title), h("div.sub", {}, r.sub || day(r.start)))))] : null;
function sportFolder(f, play, after) {
  const act = async (id, msg) => { try { goneToast(await api(`recordings/${id}/remove`, {}), msg); setTimeout(after, 400); } catch (e) { toast(e.message); } };
  const room = !f.limit ? "" : f.hours >= 1 ? `Room for about ${plural(Math.floor(f.hours), "hour")} more` : "Full. Delete something to record more";
  const list = h("details.flist", {open: folderOpen}, h("summary", {}, f.items.length ? `Show what's in it (${f.items.length})` : "Nothing in it yet"), f.items.length ? h("ul.lines", {}, f.items.map(r => h("li", {}, h("div", {}, h("b", {}, r.title), goesTag(r), r.sub ? h("span.sub", {}, "  " + r.sub) : null,
      h("div.sub", {}, [day(r.start), r.chname, r.status === "done" ? gb(r.size) : r.status === "recording" ? "recording now" : `booked, about ${gb(r.size)}`, sharedWith(r)].filter(Boolean).join("  ·  "))),
    h("div.acts", {}, [r.status === "done" ? [h("button.main", {onclick: () => play({...r, name: r.title})}, "Play"), recPicture(r, after)].flat() : null, keepBtn(r, after),
      r.status === "scheduled" ? h("button.quiet", {onclick: () => act(r.id, "Cancelled.")}, "Cancel") : r.status === "recording" ? sure(sharedWith(r) ? "Leave" : "Stop", sharedWith(r) ? "Press again to leave it" : "Press again to stop", () => act(r.id, "Stopped. What was recorded is being saved.")) : sure("Delete", "Press again to delete", () => act(r.id, "Deleted."))].flat())))) : h("p.mut", {}, "Press Record next to a game and it's saved here."));
  list.addEventListener("toggle", () => folderOpen = list.open);
  return h("section.sfolder", {"aria-label": "My sports folder"}, h("div.fhead", {}, h("span.fico", {"aria-hidden": "true"}, "📁"), h("div", {}, h("h2", {}, "My sports folder"), h("div.sub", {}, f.name)), h("b.fnum", {}, folderText(f))),
    folderBar(f), h("p.sub", {}, [room, f.booked ? `${gb(f.booked)} booked` : ""].filter(Boolean).join("  ·  ")), list);
}
// 0.57: My sports. Pick a league, then all of it or only some teams; what's in the TV guide for them comes first
// 0.76: "in 2 h 10 min" next to anything in the coming day, kept up to date while the page is open
const inTime = at => { const m = Math.ceil(at - Date.now() / 1000) / 60; return m <= 0 ? "starting now" : m < 60 ? `in ${Math.ceil(m)} min` : m < 1440 ? `in ${Math.floor(m / 60)} h${Math.floor(m % 60) ? ` ${Math.floor(m % 60)} min` : ""}` : ""; };
const countdown = at => at > Date.now() / 1000 && inTime(at) ? h("span.cd", {"data-at": at}, inTime(at)) : null;
setInterval(() => document.querySelectorAll(".cd").forEach(e => { e.textContent = inTime(+e.dataset.at); }), 20000);
const initials = n => (w => (w.length > 1 ? w[0][0] + w[w.length - 1][0] : n.slice(0, 2)).toUpperCase())(n.split(/[^\p{L}\p{N}]+/u).filter(Boolean));
const badge = (x, cls = "") => { const el = h("span.lgbadge" + cls, {"aria-hidden": "true"});
  const plain = () => { el.style.background = `hsl(${[...x.name].reduce((a, c) => (a * 31 + c.codePointAt(0)) % 360, 7)} 45% 32%)`; el.style.color = "#fff"; el.replaceChildren(initials(x.name)); }; if (!x.badge) { plain(); return el; }
  const i = h("img", {src: x.badge, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}); i.addEventListener("error", plain); el.append(i); return el; };
// 0.76: a game's two teams, side by side; without their logos, the league's
const crests = (l, other) => l?.length ? h("span.crests", {"aria-hidden": "true"}, l.map(x => badge(x))) : other;
// what one person sees: the leagues they follow, or, following none, every sport they haven't switched off
const wantsSport = (d, e) => d.following?.length ? !!e.mine?.length : !d.off?.includes(e.kind);
function sportChooser(d, done) {
  const box = h("dialog.lgdlg.short", {"aria-label": "Choose sports"}), off = new Set(d.off), shut = () => box.close();
  box.addEventListener("close", () => box.remove()); box.addEventListener("click", e => { if (e.target === box) shut(); });
  const save = async () => { try { await api("sports/off", {off: [...off]}); toast("Saved. Only you see it this way."); shut(); done(); } catch (e) { toast(e.message); } };
  box.append(h("div.lgbody", {}, h("div.lghead", {}, h("h2", {}, "Choose sports"), h("button.quiet.lgx", {type: "button", "aria-label": "Close", onclick: shut}, "✕")),
    h("p.mut", {}, "Untick what you don't want to see. This is just for you."),
    h("div.lgteams", {}, d.kinds.map(k => { const i = h("input", {type: "checkbox"}); i.checked = !off.has(k); i.onchange = () => i.checked ? off.delete(k) : off.add(k); return h("label.lgteam", {}, i, h("span", {}, k === "Sport" ? "Other sport" : k)); })),
    h("div.acts.lgfoot", {}, h("button.main", {type: "button", onclick: save}, "Save"))));
  document.body.append(box); box.showModal();
}
function leaguePicker(following, start, done) {
  const box = h("dialog.lgdlg", {"aria-label": "Add league"}), body = h("div.lgbody"); let changed = false, gone = false, tm;
  const shut = () => box.close();
  box.addEventListener("close", () => { gone = true; clearTimeout(tm); box.remove(); if (changed) done(); });
  box.addEventListener("click", e => { if (e.target === box) shut(); });
  const head = (title, back) => h("div.lghead", {}, back ? h("button.quiet", {type: "button", onclick: back}, "‹ Back") : null, h("h2", {}, title), h("button.quiet.lgx", {type: "button", "aria-label": "Close", onclick: shut}, "✕"));
  const send = async (x, teams, remove, auto) => { try { following = (await api("sports/mine", {id: x.id, teams, remove: !!remove, ...auto})).following; changed = true;
    toast(remove ? `You've stopped following ${x.name}.` : teams.length ? `Following ${plural(teams.length, "team")} in ${x.name}.` : `Following ${x.name}.`); return true; } catch (e) { toast(e.message); return false; } };
  const one = async x => {            // a league: all of it, or some teams
    const had = following.find(f => f.id === x.id), picked = new Set(had?.teams || []), auto = {rec: !!had?.rec, remind: had?.remind !== false}, foot = h("div.acts.lgfoot"), list = h("div.lgteams"), find = h("input", {type: "search", placeholder: "Find a team", "aria-label": "Find a team", hidden: true});
    const opt = (k, name, sub) => { const i = h("input", {type: "checkbox"}); i.checked = auto[k]; i.onchange = () => { auto[k] = i.checked; }; return h("label.lgopt", {}, i, h("span", {}, name, h("span.sub", {}, sub))); };
    const drawFoot = () => foot.replaceChildren(...[picked.size ? h("div.lgopts", {}, opt("remind", "Remind me", "The bell rings 15 minutes before a match"), LIB.record ? opt("rec", "Record every match", "Booked as soon as it's in the TV guide, while there's room") : null) : null,
      h("button.main", {type: "button", onclick: async () => { if (await send(x, [...picked], false, picked.size ? {remind: auto.remind, ...(LIB.record ? {rec: auto.rec} : {})} : {})) shut(); }}, picked.size ? `Follow ${plural(picked.size, "team")}` : "Follow the whole league"),
      had ? h("button.quiet", {type: "button", onclick: async () => { if (await send(x, [], true)) shut(); }}, "Stop following") : null].filter(Boolean));
    body.replaceChildren(head(x.name, start ? null : all), h("div.lgone", {}, badge(x, ".big"), h("p.mut", {}, x.teams === false ? "Its events show on My Sports when they're in your TV guide." : "Follow all of it, or tick the teams you want. A team's games show in every competition it plays in.")), find, list, foot);
    drawFoot();
    if (x.teams === false) return;
    const tick = t => { const i = h("input", {type: "checkbox"}); i.checked = picked.has(t.name); i.onchange = () => { i.checked ? picked.add(t.name) : picked.delete(t.name); drawFoot(); }; return h("label.lgteam", {}, i, badge(t), h("span", {}, t.name)); };
    const load = async n => { if (gone || !list.isConnected) return; let d; try { d = await api(`sports/leagues/${x.id}/teams`); } catch (e) { return list.replaceChildren(h("p.mut", {}, e.message)); } if (gone || !list.isConnected) return;
      if (!d.ready) { list.replaceChildren(h("p.mut", {}, n > 24 ? "The teams didn't arrive. You can still follow the whole league, and pick teams another time." : "Getting the teams. This can take a minute…")); if (n <= 24) tm = setTimeout(() => load(n + 1), 5000); return; }
      if (d.logos && n < 200) tm = setTimeout(() => load(n + 1), 8000);          // 0.76: logos come a few at a time
      for (const t of picked) if (!d.teams.some(k => k.name === t)) d.teams.unshift({name: t, badge: ""});
      if (!d.teams.length) return list.replaceChildren(h("p.mut", {}, "There's no list of teams for this one."));
      find.hidden = d.teams.length < 12;
      const draw = () => { const q = find.value.trim().toLowerCase(), l = d.teams.filter(t => t.name.toLowerCase().includes(q)); const y = list.scrollTop; list.replaceChildren(...l.length ? l.map(tick) : [h("p.mut", {}, "No team with that name.")]); list.scrollTop = y; };
      find.oninput = draw; draw(); };
    list.replaceChildren(h("p.mut", {}, "Getting the teams…")); load(0);
  };
  let q = "", kind = "", seq = 0;
  const all = () => {                 // every league: search, or choose a sport
    const find = h("input", {type: "search", placeholder: "Search leagues: Premier League, UFC, darts…", value: q, "aria-label": "Search leagues"}), pick = h("select", {"aria-label": "Sport"}, h("option", {value: ""}, "Every sport")), out = h("div.lgs", {"aria-live": "polite"});
    const go = async () => { const me = ++seq; let d; try { d = await api(`sports/leagues?q=${encodeURIComponent(q)}&sport=${encodeURIComponent(kind)}`); } catch (e) { if (me === seq) out.replaceChildren(h("p.mut", {}, e.message)); return; }
      if (me !== seq || gone) return;
      if (pick.options.length < 2) { pick.append(...d.sports.map(s => h("option", {value: s}, s))); pick.value = kind; }
      out.replaceChildren(...[q || kind ? null : h("p.mut", {}, `Popular ones. Search to see all ${d.total.toLocaleString()}.`), ...d.leagues.map(x => { const f = following.find(y => y.id === x.id);
        return h("button.lgrow", {type: "button", onclick: () => one(x)}, badge(x), h("span.lgname", {}, h("b", {}, x.name), h("span.sub", {}, x.sport)), f ? h("span.lgon", {}, f.teams.length ? "✓ " + plural(f.teams.length, "team") : "✓ Following") : h("span.lgadd", {"aria-hidden": "true"}, "+")); }),
        d.leagues.length ? null : h("p.mut", {}, "No league with that name."), d.more ? h("p.mut", {}, `And ${d.more} more. Type a bit more to narrow it down.`) : null].filter(Boolean)); };
    find.oninput = () => { q = find.value.trim(); clearTimeout(tm); tm = setTimeout(go, 250); };
    pick.onchange = () => { kind = pick.value; go(); };
    body.replaceChildren(head("Add league"), h("div.lgbar", {}, find, pick), out); go(); if (matchMedia("(hover:hover)").matches) find.focus();
  };
  box.append(body); document.body.append(box); box.showModal(); start ? one(start) : all();
}
// ---------- 0.61: where to watch: every channel showing a game, tested when it's on ----------
const PAIRED = /\s(?:vs?\.?|versus)\s/i;
function whereDlg(g, after) {
  const box = h("dialog.lgdlg.short.where", {"aria-label": "Where to watch " + g.name}), out = h("div.wherelist", {"aria-live": "polite"}); let gone = false, changed = false;
  box.addEventListener("close", () => { gone = true; box.remove(); if (changed) after?.(); }); box.addEventListener("click", e => { if (e.target === box) box.close(); });
  const when = g.timed ? `${day(g.start)} ${hm(g.start)}` : `${day(g.start)}, time not known yet`;
  box.append(h("div.lgbody", {}, h("div.lghead", {}, h("h2", {}, g.name), h("button.quiet.lgx", {type: "button", "aria-label": "Close", onclick: () => box.close()}, "✕")), h("p.mut", {}, [g.league, when].filter(Boolean).join("  ·  ")), out));
  document.body.append(box); box.showModal(); out.replaceChildren(h("p.mut", {}, "Looking through the guide and the channel names…"));
  const say = c => { const s = c.test; return !s ? null : s.state === "ok" ? h("span.tag.works", {}, `✓ Works${s.height ? ", " + (s.height >= 2000 ? "4K" : s.height + "p") : ""}`) : s.state === "bad" ? h("span.tag.dead", {}, "✗ No picture") : s.state === "wait" ? h("span.tag", {}, "Testing…") : h("span.tag", {}, "Not tested"); };
  const state = c => c.test?.state === "ok" ? 0 : c.test?.state === "bad" ? 2 : 1;
  (async () => {
    let d; const q = new URLSearchParams({name: g.name, at: g.start, timed: g.timed, league: g.league || "", fight: !!g.fight});
    try { d = await api("sports/where?" + q); } catch (e) { return out.replaceChildren(h("p.warn", {}, e.message)); }
    if (gone) return;
    const t = Date.now() / 1000, l = [...(g.own || []).filter(c => !d.channels.some(x => x.id === c.id)).map(c => ({...c, mine: true, guide: true, country: "", quality: ""})), ...d.channels], soon = g.timed ? g.start - 900 <= t && (g.stop || g.start + 3 * 3600) > t : l.some(c => c.start <= t && c.stop > t);
    let busy = false, showAll = false;
    const draw = () => { if (gone) return;
      if (!l.length) return out.replaceChildren(h("p.mut", {}, g.start > t + 5 * 86400 ? "No channel has it yet. TV guides only cover the next few days, so look again nearer the time." : "No channel has it in the guide or in its name. It may not be on TV here, or its channel gets its name on the day."));
      const sorted = [...l].sort((a, b) => state(a) - state(b) || (state(a) ? 0 : (b.test.height || 0) - (a.test.height || 0))), some = showAll ? sorted : sorted.slice(0, 12);
      out.replaceChildren(...[h("p.mut", {}, `${plural(l.length, "channel")}. ` + (soon ? busy ? "Testing the first few…" : "Tested means a picture is coming, not that it's this game." : "They're tested when the game is about to start.")),
        h("ul.fchans", {}, some.map(c => h("li", {}, h("span.cn", {}, c.name), h("span.chips", {}, say(c), [c.country, c.test?.height ? "" : c.quality, c.guide ? "" : "event channel", c.mine ? "" : "switched off"].filter(Boolean).map(x => h("span.tag", {}, x))),
          h("span.acts", {}, soon || c.start <= t && c.stop > t ? h("button" + (c === sorted[0] ? ".main" : ""), {onclick: () => { const rest = sorted.slice(sorted.indexOf(c) + 1).filter(x => state(x) < 2); box.close(); openLive(chain(c, rest)); }}, "Watch") : null,
            LIB.record && c.guide && c.stop > t ? c.rec ? h("span.rec", {}, "● Booked") : h("button", {onclick: async () => { try { const r = await api("recordings", {channel: c.id, start: c.start}); c.rec = changed = true; bookedToast(r, `${g.name} will be recorded from ${c.name}.`); draw(); } catch (x) { toast(x.message); } }}, "Record") : null)))),
        sorted.length > some.length ? h("button.quiet", {onclick: () => { showAll = true; draw(); }}, `Show ${sorted.length - some.length} more`) : null, soon && !busy && l.some(c => !c.test || c.test.state === "busy") ? h("button.quiet", {onclick: () => run(4)}, "Test more") : null].filter(Boolean)); };
    const chain = (c, rest) => ({...searchCh({name: g.name}, c, []), auto: true, ...(rest.length ? {alt: () => chain(rest[0], rest.slice(1))} : {})});
    const run = async n => { busy = true;
      for (const c of l.filter(c => !c.test || c.test.state === "busy").slice(0, n)) { if (gone) return; c.test = {state: "wait"}; draw();
        try { c.test = await api(`live/${c.id}/check`, {}); } catch { c.test = {state: "busy"}; }
        if (c.test.state === "busy") break; }          // the connections are needed: leave the rest
      busy = false; draw(); };
    draw(); if (l.length && soon) run(4);
  })();
}
// ---------- a channel from "where to watch" ----------
function searchCh(e, c, rest) {
  // a channel from a search result, in the shape the live player uses; "Try another channel" opens the next one in the list
  const t = Date.now() / 1000, prog = c.guide && c.start ? {title: e.name, start: c.start, stop: c.stop, rec: c.rec} : null;
  const x = {id: c.id, num: "", name: c.name, logo: c.logo, now: prog && prog.start <= t ? prog : null, next: null};
  if (rest.length) x.alt = () => searchCh(e, rest[0], rest.slice(1));
  return x;
}
// 0.73: leagues to follow next: the same sports as the ones followed already come first, then the popular ones. Open until something is followed.
let tipLeagues = null;
function sportTips(follows) {
  const row = h("div.lgmine"), box = h("details.lgtips", {open: !follows.length, hidden: true}, h("summary", {}, "Suggestions for you"), h("p.mut", {}, "Tap one to follow all of it, or just your teams."), row);
  (async () => {
    try { tipLeagues ||= (await api("sports/leagues")).leagues; } catch { return; }
    const have = new Set(follows.map(f => f.id)), kinds = new Set(tipLeagues.filter(x => have.has(x.id)).map(x => x.sport)), n = new Map();
    // one of each sport at a time, so it isn't all football
    const l = tipLeagues.filter(x => !have.has(x.id)).map((x, i) => { const k = n.get(x.sport) || 0; n.set(x.sport, k + 1); return {x, at: (kinds.has(x.sport) ? 0 : 100) + k * 10 + i / 100}; }).sort((a, b) => a.at - b.at).slice(0, 8);
    row.replaceChildren(...l.map(({x}) => h("button.lgchip", {type: "button", "aria-label": `Follow ${x.name}`, onclick: () => leaguePicker(follows, x, sportsPage)}, badge(x), h("span", {}, x.name, h("span.sub", {}, x.sport)), h("span.lgadd", {"aria-hidden": "true"}, "+"))));
    box.hidden = !l.length;
  })();
  return box;
}
async function sportsPage() {
  const at = location.hash, all = LIB.titles.filter(t => t.sport).sort((a, b) => (b.newest || 0) - (a.newest || 0));
  let d = null;
  if (LIB.live) { try { [d] = await Promise.all([api("live/sport"), liveLoad()]); } catch {} if (location.hash !== at || !LIB) return; }
  const t = Date.now() / 1000, follows = d?.following || [], evs = (d?.events || []).filter(e => e.stop > t && wantsSport(d, e)), kinds = [...new Set(evs.map(e => e.kind))].sort();
  if (sportKind && !kinds.includes(sportKind)) sportKind = "";
  const pick = evs.filter(e => follows.length || !sportKind || e.kind === sportKind);       // following something: only that, and no sport buttons
  const book = async e => { try { const r = await api("recordings", {channel: e.channels[0].id, start: e.start}); bookedToast(r, `${e.name} will be recorded.`); } catch (x) { toast(x.message); } sportsPage(); };
  // 0.54: a picture on every card: Sportarr's or the guide's (small copies made on the server), the league's poster, else the channel's logo
  const evPic = e => { const ch = evCh(e), i = e.pic ? h("img", {src: e.pic, alt: "", loading: "lazy"}) : ch?.logo ? h("img.logo", {src: ch.logo, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}) : null;
    if (i) i.addEventListener("error", () => { if (e.pic && ch?.logo && !i.classList.contains("logo")) { i.className = "logo"; i.referrerPolicy = "no-referrer"; i.src = ch.logo; } else i.remove(); });
    return h("div.evpic", {"aria-hidden": "true"}, !e.pic && e.sides?.length ? crests(e.sides) : i || h("span", {}, (ch?.name || e.name).slice(0, 3))); };
  const line = (e, more) => { const on = e.start <= t;
    return h("li.evline", {}, evPic(e), h("div", {}, h("b", {}, e.pic ? crests(e.sides, null) : null, e.name), e.fight ? h("span.tag" + (e.live ? ".acc" : ""), {}, e.live ? "Live" : "Replay") : null, e.sub ? h("span.sub", {}, "  " + e.sub) : null,
      h("div.sub", {}, [e.kind, on ? "on now, until " + hm(e.stop) : `${hm(e.start)}–${hm(e.stop)}`, e.channels.map(c => c.name).join(", "), more ? `${more} more showing${more > 1 ? "s" : ""} that day` : ""].filter(Boolean).join("  ·  "), countdown(e.start))),
      h("div.acts", {}, on ? h("button.main", {onclick: () => watchEv(e, evCh(e))}, e.live ? "Watch live" : "Watch") : null,
        LIB.record ? e.channels.some(c => c.rec) ? h("span.rec", {}, "● Booked") : h("button", {onclick: () => book(e)}, "Record") : null,
        h("button.quiet", {onclick: () => whereDlg({name: PAIRED.test(e.name) || !e.sub ? e.name : e.sub, start: e.start, stop: e.stop, timed: true, league: e.mine?.[0] || "", fight: e.fight, own: e.channels}, sportsPage)}, "Channels"))); };
  const add = () => leaguePicker(follows, null, sportsPage);
  const mineH = d?.leagues || follows.length ? [h("div.lgtitle", {}, h("h2", {}, follows.length ? "What you follow" : "Personalise your sports"), h("div.acts", {}, d?.leagues || follows.length ? h("a.btn.calbtn", {href: "#/calendar", onclick: () => { CAL.want = "sport"; CAL.month = CAL.day = null; }}, "📅 Calendar") : null, d?.leagues ? h("button" + (follows.length ? ".quiet" : ".main"), {type: "button", onclick: add}, "+ Add league") : null)),
    follows.length ? h("div.lgmine", {}, follows.map(f => h("button.lgchip", {type: "button", "aria-label": `${f.name}: change or stop following`, onclick: () => leaguePicker(follows, {...f, teams: f.sides}, sportsPage)}, badge(f), h("span", {}, f.name, f.teams.length ? h("span.sub", {}, f.teams.length > 2 ? plural(f.teams.length, "team") : f.teams.join(", "), f.rec ? "  ·  ● Recording every match" : "") : null))))
      : h("p.mut", {}, "Follow a league, or just your teams. Then only those show here, on now and coming up. Only you see it this way."),
    d?.leagues ? sportTips(follows) : null].flat(3) : null;
  const FIGHT = "Boxing and UFC", main = follows.length ? pick : pick.filter(e => !e.fight), fights = follows.length ? [] : pick.filter(e => e.fight);
  const quiet = follows.filter(f => !evs.some(e => e.mine.includes(f.name)));
  const days = new Map(); for (const e of main.filter(e => e.start > t)) { const k = day(e.start); if (!days.has(k)) days.set(k, []); days.get(k).push(e); }
  const onNowL = main.filter(e => e.start <= t);
  // fights: what's on now, then the next 7 days by day; the same fight shown again that day is one line with "N more showings"
  const fDays = new Map(); for (const e of fights.filter(e => e.start > t)) { const k = day(e.start); if (!fDays.has(k)) fDays.set(k, new Map()); const m = fDays.get(k), n = e.name.toLowerCase();
    if (m.has(n)) m.get(n).more++; else m.set(n, {e, more: 0}); }
  const fightPart = fights.length ? [h("h2", {id: "fights"}, "Boxing and UFC"),
    fights.some(e => e.start <= t) ? [h("h3", {}, "On now"), h("ul.lines.gap", {}, fights.filter(e => e.start <= t).map(e => line(e)))] : null,
    h("h3", {}, "Upcoming fights"), fDays.size ? [...fDays].map(([k, m]) => [h("h4", {}, k), h("ul.lines.gap", {}, [...m.values()].map(x => line(x.e, x.more)))]) : h("p.mut", {}, "No more fights in the TV guide this week.")] : null;
  const play = r => { const f = {id: -r.id}, it = {season: 0, ep: 0, files: [f]}; openPlayer({title: r.name, year: r.chname, kind: "film", items: [it]}, it, f, 0); };
  const tv = LIB.live ? [h("div.lgtitle", {}, h("h2", {}, "Live sport on TV"), d?.kinds && !follows.length ? h("button.quiet", {type: "button", onclick: () => sportChooser(d, sportsPage)}, "Choose sports") : null),
    !follows.length && kinds.length > 1 ? h("div.chips", {role: "group", "aria-label": "Which sport"}, ["", ...kinds].map(k => h("button.chip" + (k === sportKind ? ".on" : ""), {"aria-pressed": String(k === sportKind), onclick: () => { sportKind = k; sportsPage(); }}, k || "All"))) : null,
    evs.length || follows.length && d ? null : h("p.mut", {}, d ? d.off?.length ? "Nothing in the TV guide yet for the sports you've chosen." : "No live sport in the TV guide for the next week." : "The TV guide couldn't be read just now."),
    onNowL.length ? [h("h3", {}, "On now"), h("ul.lines.gap", {}, onNowL.map(e => line(e)))] : null,
    [...days].map(([k, l]) => { const seen = new Map();           // a replay shown again that day is one line, as in Boxing and UFC
      for (const e of l) { const n = e.name.toLowerCase() + "|" + e.sub.toLowerCase(), x = seen.get(n); if (x && e.fight && !e.live) x.more++; else seen.set(x ? n + e.start : n, {e, more: 0}); }
      return [h("h3", {}, k), h("ul.lines.gap", {}, [...seen.values()].map(x => line(x.e, x.more)))]; }),
    quiet.length ? h("p.mut.lgquiet", {}, `Nothing in the TV guide yet for ${quiet.map(f => f.teams.length ? f.teams.slice(0, 3).join(", ") + (f.teams.length > 3 ? ` and ${f.teams.length - 3} more` : "") : f.name).join("; ")}. The guide usually covers the next few days.`) : null,
    fightPart,
    !d?.folder && d?.recorded?.length ? [h("h2", {}, "Recorded from TV"), h("ul.lines", {}, d.recorded.map(r => h("li", {}, h("div", {}, h("b", {}, r.name), goesTag(r), h("div.sub", {}, `${r.kind}  ·  ${day(r.start)}  ·  ${r.chname}`)),
      h("div.acts", {}, h("button.main", {onclick: () => play(r)}, "Play"), r.mine || LIB.role === "admin" ? keepBtn(r, sportsPage) : null))))] : null].flat(3) : [];
  const top = sportFeature(d?.banner, book);
  const later = pick.length - onNowL.length - (follows.length ? 0 : fights.filter(e => e.start <= t).length), nowN = pick.length - later;
  const line2 = !d?.leagues && !follows.length ? "" : !follows.length ? "Pick your teams and leagues, and see when they're on." : pick.length ? [nowN ? `${nowN} on now` : null, later ? `${later} coming up` : null].filter(Boolean).join("  ·  ") : "Nothing in the TV guide for your teams just yet.";
  show(top, h("div.sporthead", {}, h("h1", {}, "My Sports. ", h("span", {}, "My Passion.")), line2 ? h("p", {}, line2) : null), h("div.sportpage", {}, mineH, d?.folder ? sportFolder(d.folder, play, sportsPage) : null, recTiles((d?.folder?.items || (d?.recorded || []).map(r => ({...r, title: r.name}))).filter(r => r.pic && (r.status || "done") === "done"), play), tv,
    all.length ? [LIB.live ? h("h2", {}, "My sport library") : null, h("div.grid", {}, all.map(x => tile(x)))] : LIB.live ? null : h("p.empty", {}, "No sport here yet. Sportarr puts what it gets in the sports folder.")));
}
// 0.74: like the menu people know from Plex: pinned things in their own order, the rest under More.
// 0.75: Organise menu lets every line be dragged into place, above or below More, and Done puts the menu back to normal
let organising = false;
function organise(on) { organising = on; sideMenu(); (on || innerWidth > 700 && !$("#navmore").hidden ? $("#navorg") : innerWidth > 700 ? $("#navmoreb") : $("#menudots"))?.focus({preventScroll: true}); }
function sideMenu() {
  const nav = $("#top nav"), m = LIB.menu; if (!nav || !m) return;
  const made = (id, make) => document.getElementById(id) || make();
  const more = made("navmore", () => h("div", {id: "navmore"})), dots = made("menudots", () => h("button", {id: "menudots", type: "button", "aria-label": "Organise menu", title: "Organise menu", onclick: () => organise(true)}, icon("dots")));
  const open = on => { more.hidden = !on; moreB.setAttribute("aria-expanded", String(on)); if (!organising) try { localStorage.setItem("tn-more", on ? "1" : ""); } catch {} };
  const moreB = made("navmoreb", () => h("button", {id: "navmoreb", type: "button", title: "More", onclick: () => open(more.hidden)}, icon("chev"), h("span", {}, "More")));
  for (const k of m.order) { const a = nav.querySelector(`[data-m="${k}"]`); if (!a) continue;
    const off = m.hidden.includes(k), row = a.closest(".navrow") || h("div.navrow", {}, h("button.navpin", {type: "button", onclick: () => menuPin(k)}), h("button.navgrip", {type: "button", "aria-label": `Move ${MENUNAMES[k]}: drag it, or use the up and down arrow keys`, title: "Drag to move", onkeydown: e => menuKey(e, k)}, icon("grip")));
    if (a.parentNode !== row) { row.prepend(a); a.draggable = false; a.addEventListener("click", e => { if (organising) e.preventDefault(); }); row.addEventListener("pointerdown", e => menuDrag(e, row, k)); }
    const pin = row.querySelector(".navpin"); pin.replaceChildren(icon(off ? "pin" : "unpin")); pin.title = off ? "Pin to the menu" : "Unpin"; pin.setAttribute("aria-label", `${pin.title}: ${MENUNAMES[k]}`); pin.hidden = k === "home";
    a.classList.toggle("off", off); (off ? more : nav).append(row); }
  const org = made("navorg", () => h("button", {id: "navorg", type: "button", onclick: () => organise(!organising)})), usual = made("navusual", () => h("button", {id: "navusual", type: "button", onclick: () => menuSave([], [])}, "Back to the usual order"));
  org.replaceChildren(...organising ? [h("span", {}, "Done")] : [icon("sort"), h("span", {}, "Organise menu")]); usual.hidden = !organising; more.append(org, usual);
  nav.classList.toggle("organise", organising); nav.append(moreB, more, dots); open(organising || !!localStorage.getItem("tn-more"));
}
// each row of the home page: its name, its icon, and what it is in a few words
const ROWINFO = {banner: ["Big banner", "video", "The newest films and shows, large, at the top"], continue: ["Continue watching", "play", "Carry on where you stopped"], recent: ["Recently watched channels", "live", "Back to a channel in one press"], season: ["Seasonal", "gift", "Films for the time of year, like Christmas, Valentine's and Halloween"],
  night: ["Movie night", "users", "The button to choose a film together"], because: ["Because you watched…", "heart", "More like what you finished last"], watchlist: ["Watchlist", "mark", "What you saved for later"], onnow: ["On now", "live", "What's on Live TV"], sport: ["My sports", "cup", "Games on now and coming up"],
  newfilms: ["Newest films", "film", "Just added"], newtv: ["Newest TV", "devices", "New shows and episodes"], soon: ["Coming soon", "cal", "Films and shows on their way"], rated: ["Highly rated films", "star", "The best scores in your library"], genres: ["A genre to try", "masks", "One kind of film, a different one each day"]};
const ROWNAMES = Object.fromEntries(Object.entries(ROWINFO).map(([k, v]) => [k, v[0]]));
const homeRowsOn = () => { const r = LIB.menu?.rows || {order: Object.keys(ROWNAMES), hidden: []}; return r.order.filter(k => !r.hidden.includes(k)); };
let homeSaving = Promise.resolve();
function homePart() {
  const on = h("ol.hrows", {"aria-label": "On your home page"}), off = h("ol.hrows.off", {"aria-label": "Switched off"}), offBox = h("div", {}, h("h3.dayhead", {}, "Switched off"), off), pic = h("div.hpic", {"aria-hidden": "true"}), said = h("p.sr", {role: "status"});
  const reset = sure("Back to the usual page", "Press again: everything on, usual order", () => save([], []));
  // shown at once and saved one after another, so quick presses can't overtake each other
  const save = (order, hidden, focus) => {
    LIB.menu.rows = order.length ? {order, hidden} : {order: Object.keys(ROWINFO), hidden: []}; draw(focus);
    homeSaving = homeSaving.then(() => api("account/home", {order, hidden})).catch(async e => { toast(e.message); try { await load(); } catch { return; } if (on.isConnected) draw(); });
  };
  // the rows that are on, in a new order; the ones that are off keep their place
  const keep = (seq, focus) => { const {order, hidden} = LIB.menu.rows; seq = [...seq]; save(order.map(k => hidden.includes(k) ? k : seq.shift()), hidden, focus); };
  const move = (k, d, by) => { const seq = homeRowsOn(), i = seq.indexOf(k), to = i + d; if (to < 0 || to >= seq.length) return; seq.splice(i, 1); seq.splice(to, 0, k); keep(seq, [k, by]); said.textContent = `${ROWNAMES[k]} is now number ${to + 1}.`; };
  const drag = (e, li) => {        // a mouse can take the whole line; a finger uses the grip, so the page still scrolls
    if (e.button || e.target.closest("button:not(.hgrip),input,.hsw") || e.pointerType !== "mouse" && !e.target.closest(".hgrip")) return;
    const from = e.clientY; let going = false;
    const go = x => { if (x.pointerId !== e.pointerId) return; if (!going) { if (Math.abs(x.clientY - from) < 5) return; going = true; li.classList.add("dragging"); }
      x.preventDefault(); if (x.clientY > innerHeight - 50) scrollBy(0, 14); else if (x.clientY < 50) scrollBy(0, -14);
      const next = [...on.children].filter(z => z !== li).find(z => { const b = z.getBoundingClientRect(); return x.clientY < b.top + b.height / 2; }) || null;
      if (li.nextElementSibling !== next) { on.insertBefore(li, next); paint([...on.children].map(z => z.dataset.k)); } };
    const end = x => { if (x.pointerId !== e.pointerId) return; removeEventListener("pointermove", go); removeEventListener("pointerup", end); removeEventListener("pointercancel", end); li.classList.remove("dragging"); if (going) x.type === "pointerup" ? keep([...on.children].map(z => z.dataset.k)) : draw(); };
    addEventListener("pointermove", go, {passive: false}); addEventListener("pointerup", end); addEventListener("pointercancel", end); if (e.pointerType === "mouse") e.preventDefault();
  };
  const line = (k, i, n) => { const [name, ic, what] = ROWINFO[k], shown = i >= 0, box = h("input", {type: "checkbox", "aria-label": "Show " + name}), tv = !LIB.live && ["recent", "onnow", "sport"].includes(k); box.checked = shown; box.dataset.by = "box";
    box.onchange = () => { const {order, hidden} = LIB.menu.rows; save(order, box.checked ? hidden.filter(x => x !== k) : [...hidden, k], [k, "box"]); said.textContent = name + (box.checked ? " is on your home page." : " is switched off."); };
    const arrow = (d, t, word) => h("button.quiet", {type: "button", "data-by": word, disabled: d < 0 ? i === 0 : i === n - 1, title: "Move " + word, "aria-label": `Move ${name} ${word}`, onclick: () => move(k, d, word)}, t);
    const li = h("li", {"data-k": k}, shown ? h("span.hgrip", {title: "Drag to move", "aria-hidden": "true"}, icon("grip")) : null, h("span.hic", {}, icon(ic)), h("div.hwhat", {}, h("b", {}, name), h("div.sub", {}, tv ? "Shows once Live TV is set up" : what)),
      shown ? h("span.moves", {}, arrow(-1, "↑", "up"), arrow(1, "↓", "down")) : null, h("label.tick.hsw", {}, box));
    if (shown) li.addEventListener("pointerdown", e => drag(e, li));
    return li; };
  // a small picture of the page, with this person's own posters. A row with nothing in it isn't on the real page either
  const all = k => LIB.titles.filter(t => t.kind === k).sort((a, b) => b.added - a.added), films = all("film"), shows = all("show"), img = src => { const x = h("img", {src, alt: "", loading: "lazy"}); x.addEventListener("error", () => x.remove()); return h("i", {}, x); };
  const posters = l => l.slice(0, 5).map(t => img(t.poster)), blank = (n = 5) => Array.from({length: n}, () => h("i")), rated = [...films].sort((a, b) => (b.rating || 0) - (a.rating || 0));
  const paint = seq => pic.replaceChildren(h("div.hptop", {}, h("i"), h("i"), h("i")), ...seq.map(k => {
    if (!LIB.live && ["recent", "onnow", "sport"].includes(k)) return null;
    if (k === "banner") { const t = films[0] || shows[0]; return h("div.hpban", {"data-k": k}, t ? img(`/api/art/${t.id}/fanart?small=1`) : null, h("span", {}, t ? t.title : ROWNAMES[k])); }
    if (k === "night") return h("div.hpnight", {"data-k": k}, h("span", {}, ROWNAMES[k]), h("em"));
    const cells = {newfilms: () => posters(films), newtv: () => posters(shows), watchlist: () => posters(LIB.watchlist.map(titleById).filter(Boolean)), rated: () => posters(rated)}[k]?.() || blank(), wide = ["continue", "recent", "onnow", "sport"].includes(k);
    return h("div.hprow" + (wide ? ".wide" : ""), {"data-k": k}, h("span", {}, ROWNAMES[k]), h("div", {}, cells.length ? cells : blank())); }).filter(Boolean));
  function draw(focus) {
    const {order, hidden} = LIB.menu.rows, seq = homeRowsOn(), rest = order.filter(k => hidden.includes(k));
    on.replaceChildren(...seq.map((k, i) => line(k, i, seq.length))); off.replaceChildren(...rest.map(k => line(k, -1)));
    offBox.hidden = !rest.length; reset.hidden = !rest.length && order.join() === Object.keys(ROWINFO).join(); paint(seq);
    if (focus) { const li = pic.parentNode?.parentNode?.querySelector(`.hrows [data-k=${focus[0]}]`); (li?.querySelector(`[data-by=${focus[1]}]:not(:disabled)`) || li?.querySelector("button:not(:disabled),input"))?.focus({preventScroll: true}); }
  }
  const view = h("div.hset", {}, h("div", {}, on, offBox, h("div.acts", {}, reset)), h("aside.hside", {}, h("h3.dayhead", {}, "How it looks"), pic, h("a.btn", {href: "#/"}, "Open your home page")));
  draw();
  return [h("h2", {}, "Home page"), h("p.mut", {}, "Drag the rows into the order you like, and switch off what you don't want. It's saved as you go, and only changes your own home page."), view, said];
}
async function menuSave(order, hidden) { try { LIB.menu = await api("account/menu", {order, hidden}); } catch (e) { toast(e.message); } sideMenu(); }
const menuRows = () => [...document.querySelectorAll("#top nav .navrow")].filter(x => !x.querySelector("a").hidden), rowKey = x => x.querySelector("a").dataset.m;
// saves the menu the way it's shown. Things that aren't there at the moment, like Live TV without a source, keep their place
function menuKeep() {
  const seq = menuRows().map(rowKey), here = new Set(seq), off = menuRows().filter(x => x.closest("#navmore")).map(rowKey);
  return menuSave(LIB.menu.order.map(k => here.has(k) ? seq.shift() : k), [...LIB.menu.hidden.filter(k => !here.has(k)), ...off]);
}
function menuPin(k) { const {order, hidden} = LIB.menu, off = hidden.includes(k); return menuSave(order, off ? hidden.filter(x => x !== k) : [...hidden, k]); }
async function menuKey(e, k) {
  const d = {ArrowUp: -1, ArrowDown: 1}[e.key]; if (!d) return; e.preventDefault();
  const row = e.currentTarget.parentNode, l = menuRows(), n = l[l.indexOf(row) + d]; if (!n || n.parentNode !== row.parentNode) return;       // the pin button goes between the two parts
  d < 0 ? n.before(row) : n.after(row); await menuKeep(); row.querySelector(".navgrip").focus({preventScroll: true});
}
// a mouse can take hold of the whole line; a finger uses the grip, so the page can still be scrolled
function menuDrag(e, row, k) {
  if (!organising || e.button || e.target.closest(".navpin") || e.pointerType !== "mouse" && !e.target.closest(".navgrip")) return;
  const more = $("#navmore"), moreB = $("#navmoreb"), org = $("#navorg"), box = row.getBoundingClientRect(), hold = e.clientY - box.top, from = e.clientY; let on = false, y = 0;
  const set = v => { y = v; row.style.transform = v ? `translateY(${v}px)` : ""; };
  const move = x => { if (x.pointerId !== e.pointerId) return; if (!on) { if (Math.abs(x.clientY - from) < 5) return; on = true; row.classList.add("dragging"); }
    x.preventDefault(); const m = moreB.getBoundingClientRect(), mid = x.clientY - hold + box.height / 2, low = k !== "home" && mid > m.top + m.height / 2, part = low ? more : row.closest("nav");
    const next = menuRows().filter(z => z !== row && !!z.closest("#navmore") === low).find(z => { const b = z.getBoundingClientRect(); return mid < b.top + b.height / 2; }) || (low ? org : moreB);
    if (row.nextElementSibling !== next || row.parentNode !== part) part.insertBefore(row, next);
    set(x.clientY - hold - (row.getBoundingClientRect().top - y)); };
  const end = x => { if (x.pointerId !== e.pointerId) return; removeEventListener("pointermove", move); removeEventListener("pointerup", end); removeEventListener("pointercancel", end); set(0); row.classList.remove("dragging"); if (on) x.type === "pointerup" ? menuKeep() : sideMenu(); };
  addEventListener("pointermove", move, {passive: false}); addEventListener("pointerup", end); addEventListener("pointercancel", end); if (e.pointerType === "mouse") e.preventDefault();
}
function accessFields(x, changed) {       // the choices shared by "invite" and an account: [elements, read(), set(x)]
  const tick = (k, name, ic, c) => { const i = h("input", {type: "checkbox", onchange: () => { sync(); changed?.(k, i); }}), t = h("span.dico", {}, icon(ic)); t.style.setProperty("--c", c); return [k, h("label.wtog", {}, t, h("span", {}, name), i), i]; };
  const libs = Object.entries(LIBNAMES).map(([k, n]) => tick(k, n, ...LIBICON[k])), live = tick("live", "Live TV", "live", "#ff8a7a"), rec = tick("record", "Record live TV", "video", "#ff8fc8");
  const sync = () => { rec[2].disabled = !live[2].checked; if (!live[2].checked) rec[2].checked = false; }, n = h("select", {onchange: () => changed?.("streams", n)}, [1, 2, 3, 4, 5, 6].map(i => h("option", {value: i}, i)));
  const set = y => { libs.forEach(l => l[2].checked = y.libs.includes(l[0])); live[2].checked = y.live; rec[2].checked = y.record; n.value = y.streams; sync(); }; set(x);
  return [[h("div.wtogs", {role: "group", "aria-label": "Can watch"}, [...libs, live, rec].map(l => l[1])), pickLine("devices", "#6cb4ff", "Screens at once", "How many things they can watch at the same time", n)],
    () => ({libs: libs.filter(l => l[2].checked).map(l => l[0]), live: live[2].checked, record: rec[2].checked, streams: +n.value}), set];
}
const access = x => [...(["movies", "movie4k", "tv", "tv4k"].every(l => x.libs.includes(l)) ? ["All films and TV", ...x.libs.filter(l => l === "sports").map(l => LIBNAMES[l])] : x.libs.map(l => LIBNAMES[l])), x.live ? "Live TV" : null, x.record ? "recording" : null].filter(Boolean).join(", ") || "Nothing yet";
// ---------- settings (admin) ----------
// ---------- Settings (admin: the server) and Account (you): a list of sections down the side, each made of cards ----------
const ICONS = {key: '<circle cx="8" cy="15" r="4.500"/><path d="m11.500 11.500 8-8M16 7l3 3"/>', mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m4 7 8 6 8-6"/>', phone: '<rect x="7" y="3" width="10" height="18" rx="2"/><path d="M11 18h2"/>', cast: '<path d="M3 9V6a1.500 1.500 0 0 1 1.500-1.500h15A1.500 1.500 0 0 1 21 6v12a1.500 1.500 0 0 1-1.500 1.500H14M3 19.500h.01M3 16a3.500 3.500 0 0 1 3.500 3.500M3 12.500a7 7 0 0 1 7 7"/>', pen: '<path d="M5 19l1-4L16 5l3 3L9 18z"/>', ok: '<path d="m5 12.500 4.500 4.500L19 7.500"/>', warn: '<path d="M12 4 2.500 20h19zM12 10v4.500M12 17.500h.01"/>', gift: '<rect x="4" y="11" width="16" height="9" rx="1"/><path d="M3 7.5h18V11H3zM12 7.5V20M12 7.5c-5 0-5-4.500-2.500-4.500S12 7.500 12 7.500s0-4.500 2.500-4.500S17 7.500 12 7.500"/>', heart: '<path d="M12 20s-8-4.800-8-10.500A4.500 4.500 0 0 1 12 7a4.500 4.500 0 0 1 8 2.500C20 15.200 12 20 12 20z"/>', mark: '<path d="M6 4h12v16l-6-4-6 4z"/>',
  cup: '<path d="M7 4h10v5a5 5 0 0 1-10 0zM7 6H4a3 3 0 0 0 3.500 4M17 6h3a3 3 0 0 1-3.500 4M12 14v3M8 20h8M9.500 20l.5-3h4l.5 3"/>', film: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 4v16M16 4v16M3 9h5M3 15h5M16 9h5M16 15h5"/>', cal: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M8 3v4M16 3v4"/>',
  star: '<path d="m12 4 2.500 5.200 5.700.8-4.100 4 1 5.600L12 16.900l-5.100 2.700 1-5.600-4.100-4 5.700-.8z"/>', masks: '<circle cx="12" cy="12" r="9"/><path d="M8 14a4.500 4.500 0 0 0 8 0M9 9.500h.01M15 9.500h.01"/>', plus: '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>', chev: '<path d="m9 6 6 6-6 6"/>', sort: '<path d="M8 5v14M4.500 8.500 8 5l3.500 3.500M16 19V5M12.500 15.500 16 19l3.500-3.500"/>', grip: '<path d="M5 9h14M5 15h14"/>',
  pin: '<path d="M9 4h6l-1 6 3 3H7l3-3zM12 13v7"/>', unpin: '<path d="M9 4h6l-1 6 3 3H7l3-3zM12 13v7M4 4l16 16"/>', dots: '<circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/>', dash: '<rect x="3" y="3" width="8" height="8" rx="1.5"/><rect x="13" y="3" width="8" height="5" rx="1.5"/><rect x="13" y="10" width="8" height="11" rx="1.5"/><rect x="3" y="13" width="8" height="8" rx="1.5"/>',
  libs: '<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="m16 5 4 1-3.5 14-4-1z"/>', video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="m16 10 5-3v10l-5-3"/>',
  audio: '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>', conv: '<path d="M4 8h14l-3-3M20 16H6l3 3"/>',
  live: '<circle cx="12" cy="12" r="2"/><path d="M8 16a5.7 5.7 0 0 1 0-8M16 8a5.7 5.7 0 0 1 0 8M5 19a10 10 0 0 1 0-14M19 5a10 10 0 0 1 0 14"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14a5 5 0 0 1 5.5 5"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>', plex: '<path d="M7 4h4.5l6 8-6 8H7l6-8z"/>',
  backup: '<path d="M12 4v11M7 10l5 5 5-5"/><path d="M4 17v3h16v-3"/>', me: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  play: '<circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4z"/>', menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  devices: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>', lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  about: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>', link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>', health: '<path d="M3 12h4l2-5 4 10 2-5h6"/>', flag: '<path d="M5 21V4M5 4h12l-2.5 4.5L17 13H5"/>',
  cc: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 14.5h4M14 14.5h3M7 10.5h2M12 10.5h5"/>',
  paint: '<path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.5-.8 1.5-1.5 0-1.2-1-1.5-1-2.5s.8-1.5 1.8-1.5H17a4 4 0 0 0 4-4c0-4.7-4-8.5-9-8.5z"/><path d="M7.5 11.5h.01M10 7.5h.01M15 7.5h.01"/>'};
// each menu square's colour
const TINT = {profile: "#ff8a7a", profiles: "#a594ff", appearance: "#f0a63a", playback: "#3fd0b6", home: "#6cb4ff", menu: "#ff8fc8", devices: "#7bd88f", security: "#ffd27a", connection: "#7bd88f", about: "#a3adbb",
  dashboard: "#6cb4ff", libraries: "#f0a63a", video: "#ff8fc8", audio: "#3fd0b6", transcoding: "#a594ff", live: "#ff8a7a", users: "#a594ff", connected: "#3fd0b6", remote: "#6cb4ff", plex: "#ffd27a",
  activity: "#3fd0b6", health: "#7bd88f", reports: "#ff8a7a", subtitles: "#6cb4ff", connections: "#7bd88f", requests: "#f0a63a", backups: "#3fd0b6"};
const icon = name => { const e = document.createElementNS("http://www.w3.org/2000/svg", "svg"); e.setAttribute("viewBox", "0 0 24 24"); e.setAttribute("aria-hidden", "true"); e.innerHTML = ICONS[name] || ""; return e; };
const isMain = () => !LIB.profile || LIB.profile.main;
const SETTINGS = {dashboard: {name: "Dashboard", icon: "dash", make: setDashboard}, libraries: {name: "Libraries", icon: "libs", make: setLibraries},
  connections: {name: "Connections", icon: "link", make: setConnections}, video: {name: "Video", icon: "video", make: setVideo}, audio: {name: "Audio", icon: "audio", make: setAudio}, transcoding: {name: "Transcoding", icon: "conv", make: setConvert},
  live: {name: "Live TV & DVR", icon: "live", make: setLive}, users: {name: "Users & sharing", icon: "users", make: setPeople}, connected: {name: "Connected Devices", icon: "devices", make: setConnected}, remote: {name: "Anywhere Access", icon: "globe", make: setNetwork},
  requests: {name: "Requests", icon: "plus", make: setRequests, when: () => LIB.asks}, activity: {name: "Activity", icon: "play", make: setActivity}, reports: {name: "Reports", icon: "flag", make: setReports},
  recovery: {name: "Recovery", icon: "key", make: setRecovery}, backups: {name: "Backups", icon: "backup", make: setBackups}};
const ACCOUNT = {profile: {name: "Profile", icon: "me", make: accProfile}, profiles: {name: "Who's watching", icon: "users", make: () => profilesPart(), when: isMain},
  appearance: {name: "Appearance", icon: "paint", make: accLook}, playback: {name: "Playback", icon: "play", make: accPlayback}, plex: {name: "Import from Plex", icon: "plex", make: accPlex, when: () => LIB.plex}, home: {name: "Home page", icon: "dash", make: () => homePart()},
  devices: {name: "Devices", icon: "devices", make: accDevices}, security: {name: "Password", icon: "lock", make: accPassword, when: isMain}, connection: {name: "Connection", icon: "health", make: accConnection}, about: {name: "About", icon: "about", make: accAbout}};
const PAGES = {settings: ["Settings", SETTINGS], account: ["Account", ACCOUNT]};
let setTimer;
// 0.76: Settings has the whole window, like Plex (what was there goes at once, so neither is ever seen beside the other's menu): its own menu takes the main one's place, and Back goes to where you were
let beforeSet = "#/";
function settingsWindow(a) { const on = a === "settings" || a === "account"; const c = document.documentElement.classList; if (c.contains("inset") !== on) { c.toggle("inset", on); page.replaceChildren(); } if (!on) beforeSet = location.hash || "#/"; }
const settingsPage = (tab, quiet, opened) => sectionPage("settings", tab, quiet, opened);
const accountPage = (tab, code) => sectionPage("account", tab, false, null, code);
// each h2 starts a card, so every section is laid out the same way without each one doing it
function cards(kids) {
  const out = []; let cur = null;
  for (const k of kids) { if (k.classList?.contains("free")) { out.push(k); cur = null; continue; } if (k.tagName === "H2" || !cur) { cur = h("section.card"); out.push(cur); } cur.append(k); }
  return out;
}
// 0.71: the technical settings stay out of sight until this admin asks for them. changed: something hidden isn't as it came
async function setAdvanced(on) { try { await api("account/advanced", {on}); LIB.menu.advanced = on; toast(on ? "Advanced settings are showing." : "Advanced settings are hidden."); route(); } catch (e) { toast(e.message); } }
const advanced = (names, changed, kids) => LIB.menu.advanced ? kids : [h("div.free.advmore", {}, h("div", {}, h("b", {}, "Advanced settings are hidden here"), h("div.sub", {}, names + "."), changed ? h("div.warn", {}, "Some of these have been changed from normal.") : null), h("button", {type: "button", onclick: () => setAdvanced(true)}, "Show them"))];
// 0.76: finding a setting by name: [where it is, its heading there, other words for it, only under Advanced]
const FIND = [["account/profile", "Profile", "name picture photo avatar"], ["account/profiles", "Who's watching", "profiles children kids pin age limit bedtime screen time"], ["account/appearance", "Appearance", "theme dark light colour text size posters logo icons menu calm"],
  ["account/playback", "Languages", "subtitles audio language sound"], ["account/playback", "Trailers", "previews video"], ["account/plex", "Import from Plex", "watch history"], ["account/home", "Home page", "rows order shelves"],
  ["account/devices", "Sign in a TV", "television code apple tv"], ["account/devices", "Phones and browsers", "sign out sessions"], ["account/devices", "Put it on your home screen", "install app phone"], ["account/security", "Change password", "login"], ["account/security", "Change username", "login name rename"], ["account/security", "Email address", "forgotten password reset"], ["account/security", "Two-step sign-in", "2fa code authenticator security"],
  ["account/connection", "This device", "speed test connection wifi internet slow buffering stops starts live tv provider"],
  ["account/about", "What's new", "version update news"], ["account/about", "Film and TV information", "credits tmdb licence"],
  ["settings/dashboard", "Watching now", "who is streaming stop"], ["settings/dashboard", "Recent problems", "errors log"], ["settings/dashboard", "Library Doctor", "health score results"], ["settings/dashboard", "Your server", "storage space free disk processor graphics card temperature"], ["settings/dashboard", "Your library", "how many films shows size"],
  ["settings/libraries", "Libraries", "hide rename films tv 4k folders"], ["settings/libraries", "Scan", "refresh new files update"], ["settings/libraries", "Preview pictures and Skip Intro", "thumbnails credits next episode"], ["settings/libraries", "Posters and descriptions", "artwork metadata"],
  ["settings/connections/arrs", "Radarr & Sonarr", "api key downloads arr"], ["settings/connections/bazarr", "Bazarr", "subtitles api key"], ["settings/connections/tmdb", "TMDB", "api key posters descriptions discover people metadata"], ["settings/connections/sportsdb", "TheSportsDB", "football team logos league badges fixtures api key"],
  ["settings/connections/sportarr", "Sportarr", "leagues sport api key"], ["settings/connections/ldoctor", "Library Doctor's results", "pairing code pair connect"], ["settings/connections/gotify", "Gotify", "alerts notifications phone messages"], ["settings/recovery", "Email account", "forgotten password reset username smtp gmail icloud mail"], ["settings/recovery", "Who can get a link", "forgotten password reset email address people"], ["settings/recovery", "Locked out yourself?", "rescue command terminal admin password"],
  ["settings/requests", "Requests", "approve decline ask discover"], ["settings/requests", "Who can request", "permission limit weekly"],
  ["settings/video", "Picture quality", "4k 1080p resolution"], ["settings/video", "What each device gets", "tv phone chromecast quality"], ["settings/transcoding", "Pack for a trip", "download offline storage"], ["settings/audio", "Surround sound", "5.1 stereo dolby"], ["settings/audio", "Languages for new people", "subtitles default"],
  ["settings/transcoding", "Converting now", "transcode"], ["settings/transcoding", "Picture", "bright colours hdr"], ["settings/transcoding", "Speed and limits", "graphics card gpu nvidia processor how many", 1], ["settings/transcoding", "Check it works", "speed test gpu", 1],
  ["settings/live", "Sources", "iptv playlist m3u xtream provider"], ["settings/live", "Guides", "epg xmltv tv guide free country"], ["settings/live", "Channels", "numbers order hide sky q"], ["settings/live", "Recording", "dvr early late keep"], ["settings/live", "Sport", "leagues"],
  ["settings/users", "Accounts", "people password access libraries delete"], ["settings/users", "Invite someone", "family new account link"], ["settings/users", "Watch history from Plex", "sync catch up"], ["settings/connected", "Connected Devices", "sign out rename tv phone"],
  ["settings/remote", "Anywhere Access", "remote outside away internet port"], ["settings/remote", "Limits", "upload broadband speed"], ["settings/remote", "Address in invites", "url link", 1], ["settings/remote", "Connection test", "ping", 1],
  ["settings/activity", "The last 30 days", "statistics"], ["settings/activity", "History", "played watched who"], ["settings/reports", "Problems people reported", "issue broken file"], ["settings/reports", "Library health", "missing duplicates"], ["settings/backups", "Backups", "restore download nightly"]];
let foundAt = "";
function setFind() {
  const box = h("input", {type: "search", placeholder: "Find a setting", "aria-label": "Find a setting", autocomplete: "off", maxlength: 60}), out = h("div.setfound", {role: "status"});
  const pages = Object.fromEntries(Object.entries(PAGES).map(([kd, [, m]]) => [kd, m])), may = p => { const [kd, k] = p.split("/"), x = pages[kd][k]; return x && (kd === "account" || LIB.role === "admin") && (!x.when || x.when()); };
  const go = () => { const w = box.value.toLowerCase().split(/\s+/).filter(Boolean); out.parentNode.classList.toggle("finding", !!w.length); if (!w.length) return out.replaceChildren();
    const hit = FIND.filter(([p, name, words]) => may(p) && (LIB.plex || !name.includes("Plex")) && w.every(x => (" " + name + " " + words + " " + pages[p.split("/")[0]][p.split("/")[1]].name).toLowerCase().replace(/[^a-z0-9.]+/g, " ").includes(" " + x.replace(/[^a-z0-9.]+/g, " ").trim()))).slice(0, 8);
    out.replaceChildren(...(hit.length ? hit.map(([p, name, , adv]) => h("a", {href: "#/" + p, onclick: () => { foundAt = name; if (adv) LIB.menu.advanced = true; if (location.hash === "#/" + p) route(); }}, h("b", {}, name), h("span.sub", {}, pages[p.split("/")[0]][p.split("/")[1]].name))) : [h("p.mut", {}, "No setting with that name.")])); };
  box.addEventListener("input", go); box.addEventListener("keydown", e => { if (e.key === "Enter") out.querySelector("a")?.click(); if (e.key === "Escape" && box.value) { box.value = ""; go(); } });
  return h("div.setsearch", {role: "search"}, box, out);
}
function setFound() {
  const name = foundAt; foundAt = ""; if (!name) return;
  const e = [...document.querySelectorAll(".setbody h2,.setbody h3,.setbody summary b")].find(x => x.textContent.trim().startsWith(name)); if (!e) return;
  e.closest("details:not([open])")?.setAttribute("open", ""); e.scrollIntoView({block: "center"}); const c = e.closest(".card,.person") || e; c.classList.add("foundit"); setTimeout(() => c.classList.remove("foundit"), 2500);
}
// the dashboard's own refresh leaves the page alone while something on it is open or being filled in
const settingsBusy = () => !!document.querySelector(".setbody [data-sure], .setbody details.person[open]") || !!$(".setbody")?.contains(document.activeElement);
async function sectionPage(kind, tab, quiet, opened, code) {
  clearTimeout(setTimer);
  const [title, map] = PAGES[kind], list = Object.entries(map).filter(([, x]) => !x.when || x.when());
  if (kind === "settings" && CONN[tab] && !SETTINGS[tab]) { history.replaceState(history.state, "", "#/settings/connections/" + tab); tab = "connections"; }           // these had pages of their own before 0.76
  if (tab === "connections" && !quiet) connOpen = location.hash.split("/")[3] || "";
  if (kind === "settings" && tab === "plex") tab = "users";                                    // and this one before 0.70.2
  if (kind === "settings" && ["health", "subtitles"].includes(tab)) tab = "reports";            // and these before 0.70.1
  if (!list.some(([k]) => k === tab)) tab = list[0][0];
  const at = location.hash, here = () => location.hash === at && LIB && !P;
  const again = name => here() && sectionPage(kind, tab, true, name);
  const act = async (path, body, msg) => { try { await api(path, body); if (msg) toast(msg); } catch (e) { toast(e.message); } again(); };
  let body;
  try { body = await map[tab].make({act, again, opened, code, quiet}); } catch (e) { if (!here()) return; body = [h("p.empty", {}, e.message)]; }
  if (!here()) return;
  const old = $(".setbody"), leave = quiet === "auto" && settingsBusy(), all = [body].flat(5).filter(Boolean), first = all[0]?.matches?.(".lookhead") ? all[0].firstChild : all[0];
  if (first?.tagName === "H2" && first.textContent.trim() === map[tab].name) first === all[0] ? all.shift() : first.remove();          // the page's own title says it already
  const kids = cards(all);
  if (leave) ; else if (quiet && old) old.replaceChildren(h("h1.settitle", {}, map[tab].name), ...kids);
  else {
    const link = (kd, k, x) => { const t = h("span.tile", {}, icon(x.icon)); t.style.setProperty("--c", TINT[k] || "#a3adbb");
      return h("a", {href: `#/${kd}/${k}`, "aria-current": kd === kind && k === tab ? "page" : null}, t, h("span", {}, x.name)); };
    const who = LIB.role === "admin" ? h("div.setwho", {role: "group", "aria-label": "Which settings"}, [["account", "You"], ["settings", "Server"]].map(([kd, name]) => h("a", {href: `#/${kd}`, "aria-current": kd === kind ? "true" : null}, name))) : null;
    const groups = [kind].map(kd =>
      [Object.entries(PAGES[kd][1]).filter(([k, x]) => (!x.when || x.when()) && (!x.adv || LIB.menu.advanced || kd === kind && k === tab)).map(([k, x]) => link(kd, k, x)),
        kd === "settings" ? h("button.advnav", {type: "button", "aria-pressed": String(!!LIB.menu.advanced), onclick: () => setAdvanced(!LIB.menu.advanced)}, h("span.tile", {}, icon("conv")), h("span", {}, LIB.menu.advanced ? "Hide advanced settings" : "Show advanced settings")) : null]);
    const was = $(".setside")?.scrollTop || 0;
    show(h("div.settings", {}, h("div.setside", {}, h("a.setback", {href: beforeSet}, h("span", {"aria-hidden": "true"}, "‹"), "Back to Tellynest"), h("h1", {}, "Settings"), who, setFind(), h("nav.setnav", {"aria-label": "Settings"}, groups.flat(2).filter(Boolean))), h("div.setbody", {}, h("h1.settitle", {}, map[tab].name), kids)));
    $(".setside").scrollTop = was;
  }
  if (!quiet) { const n = $(".setnav"), a = n.querySelector("[aria-current]"); if (a) n.scrollLeft = a.offsetLeft - n.offsetLeft - (n.clientWidth - a.offsetWidth) / 2; }
  if (!quiet) { if (connOpen && tab === "connections") $(`[data-conn="${connOpen}"]`)?.scrollIntoView({block: "center"}); setFound(); }
  if (kind === "settings" && tab === "dashboard") { const next = () => { if (!here()) return; if (document.hidden || settingsBusy()) setTimer = setTimeout(next, 5000); else sectionPage(kind, tab, "auto"); }; setTimer = setTimeout(next, 5000); }
}

// ---- Account sections ----
function accLook({again}) {
  const l = look(), pick = (k, v) => async () => { if (await saveLook({[k]: v})) again(); };
  const seg = (k, list, label) => h("div.seg", {role: "group", "aria-label": label}, list.map(([v, n]) => h("button", {type: "button", "aria-pressed": String(l[k] === v), onclick: pick(k, v)}, n)));
  const card = (title, about, ...kids) => h("section.card", {}, h("h2", {}, title), h("p.mut", {}, about), ...kids);
  const mini = (bg, bar) => { const m = h("span.mini", {}, h("i"), h("b")); m.style.background = bg; m.lastChild.style.background = bar; return m; };
  const themes = h("div.themes", {role: "group", "aria-label": "Theme"}, [["dark", "Dark", "#11151c", "#222a36"], ["light", "Light", "#f7f4ee", "#ffffff"], ["black", "Black", "#000", "#16191f"]].map(([v, n, bg, bar]) =>
    h("button", {type: "button", "aria-pressed": String(l.theme === v), onclick: pick("theme", v)}, mini(bg, bar), n)));
  const swatches = h("div.swatches", {role: "group", "aria-label": "Accent colour"}, [["#f0a63a", "Amber"], ["#a594ff", "Violet"], ["#3fd0b6", "Teal"], ["#ff8a7a", "Coral"], ["#6cb4ff", "Sky"], ["#ff8fc8", "Pink"]].map(([v, n]) => {
    const dot = h("span"); dot.style.background = v; return h("button", {type: "button", "aria-label": n, title: n, "aria-pressed": String(l.accent === v), onclick: pick("accent", v)}, dot); }));
  const sw = (k, name, about) => { const i = h("input", {type: "checkbox", "aria-label": name}); i.checked = !!l[k]; i.onchange = () => saveLook({[k]: i.checked}).then(ok => { if (!ok) i.checked = !i.checked; });
    return h("div.switchrow", {}, h("div", {}, h("b", {}, name), h("small", {}, about)), i); };
  return [h("div.free.lookhead", {}, h("h2", {}, "Appearance"), h("p.mut", {}, "Make Tellynest look the way you like. It saves as you go, for this profile on every web browser.")),
    h("div.looks.free", {},
      card("Theme", "Dark suits the sofa at night.", themes),
      card("Accent colour", "Colours the Play button, progress bars and this menu.", swatches),
      card("Poster size", "How many films fit across the screen.", seg("posters", [["small", "Small"], ["medium", "Medium"], ["large", "Large"]], "Poster size")),
      card("Text size", "Bigger reads better from across the room.", seg("text", [["normal", "Normal"], ["large", "Large"], ["xlarge", "Extra large"]], "Text size")),
      card("Subtitle look", "How subtitles sit over the picture in this browser.", h("div.subdemo", {"aria-hidden": "true"}, h("span", {}, "I'll be back before the credits.")),
        seg("subs", [["box", "Box"], ["shadow", "Shadow"], ["plain", "Plain"]], "Subtitle look")),
      h("section.card", {}, h("h2", {}, "Extras"), sw("calm", "Calm screen", "Fewer moving parts, same shows. The home banner stops turning."),
        sw("icons", "Coloured menu icons", "Turn off for a plainer settings menu."), sw("ratings", "Ratings on posters", "The small star score in the corner."))),
    h("div.savebar.free", {}, h("button", {type: "button", onclick: async () => { if (await saveLook(LOOK0)) { toast("Back to the usual look."); again(); } }}, "Reset to defaults"),
      h("span.saved", {}, "Saved for this profile"))];
}

function accProfile() {
  const can = [LIB.titles.some(t => t.kind === "film") ? ["film", "#f0a63a", "Films"] : null, LIB.titles.some(t => t.kind === "show") ? ["devices", "#6cb4ff", "TV shows"] : null, LIB.live ? ["live", "#ff8a7a", "Live TV"] : null, LIB.record ? ["video", "#ff8fc8", "Recording"] : null].filter(Boolean);
  return [...picturePart(), h("h2", {}, "What you can watch"), can.length ? h("div.wtogs", {}, can.map(([ic, c, n]) => h("div.wtog.still", {}, tintIcon(ic, c), h("span", {}, n)))) : h("p.mut", {}, "Nothing yet. Ask an admin."),
    kidsOnly() ? h("p.sub", {}, `This profile only shows films and shows rated up to ${AGE[LIB.profile.limit]}.`) : null,
    h("h2", {}, "This device"), LIB.profile?.others || !isMain() ? pickLine("users", "#a594ff", "Switch profile", "Someone else is watching", h("button.btn", {type: "button", onclick: () => whoPage()}, "Switch")) : null, pickLine("lock", "#ff8a7a", "Sign out", `You're signed in as ${LIB.user}`, h("button.btn", {type: "button", onclick: signOut}, "Sign out"))];
}
// 0.70.2: each person decides about their own Plex history. Which Plex user they are is up to an admin, so nobody can take someone else's
async function accPlex({again, act}) {
  const p = await api("account/plex"), head = [h("h2", {}, "Import from Plex"), h("p.mut", {}, "Brings over what you've watched in Plex, so it's ticked off here too and you can carry on where you stopped. Plex isn't changed, and nothing you watched here is undone.")];
  if (!p.ready) return [...head, h("p.empty", {}, "Plex isn't connected to this server.")];
  const out = [...head];
  if (p.pick) {
    const s = h("select", {"aria-label": "Who you are in Plex"}, h("option", {value: ""}, "Not linked"), p.pick.map(x => h("option", {value: x.id, selected: x.id === p.plex}, x.name)));
    s.onchange = async () => { s.disabled = true; try { const r = await api("settings/plex/link", {username: p.me, plex_user: s.value === "" ? null : +s.value}); toast(s.value === "" ? "No longer follows Plex." : r.added ? `Linked: ${plural(r.added, "change")} brought over.` : "Linked."); await load(); } catch (e) { toast(e.message); } again(); };
    out.push(pickLine("me", "#a594ff", "Who you are in Plex", "Their history comes over straight away", s));
  } else if (!p.linked) return [...out, p.owner ? h("p.mut", {}, "You can choose your Plex user when you're at home.") : p.asked
    ? [h("p", {}, `You asked ${ago(p.asked)}. Your history comes over as soon as it's been set up, and the bell tells you.`), h("div.acts", {}, h("button.quiet", {type: "button", onclick: () => act("account/plex", {what: "ask", on: false}, "Cancelled.")}, "Cancel"))]
    : [h("p.mut", {}, "Whoever looks after this server chooses which Plex user you are. You only need to ask once."), h("div.acts", {}, h("button.main", {type: "button", onclick: () => act("account/plex", {what: "ask"}, "Asked. You'll get a message in your bell.")}, "Ask for my Plex history"))]];
  if (!p.linked) return out;
  const on = h("input", {type: "checkbox"}); on.checked = p.nightly;
  on.onchange = async () => { try { await api("account/plex", {what: "nightly", on: on.checked}); toast(on.checked ? "It'll catch up every night." : "It won't catch up by itself any more."); } catch (e) { on.checked = !on.checked; toast(e.message); } };
  const bring = h("button.btn", {type: "button", onclick: async () => { bring.disabled = true; bring.textContent = "Working…"; try { const r = await api("account/plex", {}); toast(r.added ? `${plural(r.added, "change")} brought over.` : "Already up to date."); await load(); } catch (e) { toast(e.message); } again(); }}, "Bring over now");
  return [...out, p.pick ? null : h("p", {}, `You're ${p.linked} in Plex.`), pickLine("cal", "#6cb4ff", "Catch up every night", p.server ? "New things you watch in Plex are ticked off here too" : "Switched off for the whole server at the moment", on),
    pickLine("conv", "#ffd27a", "Bring it over now", p.at ? `Last caught up ${ago(p.at)}` : "Not caught up yet", bring)];
}
async function accPlayback({again}) {
  const tr = optRow("Trailers before films", ["Like at the cinema: trailers for films that aren't out yet, of the same kind as the one you're about to watch. If there's nothing that matches, the film just starts.", "They only play when you start a film from the beginning, and Skip to the film is always there."],
    () => LIB.menu.trailers || 0, async v => { try { await api("account/trailers", {trailers: v}); LIB.menu.trailers = v; toast("Saved."); } catch (e) { toast(e.message); } }, [[0, "None", "Films start straight away."], [1, "One", "One trailer first."], [2, "Two", "Two trailers first."]]);
  return [...languagesPart(), h("h2", {}, "Trailers"), tr];
}
async function accDevices({act, code}) {
  const list = isMain() && LIB.role !== "admin", mine = list ? await api("account/devices").catch(() => []) : [];      // an admin has all of them on Connected Devices
  return [...tvPart(code), list ? [h("h2", {}, "Phones and browsers"), h("p.mut", {}, "Signed in to your account, on any of your profiles. Sign out anything you don't recognise."),
    h("ul.libcards", {}, mine.filter(x => !x.tv).map(x => h("li.libcard", {}, tintIcon("phone", "#7bd88f"), h("div.lwhat", {}, h("b", {}, x.name), h("div.sub", {}, `${x.profile}, last used ${ago(x.used)}`)), x.this ? h("span.state", {}, "This one") : h("div.acts", {}, sure("Sign out", "Press again to sign it out", () => act(`account/devices/${x.id}/remove`, {}, x.name + " was signed out."))))))] : null,
    ...phoneHelp()];
}
async function accPassword({again}) {
  const cur = secret("current-password"), p = secret("new-password"), p2 = secret("new-password");
  return [h("h2", {}, "Change password"), h("p.mut", {}, "Changing it signs out your other devices and TVs, on every profile."), form([h("input", {type: "text", autocomplete: "username", value: LIB.user, hidden: true}), field("Current password", cur), field("New password (10 or more characters)", p), field("New password again", p2)], "Change password", async () => {
    if (p.value !== p2.value) throw new Error("The two new passwords don't match.");
    await api("account/password", {current: cur.value, new: p.value}); cur.value = p.value = p2.value = ""; toast("Password changed. Your other devices and TVs have been signed out."); again();
  }), usernamePart(again), await emailPart(again), await twoStepPart(again)];
}
// everything of the account's moves to the new name
function usernamePart(again) {
  const name = h("input", {autocomplete: "off", autocapitalize: "none", spellcheck: "false", required: true, minlength: 3, maxlength: 40, placeholder: "For example, bob"}), cur = secret("current-password");
  return [h("h2", {}, "Change username"), h("p.mut", {}, "It's ", h("b", {}, LIB.user), " now. Next time, sign in with the new one or your email address. What you've watched, your lists and your devices all stay."),
    form([h("input", {type: "text", autocomplete: "username", value: LIB.user, hidden: true}), field("New username", name), field("Your password", cur)], "Change username", async () => {
      const was = tourKey(), r = await api("account/username", {current: cur.value, new: name.value.trim()}), seen = localStorage[was];
      await load(); if (seen != null) localStorage[tourKey()] = seen; toast(`You're ${r.username} now.`); again(); })];
}
// where a forgotten password goes. It takes the password to change it, as whoever gets that email can choose a new one
async function emailPart(again) {
  const d = await api("account/email"), mail = h("input", {type: "email", autocomplete: "email", maxlength: 200, value: d.email, placeholder: "you@example.com"}), cur = secret("current-password");
  return [h("h2", {}, "Email address"), h("p.mut", {}, "You can sign in with this as well as your username. If you forget your password, a link for a new one is sent here." + (d.on ? "" : LIB.role === "admin" ? " Email isn't set up yet: do that in Settings, Recovery." : " The person who runs this Tellynest hasn't switched email on yet, but you can add yours now.")),
    form([h("input", {type: "text", autocomplete: "username", value: LIB.user, hidden: true}), field("Email address", mail), field("Your password", cur)], "Save", async () => { const r = await api("account/email", {current: cur.value, email: mail.value.trim()}); toast(r.email ? "Email address saved." : "Email address removed."); again(); })];
}
// two-step sign-in: a code from an authenticator app as well as the password, only when signing in away from home
async function twoStepPart(again) {
  const d = await api("account/twostep"), cur = secret("current-password"), hideUser = h("input", {type: "text", autocomplete: "username", value: LIB.user, hidden: true});
  const head = [h("h2", {}, "Two-step sign-in"), h("p.mut", {}, `When you sign in away from home${d.away ? " (" + d.away.replace(/^https?:\/\//, "") + ")" : ""}, Tellynest also asks for a code from an authenticator app on your phone, like Google Authenticator, Microsoft Authenticator or the iPhone's Passwords app. It's never asked for at home, and devices already signed in stay signed in.`)];
  head.splice(1, 0, pageTop(d.on ? "" : "wants", d.on ? "ok" : "lock", d.on ? "It's on" : "It's off", d.on ? `${plural(d.codes_left, "backup code")} left.` : "Turn it on if you watch away from home."));
  if (d.on) return [...head,
    form([hideUser, field("Your password, to turn it off", cur)], "Turn off", async () => { await api("account/twostep", {current: cur.value, on: false}); toast("Two-step sign-in is off."); again(); })];
  const box = h("div");
  const step1 = form([hideUser, field("Your password", cur)], "Set up", async () => {
    const s = await api("account/twostep", {current: cur.value, on: true}), code = h("input", {inputmode: "numeric", autocomplete: "one-time-code", maxlength: 8, required: true});
    const code2 = s.qr ? new DOMParser().parseFromString(s.qr, "image/svg+xml").documentElement : null;
    box.replaceChildren(h("ol.steps", {}, code2 ? h("li", {}, "Scan this with your authenticator app (Google Authenticator, Microsoft Authenticator, 1Password…):", h("div.qrbox", {}, code2)) : null,
      h("li", {}, "Or add an account in the app by hand. On this phone you can ", h("a", {href: s.link}, "open it in the app"), "."),
      h("li", {}, "Or type this setup key into it: ", h("code.setupkey", {}, s.secret.match(/.{1,4}/g).join(" ")), " (time-based)."),
      h("li", {}, "Type the 6-digit code it shows:")),
      form([field("Code", code)], "Turn on", async () => {
        const r = await api("account/twostep", {current: cur.value, on: true, secret: s.secret, code: code.value.trim()});
        box.replaceChildren(h("p", {}, h("b", {}, "Two-step sign-in is on.")), h("p.mut", {}, "Keep these backup codes somewhere safe, like on paper. Each one works once, in place of a code from the app, if your phone is lost. You won't see them again."),
          h("ul.backupcodes", {}, r.codes.map(c => h("li", {}, h("code", {}, c)))), h("button", {type: "button", onclick: () => again()}, "I've kept them"));
      }));
    step1.hidden = true; code.focus();
  });
  return [...head, step1, box];
}
// ---------- 0.77: Check my connection ----------
const ENOUGH = [[100, "good", "Fast enough for anything, even the biggest 4K films."], [40, "good", "Enough for 4K. The very biggest 4K films may still pause now and then."], [12, "wait", "Enough for 1080p, but not for big 4K films."], [5, "wait", "Enough for 720p."], [2, "bad", "Only enough for 480p."], [0, "bad", "Too slow to watch on."]];
// pieces that get bigger while they arrive quickly, for 8 seconds. tell(Mbit/s so far) while it runs
async function timeDevice(tell) {
  const t0 = performance.now(), each = []; let mb = 1, bytes = 0, spent = 0;
  while (performance.now() - t0 < 8000) {
    const a = performance.now(); let n = 0;
    try { const r = await fetch(`/api/speed?mb=${mb}`, {cache: "no-store", signal: AbortSignal.timeout(15000)}); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "The test didn't work. Try again."); n = (await r.arrayBuffer()).byteLength; }
    catch (e) { if (e.name !== "TimeoutError") throw e.name === "TypeError" ? new Error("Tellynest didn't answer. Check this device is still connected.") : e; if (!each.length) return {mbit: mb * 8.4 / 15, low: 0}; break; }
    const s = (performance.now() - a) / 1000; each.push(n * 8 / s / 1e6);
    if (each.length > 1 || s > 1) { bytes += n; spent += s; }              // the first small piece is only the connection warming up
    if (spent) tell(bytes * 8 / spent / 1e6);
    if (s < 0.7) mb = Math.min(32, mb * 2);
  }
  return {mbit: bytes * 8 / spent / 1e6, low: each.length > 2 ? Math.min(...each.slice(1)) : 0};
}
const mbits = n => `${n < 10 ? n.toFixed(1) : Math.round(n)} Mbit/s`;
const verdict = (kind, name, what) => h("div.reach." + kind, {}, h("i"), h("div", {}, h("b", {}, name), h("div.sub", {}, what)));
async function accConnection() {
  const out = h("div", {"aria-live": "polite"});
  const go = h("button.main", {type: "button", onclick: async () => { go.disabled = true; go.textContent = "Testing…"; out.replaceChildren(h("p.mut", {}, "This takes about 8 seconds."));
    try { const r = await timeDevice(n => { if (out.isConnected) out.replaceChildren(h("p.mut", {}, `${mbits(n)} so far…`)); }), [, kind, what] = ENOUGH.find(e => r.mbit >= e[0]), bumpy = r.low && r.low < 40 && r.low < r.mbit / 3;
      out.replaceChildren(verdict(kind, mbits(r.mbit), what), ...[bumpy ? h("p.mut", {}, `It wasn't steady: at one point it fell to ${mbits(r.low)}. That can make a picture stop, even on a fast connection.`) : null,
        kind !== "good" || bumpy ? h("p.mut", {}, "Moving closer to the router often helps, and a network cable helps most.") : null].filter(Boolean)); }
    catch (e) { out.replaceChildren(h("p.err", {role: "alert"}, e.message)); }
    go.disabled = false; go.textContent = "Test again"; }}, "Test this device");
  return [h("h2", {}, "This device"), h("p.mut", {}, "How fast this device gets things from Tellynest. Use it when a film or channel keeps stopping, in the place where you watch."), h("div.acts", {}, go), out,
    ...LIB.role === "admin" && LIB.live ? await providerPart() : []];
}
async function providerPart() {
  const l = (await api("live").catch(() => ({channels: []}))).channels; if (!l.length) return [];
  const last = l.filter(c => c.seen).sort((a, b) => b.seen - a.seen).slice(0, 12), ids = new Set(last.map(c => c.id)), opt = c => h("option", {value: c.id}, `${c.num ? c.num + "  " : ""}${c.name}`);
  const pick = h("select", {"aria-label": "Channel to test"}, last.length ? h("optgroup", {label: "Watched lately"}, last.map(opt)) : null, h("optgroup", {label: "All channels"}, l.filter(c => !ids.has(c.id)).map(opt))), out = h("div", {"aria-live": "polite"});
  const draw = j => {
    go.disabled = !!j.running; go.textContent = j.running ? "Testing…" : "Test this channel"; if (!j.channel) return out.replaceChildren();
    if (j.running) return out.replaceChildren(h("p.mut", {}, j.left ? `Watching ${j.name}. About ${plural(j.left, "second")} to go…` : `Looking at what came from ${j.name}…`));
    const top = Math.max(...j.bars, 0.1), bars = h("div.spbars", {role: "img", "aria-label": `How much arrived every 2 seconds, ${mbits(j.mbit)} on average`}, j.bars.map(b => { const e = h("i" + (b < 0.05 ? ".dry" : "")); e.style.height = Math.max(4, b / top * 100) + "%"; return e; }));
    out.replaceChildren(verdict({good: "good", mid: "wait", bad: "bad"}[j.mark], j.title, j.text), ...j.bars.some(b => b) ? [bars, h("p.sub", {}, [`${j.name}, ${ago(j.at)}`, j.height ? j.height + "p" : "", mbits(j.mbit) + " on average", "each bar is 2 seconds"].filter(Boolean).join(" · "))] : [h("p.sub", {}, `${j.name}, ${ago(j.at)}`)]);
  };
  const follow = async () => { for (;;) { await new Promise(r => setTimeout(r, 1000)); if (!out.isConnected) return; try { const j = await api("speed/live"); draw(j); if (!j.running) return; } catch { /* next time */ } } };
  const go = h("button", {type: "button", onclick: async () => { try { const j = await api("speed/live", {channel: +pick.value}); draw(j); follow(); } catch (e) { toast(e.message); } }}, "Test this channel");
  const j = await api("speed/live").catch(() => ({})); draw(j); if (j.running) setTimeout(follow);
  return [h("h2", {}, "Live TV provider"), h("p.mut", {}, "Reads one channel for 40 seconds and says whether it arrives steadily. It uses one of your TV connections while it runs."), h("div.acts", {}, pick, go), out];
}
async function accAbout() {
  const news = await api("news").catch(() => []), list = l => h("ul.news", {}, l.map(x => h("li", {}, x)));
  const one = n => [n.all.length ? list(n.all) : null, n.admin.length ? [h("h3", {}, "For admins"), list(n.admin)] : null].flat().filter(Boolean);
  return [h("h2", {}, "About"), h("div.dtop", {}, h("div.aboutme", {}, h("img", {src: "/static/icon.svg", width: 56, height: 56, alt: ""}), h("div", {}, h("b", {}, "Tellynest"), h("div.sub", {}, `Version ${LIB.version}`)))),
    ...news.length ? [h("h2", {}, "What's new"), h("p.mut", {}, `Version ${news[0].version}, ${news[0].when}`), one(news[0]),
      news.length > 1 ? h("details.person", {}, h("summary", {}, h("b", {}, "Earlier versions"), h("span.sub", {}, plural(news.length - 1, "version"))),
        news.slice(1).map(n => h("details.person", {}, h("summary", {}, h("b", {}, "Version " + n.version), h("span.sub", {}, n.when)), one(n)))) : null] : [],
    h("h2", {}, "Film and TV information"), h("a.credit", {href: "https://www.themoviedb.org/", target: "_blank", rel: "noopener noreferrer"}, h("img", {src: "/static/tmdb.svg", alt: "TMDB", height: 20})), h("p.mut", {}, "This product uses the TMDB API but is not endorsed or certified by TMDB.")];
}
const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${day(t)} ${hm(t)}`; };
const stat = (name, big, sub, part) => h("div.stat", {}, h("div.sub", {}, name), h("b", {}, big), part == null ? null : h("div.meter", {}, h("i", {"width%": Math.max(0, Math.min(100, part))})), sub ? h("div.sub", {}, sub) : null);
const plural = (n, w) => `${n.toLocaleString()} ${w}${n === 1 ? "" : "s"}`;
const small = n => n < 1e6 ? Math.max(1, Math.round(n / 1000)) + " KB" : gb(n);
const HOW = {gpu: "by the graphics card", nvenc: "partly by the graphics card", cpu: "by the processor"};

// 0.70.3: Watching now as cards: the picture, who, on what, how far in and how it's being sent
const GLYPH = {tv: '<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 21h8"/>', phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>', pc: '<rect x="4" y="5" width="16" height="11" rx="1.5"/><path d="M2 20h20"/>',
  home: '<path d="M4 11l8-7 8 7v9H4z"/>', away: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>'};
const glyph = k => { const s = h("span.glyph", {"aria-hidden": "true"}); s.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${GLYPH[k]}</svg>`; return s; };
function watchingCards(l, act) {
  if (!l.length) return h("div.nowempty", {}, glyph("tv"), h("div", {}, h("b", {}, "Nobody is watching"), h("div.sub", {}, "What people play shows up here.")));
  const t = Date.now() / 1000, away = l.filter(w => w.outside), sum = x => x.reduce((n, w) => n + (w.rate || 0), 0), mb = n => `${n < 10 ? n.toFixed(1) : Math.round(n)} Mbit/s`;
  const card = w => {
    const pics = w.live ? [] : w.title_id ? [...w.ep ? [`/api/art/${w.title_id}/e${w.ep[0]}x${w.ep[1]}`] : [], `/api/art/${w.title_id}/fanart?small=1`, `/api/art/${w.title_id}/poster`] : [];
    const img = pics.length ? h("img.back", {src: pics.shift(), alt: ""}) : null; img?.addEventListener("error", () => { const n = pics.shift(); n ? img.src = n : img.remove(); });
    const logo = w.logo ? h("img.chlogo", {src: w.logo, alt: "", referrerpolicy: "no-referrer"}) : null; logo?.addEventListener("error", () => logo.remove());
    const [from, to, at] = w.prog ? [w.prog.start, w.prog.stop, t] : [0, w.dur, w.pos], part = to > from ? Math.max(0, Math.min(1, (at - from) / (to - from))) : null;
    const time = w.prog ? [hm(w.prog.start), hm(w.prog.stop)] : w.dur ? [`${clock(w.pos)} of ${clock(w.dur)}`, `Ends about ${hm(t + w.dur - w.pos)}`] : null;
    const kind = /iPhone|Android|iPad/.test(w.kind) ? "phone" : w.kind === "tv" ? "tv" : "pc", bar = part == null ? null : h("div.nowbar", {role: "progressbar", "aria-label": "How far in", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(part * 100)}, h("i"));
    if (bar) bar.firstChild.style.width = (part * 100).toFixed(1) + "%";
    return h("li.nowcard" + (w.live ? ".live" : ""), {}, h("div.nowpic", {}, img, logo, w.live ? h("span.livetag", {}, "Live") : null,
        h("div.nowwho", {}, h("span.nowface", {}, w.face ? h("img", {src: "data:image/jpeg;base64," + w.face, alt: ""}) : w.who.split(" › ").at(-1)[0].toUpperCase()), h("span", {}, w.who))),
      h("div.nowbody", {}, h("b", {}, w.what || "Starting…"), w.prog ? h("div.sub", {}, w.prog.title) : null, bar, time ? h("div.nowtime", {}, h("span", {}, time[0]), h("span", {}, time[1])) : h("div.nowtime", {}, "Since " + hm(w.began)),
        h("div.chips", {}, h("span.chip", {}, glyph(kind), w.device), h("span.chip" + (w.outside ? ".far" : ""), {}, glyph(w.outside ? "away" : "home"), w.outside ? "Away" : "At home"),
          h("span.chip" + (w.mode === "copy" ? ".orig" : ""), {}, `${w.size ? sizeName(w.size) : ""}${w.hdr ? " HDR" : ""} ${w.mode === "copy" ? "original" : "converted"}`.trim()), w.rate ? h("span.chip", {}, mb(w.rate)) : null),
        w.mode === "copy" ? null : h("div.sub", {}, HOW[w.engine] ? `Converted ${HOW[w.engine]}.` : "Getting ready…"),
        h("div.acts", {}, sure("Stop", "Press again to stop it", () => act(`watching/${w.sid}/stop`, {}, "Stopped.")))));
  };
  return [h("p.mut", {}, [(n => n === 1 ? "1 person watching" : `${n} people watching`)(new Set(l.map(w => w.who)).size), away.length ? `${away.length} away from home, using ${mb(sum(away))} of your upload` : null].filter(Boolean).join(" · ")), h("ul.nowcards", {}, l.map(card))];
}
const TODO = {folders: ["Your films and shows", "Nothing has been found yet. Check which folders are used.", "libraries"], live: ["Live TV", "Add an IPTV playlist or connect a tuner.", "live"], family: ["Invite the family", "Everyone gets their own account and history.", "users"],
  away: ["Watch away from home", "See what's needed to use it outside your home.", "remote"], info: ["Get posters and descriptions", "Needs a free key from TMDB.", "connections/tmdb"], apps: ["Connect Radarr and Sonarr", "Shows what's downloading, and can fetch a new copy of a bad file.", "connections/arrs"]};
function todoPart(l, act) {
  if (!l) return [];
  const n = l.filter(x => x.done).length;
  return [h("h2", {}, "Finish setting up"), h("p.mut", {}, `${n} of ${l.length} done. All optional, in any order.`), h("div.meter", {}, h("i", {"width%": 100 * n / l.length})), h("ul.lines", {}, l.filter(x => !x.done).map(({id}) => h("li", {}, h("div", {}, h("b", {}, TODO[id][0]), h("div.sub", {}, TODO[id][1])),
      h("div.acts", {}, h("a.quietlink", {href: "#/settings/" + TODO[id][2], "aria-label": "Set up: " + TODO[id][0]}, "Set up"), h("button.quiet", {type: "button", "aria-label": "Not now: " + TODO[id][0], onclick: () => act("setup/checklist", {skip: id})}, "Not now"))))),
    h("div.acts", {}, sure("Hide this list", "Press again to hide it for good", () => act("setup/checklist", {skip: "all"})))];
}
// what the person who runs the server should know first: anything that needs them, or that all is well
function dashNeeds(d) {
  const l = [], add = (bad, what, sub, href, go) => l.push({bad, what, sub, href, go}), L = d.ldoctor, late = Date.now() / 1000, bad = d.problems.filter(p => p.bad && late - p.at < 86400).length;
  if (d.requests) add(false, `${plural(d.requests, "request")} waiting`, "Someone asked for a film or series.", "#/settings/requests", "Say yes or no");
  d.errors.forEach(e => add(true, e, "", null));
  if (d.disk && (d.free < 1e10 || d.free / d.disk < .05)) add(true, `Only ${gb(d.free)} left`, "New films and recordings may not fit.", null);
  if (L && !L.ok) add(true, "Library Doctor didn't answer", L.error, "#/settings/connections/ldoctor", "Open Connections");
  if (d.backup && late - d.backup.made > 8 * 86400) add(true, "The last backup is old", `Made ${ago(d.backup.made)}.`, "#/settings/backups", "Open Backups");
  if (bad && !d.errors.length) add(true, `${plural(bad, "problem")} in the last day`, "They're listed at the bottom of this page.", null);
  return l;
}
async function setDashboard({act}) {
  const d = await api("dashboard"), g = d.gpu, on = d.libs.filter(l => l.on), sum = (k, f) => on.filter(l => l.kind === k).reduce((n, l) => n + l[f], 0), needs = dashNeeds(d), any = needs.some(n => n.bad);
  const state = h("div.dstate" + (any ? ".bad" : needs.length ? ".wants" : ""), {}, h("span.dmark", {"aria-hidden": "true"}, icon(any ? "warn" : needs.length ? "flag" : "ok")), h("div", {}, h("b", {}, needs.length ? plural(needs.length, "thing") + (needs.length === 1 ? " needs you" : " need you") : "Everything's working"),
    h("div.sub", {}, `Tellynest ${d.version}, started ${ago(d.started)}` + (d.scan.running ? ". Looking for new films and shows now" : d.scan.last ? `. Library checked ${ago(d.scan.last)}` : ""))));
  const need = needs.length ? h("ul.dneeds", {}, needs.map(n => h("li", {}, h("div", {}, h("b", {class: n.bad ? "warn" : ""}, n.what), n.sub ? h("div.sub", {}, n.sub) : null), n.href ? h("a.btn", {href: n.href}, n.go) : null))) : null;
  const tile = (ic, c, name, big, sub, href) => { const t = h("span.dico", {}, icon(ic)); t.style.setProperty("--c", c); return h(href ? "a.dtile" : "div.dtile", {href}, t, h("div", {}, h("b", {}, big), h("div.dname", {}, name), sub ? h("div.sub", {}, sub) : null)); };
  const rec = d.recordings.done || 0;
  const bar = (name, said, part, sub) => h("div.dbar", {}, h("div.dline", {}, h("span", {}, name), h("b", {}, said)), part == null ? null : h("div.meter" + (part >= 95 ? ".full" : ""), {}, h("i", {"width%": Math.max(0, Math.min(100, part))})), sub ? h("div.sub", {}, sub) : null);
  const used = d.disk ? 100 * (1 - d.free / d.disk) : null;
  return [h("div.dtop", {}, state, need), h("h2", {}, "Watching now"), watchingCards(d.watching, act),
    h("h2", {}, "Your library"), h("div.dtiles", {}, tile("film", "#f0a63a", "Films", sum("film", "titles").toLocaleString(), gb(sum("film", "size")), "#/films"), tile("devices", "#6cb4ff", "TV shows", sum("show", "titles").toLocaleString(), `${plural(sum("show", "files"), "episode")}, ${gb(sum("show", "size"))}`, "#/shows"),
      d.live ? tile("live", "#ff8a7a", "Live TV channels", d.live.channels.toLocaleString(), d.live.last ? "Guide updated " + ago(d.live.last) : "Getting the guide…", "#/live") : null,
      rec || d.next ? tile("video", "#ff8fc8", "Recordings", rec.toLocaleString(), d.next ? `Next: ${d.next.title}, ${day(d.next.start)} ${hm(d.next.start)}` : "Nothing booked", "#/recordings") : null),
    h("h2", {}, "Your server"), h("div.dbars", {}, bar("Storage", `${gb(d.free)} free`, used, d.disk ? `${gb(d.disk - d.free)} of ${gb(d.disk)} used` : null),
      bar("Processor", `${d.load}%`, d.load, d.load > 100 ? "Busy: more to do than it can manage at once" : "Everything on the server"),
      g ? bar("Graphics card", `${g.use ?? 0}%`, g.use ?? 0, [g.name.replace("NVIDIA GeForce ", ""), g.temp != null ? g.temp + "°C" : null].filter(Boolean).join(", ")) : bar("Graphics card", "None", null, "Videos are converted by the processor"),
      bar("Last backup", d.backup ? ago(d.backup.made) : "None yet", null, d.backup ? small(d.backup.size) : "See Backups in the menu")),
    ldoctorCard(d.ldoctor), todoPart(d.todo, act),
    h("h2", {}, "Recent problems"), d.problems.length ? h("ul.lines", {}, d.problems.map(p => h("li", {}, h("div", {}, h("span", {class: p.bad ? "warn" : ""}, p.what), h("div.sub", {}, ago(p.at)))))) : h("p.mut", {}, "None since Tellynest started " + ago(d.started) + ".")];
}
async function alertsPart(after) {
  const a = await api("settings/alerts"), url = h("input", {type: "url", required: true, value: a.url || "", placeholder: "https://gotify.example.com", "aria-label": "Gotify's address"}),
    tok = h("input", {type: "password", autocomplete: "off", required: !a.on, placeholder: a.on ? "Saved: leave empty to keep" : "App token", "aria-label": "Gotify app token"});
  const test = h("button.quiet", {type: "button", onclick: async () => { try { await api("settings/alerts", {test: true}); toast("Sent. Check Gotify."); } catch (e) { toast(e.message); } }}, "Send a test");
  const f = form([field("Gotify's address", url), field("App token", tok)], a.on ? "Save" : "Turn on", async () => { await api("settings/alerts", {url: url.value, token: tok.value, test: true}); toast("Saved, and a test was sent."); after(); });
  return [h("h2", {}, "Gotify"),
    h("p.mut", {}, "Failed recordings and backups, scan problems and live TV errors go to your phone. The same problem is sent at most every 6 hours. You also hear when someone asks for a film or series."), f,
    a.on ? h("div.acts", {}, test, sure("Stop sending", "Press again to stop", async () => { await api("settings/alerts", {off: true}); toast("Stopped."); after(); })) : null];
}
// 0.76: Recovery: the email account Tellynest sends from, who can get a link, and the way back in without email
async function setRecovery({again}) {
  const d = await api("settings/mail"), kind = choose([["gmail", "Gmail"], ["icloud", "iCloud Mail"], ["other", "Another one"]], d.kind || "gmail"), kept = d.on ? "Saved: leave empty to keep" : "";
  const user = h("input", {autocomplete: "off", autocapitalize: "none", spellcheck: "false", required: true, maxlength: 200, value: d.user || ""}), pass = h("input", {type: "password", autocomplete: "new-password", maxlength: 200, required: !d.on, placeholder: kept}),
    host = h("input", {autocomplete: "off", autocapitalize: "none", placeholder: "smtp.example.com", value: d.kind === "other" ? d.host : ""}), port = h("input", {type: "number", min: 1, max: 65535, value: d.kind === "other" ? d.port : 465}),
    from = h("input", {type: "email", autocomplete: "off", placeholder: "tellynest@example.com", value: d.kind === "other" ? d.sender : ""}), link = h("input", {type: "url", required: true, value: d.link || d.usual || location.origin});
  const help = h("p.sub"), hostF = field("Mail server", host), portF = field("Port", port), fromF = field("Send from", from), userL = h("span", {}), userF = h("label.field", {}, userL, user), passL = h("span", {}), passF = h("label.field", {}, passL, pass);
  const pick = () => { const o = kind.value === "other"; [hostF, portF, fromF].forEach(f => f.hidden = !o); host.required = port.required = from.required = o; userL.textContent = o ? "Sign-in name" : "Email address"; passL.textContent = o ? "Password" : "App password";
    help.replaceChildren(...(o ? ["Port 465 or 587 is usual. Only encrypted connections are used."] : kind.value === "gmail" ? ["Not your normal Google password. Turn on 2-Step Verification, then make an app password at ", h("a.link", {href: "https://myaccount.google.com/apppasswords", target: "_blank", rel: "noopener noreferrer"}, "myaccount.google.com/apppasswords"), "."]
      : ["Not your normal Apple password. Make an app-specific password at ", h("a.link", {href: "https://account.apple.com", target: "_blank", rel: "noopener noreferrer"}, "account.apple.com"), "."])); };
  kind.onchange = pick; pick();
  const f = form([field("Your email", kind), userF, passF, help, hostF, portF, fromF, field("Tellynest's address, for the links", link), h("p.sub", {}, "People open this from their email. An address on your home network only works at home.")], d.on ? "Check and save" : "Check and turn on",
    async () => { await api("settings/mail", {kind: kind.value, user: user.value.trim(), password: pass.value, host: host.value.trim(), port: +port.value || 0, sender: from.value.trim(), link: link.value.trim()}); toast("The mail server accepted it. Send yourself a test."); again(); });
  const me = d.people.find(p => p.username === LIB.user)?.email, without = d.people.filter(p => !p.email).length;
  const to = h("input", {type: "email", required: true, maxlength: 200, value: me || (d.kind !== "other" && d.user) || ""}), code = h("input.mono", {value: "docker exec -it tellynest python3 -m tellynest.rescue", readonly: true, "aria-label": "Rescue command", onclick: e => e.target.select()});
  const person = (p, n) => { const em = h("input", {type: "email", autocomplete: "off", maxlength: 200, value: p.email});
    return foldCard({"data-who": p.username}, faceIcon(p.username, n), [h("b", {}, p.username), h("span.sub" + (p.email ? "" : ".uwants"), {}, p.email || "No email address yet")], p.username === LIB.user ? h("p.mut", {}, "Yours is in ", h("a.link", {href: "#/account/security"}, "your account, under Password"), ". Changing it takes your password.")
      : form([field("Email address for " + p.username, em), h("p.sub", {}, "Leave it empty to remove it.")], "Save", async () => { const r = await api(`people/${encodeURIComponent(p.username)}/email`, {email: em.value.trim()}); toast(r.email ? "Email address saved." : "Email address removed."); again(); })); };
  return [h("h2", {}, "Recovery"), pageTop(d.on && !without ? "" : "wants", d.on && !without ? "ok" : "key", !d.on ? "Forgotten passwords can't be reset by email yet" : without ? `${plural(without, "account")} can't get a link yet` : "Everyone can get back in by themselves",
      !d.on ? "Set up an email account below. Until then you can set a new password for anyone in Users & sharing." : without ? "Add an email address for them below." : "The sign-in page can email them their username and a link for a new password."),
    h("h2", {}, "Email account"), h("p.mut", {}, "Tellynest sends from this account. Use one you don't mind people seeing."),
    d.on ? [h("div.ucards", {}, foldCard({}, tintIcon("mail", "#6cb4ff"), [h("b", {}, d.sender), h("span.sub.good", {}, "Switched on")], f, h("div.acts.uacts", {}, sure("Stop using email", "Press again to forget these details", async () => { await api("settings/mail/off", {}); toast("Email is off."); again(); }))),
      foldCard({}, tintIcon("ok", "#6fcf97"), [h("b", {}, "Send a test email"), h("span.sub", {}, "To check it arrives")], form([field("Send it to", to)], "Send it", async () => { await api("settings/mail/test", {to: to.value.trim()}); toast("Sent. Check that inbox, and its junk folder."); })))] : f,
    h("h2", {}, "Who can get a link"), h("p.mut", {}, "It goes to the address on their account. People can add their own under Password, or you can do it here."), h("div.ucards", {}, d.people.map(person)),
    h("h2", {}, "Locked out yourself?"), h("p.mut", {}, "Run this on the server. It lists the usernames and sets a new password, even when email doesn't work. Keep a copy somewhere else, as you can't read this page when you're locked out. If it says permission denied, put sudo in front."),
      h("div.copy", {}, code, h("button.quiet", {type: "button", onclick: async () => { try { await navigator.clipboard.writeText(code.value); } catch { code.focus(); code.select(); document.execCommand("copy"); } toast("Command copied."); }}, "Copy"))];
}
// The other way round: Library Doctor checks this library, with a read-only key made here
function ldKeyPart() {
  const box = h("div", {});
  const show = (s, key) => {
    const make = async () => { const r = await api("settings/ldkey", {}); show({on: true, made: Date.now() / 1000}, r.key); };
    const out = key && h("input", {value: key, readonly: true, "aria-label": "The key", onclick: e => e.target.select()});
    box.replaceChildren(...[key ? h("p", {}, "Copy this key now. It's only shown once.") : h("p.mut", {}, s.on ? `A key was made ${ago(s.made)}. ` + (s.used ? `Library Doctor last used it ${ago(s.used)}.` : "Library Doctor hasn't used it since Tellynest started.")
        : "Library Doctor can check these films and shows for missing, broken and duplicate files. The key can only read, and ask for a rescan."),
      key ? h("div.acts", {}, out, h("button.quiet", {type: "button", onclick: async () => { try { await navigator.clipboard.writeText(key); } catch { out.focus(); out.select(); document.execCommand("copy"); } toast("Key copied."); }}, "Copy")) : null,
      key ? h("p.mut", {}, `In Library Doctor: Settings → Media server → Tellynest. The address is ${location.origin}`) : null,
      s.on ? (key ? null : h("div.acts", {}, sure("Make a new key", "Press again: the old key stops working", make),
          sure("Remove the key", "Press again to remove it", async () => { await api("settings/ldkey/remove", {}); toast("Removed."); show({on: false}); })))
        : h("button.btn", {type: "button", onclick: make}, "Make a key")].filter(Boolean));
  };
  api("settings/ldkey").then(s => show(s)).catch(() => {});
  return [h("h2", {}, "Library Doctor checks this library"), box];
}
// its results, on the dashboard
function ldoctorCard(L) {
  if (!L) return [];
  const done = L.last && L.last.finished ? Date.parse(L.last.finished) / 1000 : 0, score = L.score == null ? null : Math.floor(L.score);
  if (!L.ok) return [h("h2", {}, "Library Doctor"), h("p.warn", {}, L.error), h("a.btn", {href: "#/settings/connections/ldoctor"}, "Open Connections")];
  const ring = score == null ? null : h("div.dring", {role: "img", "aria-label": `Score ${score} out of 100`}, h("b", {}, score)); ring?.style.setProperty("--p", score);
  return [h("h2", {}, "Library Doctor"), h("div.dld", {}, ring, h("div", {}, h("b", {}, L.running ? "Checking now" + (L.progress ? `, ${Math.round(L.progress)}%` : "") : L.open ? `${plural(L.open, "thing")} to look at` : done ? "Your library is in good shape" : "Not checked yet"),
      h("div.sub", {}, [L.server, done ? `last check ${ago(done)}` + (L.last.files ? ` (${plural(L.last.files, "file")})` : "") : null, L.trash.count ? `${plural(L.trash.count, "file")} in its bin, ${gb(L.trash.size)}` : null].filter(Boolean).join(" · "))), h("a.btn", {href: L.url, target: "_blank", rel: "noopener"}, "Open Library Doctor")),
    L.top.length ? h("ul.lines", {}, L.top.map(([what, n]) => h("li", {}, h("div", {}, what), h("b", {}, n.toLocaleString())))) : null];
}
async function ldoctorPart(after) {
  const d = await api("settings/ldoctor"), head = h("h2", {}, "Library Doctor's results");
  if (d.paired) return [head, h("p.mut", {}, d.summary?.ok ? `Its results are on the dashboard. Connected to ${d.url}` : `Connected to ${d.url}`), d.summary?.ok ? null : h("p.warn", {}, d.summary?.error || "It didn't answer."),
    h("div.acts", {}, sure("Disconnect", "Press again: its results go from the dashboard", async () => { await api("settings/ldoctor/unlink", {}); toast("Disconnected from Library Doctor."); after(); }))];
  const url = h("input", {type: "url", required: true, placeholder: "http://192.168.1.10:8790", "aria-label": "Library Doctor's address"}), code = h("input", {required: true, maxlength: 40, autocomplete: "off", spellcheck: "false", placeholder: "ABCDE-12345", "aria-label": "Pairing code"});
  return [head, h("p.mut", {}, "In Library Doctor, open Settings → Phone app and make a pairing code, then type it here. Tellynest gets its own key that can only read."),
    form([field("Library Doctor's address", url), field("Pairing code", code)], "Connect", async () => { const r = await api("settings/ldoctor", {url: url.value, code: code.value}); toast("Connected to Library Doctor" + (r.server ? " on " + r.server : "") + "."); after(); })];
}
const LIBICON = {movies: ["film", "#f0a63a"], movie4k: ["film", "#ff8fc8"], tv: ["devices", "#6cb4ff"], tv4k: ["devices", "#a594ff"], sports: ["cup", "#6fcf97"]};
let libSaving = Promise.resolve();
async function setLibraries({act, again}) {
  const d = await api("settings"), now = Object.fromEntries(d.libs.map(l => [l.id, {on: l.on, name: l.name}])), w = d.previews;
  // saved as it's changed, one after another. Every library goes along each time, as that's how the server keeps them
  const save = (id, part, said) => { const was = {...now[id]}; Object.assign(now[id], part); const all = structuredClone(now);
    return libSaving = libSaving.then(async () => { try { await api("settings", {libs: all}); await load(); toast(said); return true; } catch (e) { Object.assign(now[id], was); toast(e.message); return false; } }); };
  const card = l => {
    const box = h("input", {type: "checkbox", "aria-label": "Show " + l.name}), name = h("input.lname", {value: l.name, maxlength: 40, "aria-label": "Name of this library", title: "Press to rename"}), [ic, c] = LIBICON[l.id] || ["libs", "#a3adbb"], t = h("span.dico", {}, icon(ic)); t.style.setProperty("--c", c); box.checked = l.on;
    const li = h("li.libcard" + (l.on ? "" : ".off"), {}, t, h("div.lwhat", {}, h("div.lnamed", {}, name, h("button.quiet", {type: "button", title: "Rename", "aria-label": "Rename " + l.name, onclick: () => { name.focus(); name.select(); }}, icon("pen"))),
      h("div.sub", {}, l.titles ? [l.kind === "film" ? plural(l.titles, "film") : `${plural(l.titles, "show")}, ${plural(l.files, "episode")}`, gb(l.size)].join(" · ") : l.there ? "Nothing in it yet" : "No folder yet"), h("div.sub", {}, "Folder: ", h("code", {}, l.id))),
      l.newest.length ? h("div.lpics", {"aria-hidden": "true"}, l.newest.map(id => { const i = h("img", {src: `/api/art/${id}/poster`, alt: "", loading: "lazy"}); i.addEventListener("error", () => i.remove()); return i; })) : null, h("label.tick.hsw", {}, box));
    box.onchange = async () => { const on = box.checked; li.classList.toggle("off", !on); if (!await save(l.id, {on}, on ? `${now[l.id].name} is showing.` : `${now[l.id].name} is hidden from everyone.`)) { box.checked = !on; li.classList.toggle("off", on); } };
    name.onkeydown = e => { if (e.key === "Enter") name.blur(); if (e.key === "Escape") { name.value = now[l.id].name; name.blur(); } };
    name.onchange = async () => { const n = name.value.trim(); if (!n || n === now[l.id].name) { name.value = now[l.id].name; return; } await save(l.id, {name: n}, "Renamed."); name.value = now[l.id].name; };
    return li; };
  const used = d.libs.filter(l => l.titles || l.there), rest = d.libs.filter(l => !used.includes(l));
  const often = h("select", {"aria-label": "Look by itself"}, [[1, "Every hour"], [3, "Every 3 hours"], [6, "Every 6 hours"], [12, "Every 12 hours"], [24, "Once a day"], [0, "Only when I press Scan now"]].map(([v, n]) => h("option", {value: v, selected: v === d.scan_hours}, n)));
  often.onchange = async () => { try { await api("settings", {scan_hours: +often.value}); toast("Saved."); } catch (e) { toast(e.message); again(); } };
  const scan = h("button.main", {type: "button", disabled: d.scan.running, onclick: () => { scan.disabled = true; scan.textContent = "Scanning…"; rescan(); }}, d.scan.running ? "Scanning…" : "Scan now");
  const pics = h("input", {type: "checkbox", "aria-label": "Make preview pictures and find intros"}); pics.checked = w.on; pics.onchange = () => act("settings", {previews: pics.checked}, "Saved.");
  const tm = h("div.sub", {}, "Checking…"); api("settings/tmdb").then(x => { const bad = x.note || x.info?.note; tm.textContent = bad ? "✗ Needs a look" : x.on ? "✓ Connected" : x.key ? "Key saved" : "Not set up yet"; tm.className = "sub" + (bad ? " warn" : x.on ? " good" : ""); }).catch(() => { tm.textContent = ""; });
  return [h("h2", {}, "Libraries"), h("p.mut", {}, "Switch a library off to hide it from everyone. Nothing is deleted, and your files are never changed."), h("ul.libcards", {}, (used.length ? used : d.libs).map(card)),
    used.length && rest.length ? h("details.lrest", {}, h("summary", {}, `${plural(rest.length, "more")}`.replace("mores", "more") + " you can use"), h("p.mut", {}, "Make a folder with this name beside your other ones, and its library fills by itself."), h("ul.libcards", {}, rest.map(card))) : null,
    h("h2", {}, "Scan"), h("div.lline", {}, h("div", {}, h("b", {}, d.scan.running ? "Looking for new films and shows…" : d.scan.last ? `Last scanned ${ago(d.scan.last)}` : "Not scanned yet"), d.scan.last ? h("div.sub", {}, `${plural(d.scan.titles, "title")}, ${plural(d.scan.files, "file")}`) : null), scan),
    d.scan.error ? h("p.warn", {}, d.scan.error) : null, h("div.lline", {}, h("div", {}, h("b", {}, "Look by itself"), h("div.sub", {}, "New films and shows appear without you doing anything")), often),
    h("h2", {}, "Preview pictures and Skip Intro"), h("div.lline", {}, h("div", {}, h("b", {}, "Make them"), h("div.sub", {}, "Small pictures to see where you're skipping to, a button to skip a show's opening, and the next episode offered at the credits")), h("label.tick.hsw", {}, pics)),
    h("div.dbar", {}, h("div.dline", {}, h("span", {}, "Videos done"), h("b", {}, `${w.done.toLocaleString()} of ${w.all.toLocaleString()}`)), h("div.meter", {}, h("i", {"width%": w.all ? 100 * w.done / w.all : 0})),
      h("div.sub", {}, !w.on ? "Switched off. The ones already made are kept." : w.doing ? `Working on ${w.doing}` : w.done < w.all ? "Made between midnight and 6 am, when nobody is watching. New titles and what you're in the middle of go first, at any time" : "All done")),
    h("h2", {}, "Posters and descriptions"), h("div.lline", {}, h("div", {}, h("b", {}, "TMDB"), tm), h("a.btn", {href: "#/settings/connections/tmdb"}, "Open Connections"))];
}
const choose = (list, v) => h("select", {}, list.map(([k, n]) => h("option", {value: k, selected: k === v}, n)));
// 0.76: every other app Tellynest talks to, on one page, folded. Each is asked by itself, so one that's down leaves the rest alone.
// said() gives [is it working: true, false or null for "can't tell", what to say]. A saved key only gets its tick after the app has answered
const tried = async (all, path) => { const l = Object.entries(all).filter(([, a]) => a.key); if (!l.length) return [null, ""];
  const got = await Promise.all(l.map(([k, a]) => api(path, {kind: k, url: a.url, key: ""}).catch(e => ({ok: false, said: e.message})).then(x => ({name: a.name, ...x})))), bad = got.filter(x => !x.ok);
  return bad.length ? [false, bad.map(x => `${x.name}: ${x.said}`).join(" ")] : [true, got.map(x => x.name).join(", ")]; };
const CONN = {
  arrs: {name: "Radarr & Sonarr", about: "Requests, what's downloading, new copies of bad files", part: arrsPart, said: async () => { const d = await api("settings/arrs"); return d.host ? [true, "Set up by this server"] : tried(d.arrs, "settings/arrs/test"); }},
  bazarr: {name: "Bazarr", about: "Finding and fixing subtitles", part: bazarrPart, said: async () => { const d = await api("settings/bazarr"); return d.host ? [true, "Set up by this server"] : tried(d.links, "settings/bazarr/test"); }},
  tmdb: {name: "TMDB", about: "Posters, descriptions, people and Discover", part: tmdbPart, said: async () => { const d = await api("settings/tmdb"); return d.note || d.info?.note ? [false, "Needs a look"] : d.on ? [true, d.host ? "Set up by this server" : ""] : d.key ? [null, "Key saved"] : [null, ""]; }},
  sportsdb: {name: "TheSportsDB", about: "Coming games, photos and team logos", part: sportsdbPart, said: async () => { const d = await api("settings/sportsdb"); return [null, d.key ? "Key saved" : ""]; }},
  sportarr: {name: "Sportarr", about: "Its leagues, teams and badges", part: sportarrPart, said: async () => { const d = await api("settings/sportarr"); return d.host ? [true, "Set up by this server"] : !d.key ? [null, ""] : d.error ? [false, "Needs a look"] : [true, `${d.leagues.toLocaleString()} leagues`]; }},
  ldoctor: {name: "Library Doctor's results", about: "Shows what it found on the dashboard", part: ldoctorPart, said: async () => { const d = await api("settings/ldoctor"); return !d.paired ? [null, ""] : d.summary?.ok ? [true, ""] : [false, "Doesn't answer"]; }},
  // ldkey (Library Doctor checks this library) is added here when a released Library Doctor can do that
  gotify: {name: "Gotify", about: "Problems and requests, sent to your phone", part: alertsPart, said: async () => { const d = await api("settings/alerts"); return [null, d.on ? "Switched on" : ""]; }}};
const CONNICON = {arrs: ["film", "#f0a63a"], bazarr: ["cc", "#6cb4ff"], tmdb: ["star", "#3fd0b6"], sportsdb: ["cup", "#6fcf97"], sportarr: ["cup", "#ffd27a"], ldoctor: ["health", "#ff8a7a"], ldkey: ["lock", "#a594ff"], gotify: ["flag", "#ff8fc8"]};
let connOpen = "";
function setConnections() {
  const states = {}, top = h("div"), names = Object.keys(CONN), say = () => { const got = Object.values(states), bad = got.filter(x => x === false).length, on = got.filter(Boolean).length;
    top.replaceChildren(got.length < names.length ? pageTop("", "link", "Checking your connections…", "This takes a few seconds.") : pageTop(bad ? "bad" : "", bad ? "warn" : on ? "ok" : "link", bad ? `${plural(bad, "connection")} ${bad === 1 ? "needs" : "need"} a look` : on ? `${plural(on, "connection")} working` : "Nothing connected yet", "All of these are optional. Press one to set it up.")); };
  const row = ([k, x]) => {
    const said = h("span.sub.connsaid", {}, "Checking…"), body = h("div.sportset"), box = foldCard({"data-conn": k, open: connOpen === k, ontoggle: () => { if (box.open) fill(); }}, tintIcon(...CONNICON[k]), [h("b", {}, x.name), h("span.sub", {}, x.about), said], body);
    const status = async () => { let ok = null, what = "Couldn't check"; try { [ok, what] = await x.said(); } catch {} said.className = "sub connsaid" + (ok ? " good" : ok === false ? " warn" : ""); said.textContent = ok ? "✓ Connected" + (what ? ": " + what : "") : ok === false ? "✗ " + what : what || "Not connected"; states[k] = ok; say(); };
    const fill = async again => { if (body.dataset.read && !again) return; body.dataset.read = "1"; try { body.replaceChildren(...[await x.part(() => { status(); fill(true); })].flat(3).filter(Boolean).filter((e, i) => i || e.tagName !== "H2")); } catch (e) { delete body.dataset.read; body.replaceChildren(h("p.mut", {}, e.message)); } };
    status(); if (box.open) fill(); return box; };
  say(); return [h("h2", {}, "Connections"), top, h("div.ucards", {}, Object.entries(CONN).map(row))];
}
async function setLive({again}) { return [await liveSettings({again}), h("h2", {}, "Sport"), pickLine("cup", "#6fcf97", "Games, team logos and extra leagues", "They come from TheSportsDB and Sportarr", h("a.btn", {href: "#/settings/connections/sportsdb"}, "Open Connections"))]; }
// one line on a settings page: an icon, what it is, and something to press or pick on the right
function pickLine(ic, color, name, what, el) {
  const t = h("span.dico", {}, icon(ic)); t.style.setProperty("--c", color); if (el.tagName === "SELECT" || el.type === "checkbox") el.setAttribute("aria-label", name);
  return h("div.arow", {}, t, h("div.vwhat", {}, h("b", {}, name), h("small", {}, what)), el);
}
// the first thing on a settings page: how it stands. mood: "" fine, "wants" something waits, "bad" something's wrong
function pageTop(mood, ic, title, sub, el, ...kids) {
  return h("div.dtop", {}, h("div.lline", {}, h("div.dstate" + (mood ? "." + mood : ""), {}, h("span.dmark", {"aria-hidden": "true"}, icon(ic)), h("div", {}, h("b", {}, title), sub ? h("div.sub", {}, sub) : null)), el), kids);
}
const tintIcon = (ic, c) => { const t = h("span.dico", {}, icon(ic)); t.style.setProperty("--c", c); return t; };
const TINTS = ["#a594ff", "#3fd0b6", "#f0a63a", "#6cb4ff", "#ff8fc8", "#6fcf97", "#ff8a7a"];
const faceIcon = (name, n) => { const t = h("span.dico.uface", {"aria-hidden": "true"}, name[0].toUpperCase()); t.style.setProperty("--c", TINTS[n % TINTS.length]); return t; };
const chevron = () => h("span.uchev", {"aria-hidden": "true"}, icon("chev"));
// one of a list you can press open
const foldCard = (attrs, mark, what, ...body) => h("details.person.ucard", attrs, h("summary", {}, mark, h("div.lwhat", {}, what), chevron()), h("div.ubody", {}, body));
// how live TV is doing, first on the page
function liveState(d, t, again) {
  const own = t?.running && d.builtin, down = !!t && !t.running && !d.address, on = own ? t.channels.on : d.channels.filter(c => c.on).length, bad = own ? t.sources.filter(x => x.enabled && x.error) : [], none = !down && (!d.address || own && !t.sources.length), quiet = !none && !on && !down, trouble = down || d.error || bad.length;
  const word = down ? "Live TV has stopped" : none ? "Live TV isn't set up yet" : quiet ? "No channels are switched on yet" : trouble ? "Live TV needs a look" : "Live TV is working";
  const update = h("button", {type: "button", onclick: async () => { update.disabled = true; update.textContent = "Updating…"; try { await api("settings/guide", {}); toast("Channels and guide updated."); } catch (e) { toast(e.message); } again(); }}, "Update now");
  const num = (ic, c, n, name, sub) => { const x = h("span.dico", {}, icon(ic)); x.style.setProperty("--c", c); return h("div.dtile", {}, x, h("div", {}, h("b", {}, n), h("div.dname", {}, name), sub ? h("div.sub", {}, sub) : null)); };
  const max = own ? t.sources.filter(x => x.enabled).reduce((n, x) => n + (x.max || 0), 0) : 0, use = own ? t.sources.reduce((n, x) => n + x.in_use, 0) : 0, un = own ? t.channels.on - t.channels.guided : 0;
  const box = h("div.dtop", {}, h("div.lline", {}, h("div.dstate" + (none || quiet ? ".wants" : trouble ? ".bad" : ""), {}, h("span.dmark", {"aria-hidden": "true"}, icon(none || quiet ? "live" : trouble ? "warn" : "ok")),
      h("div", {}, h("b", {}, word), h("div.sub", {}, down ? "The built-in tuner isn't running. The reason is below." : own && t.busy ? "Updating now…" : none ? t?.running ? "Add your IPTV below, and it appears for everyone." : "Connect Tunerkit below, and it appears for everyone." : d.last ? `Updated ${ago(d.last)}. It updates by itself every hour.` : "Not updated yet."))), none || down ? null : update),
    d.error && !quiet && !none ? h("p.warn", {}, d.error) : null, bad.map(x => h("p.warn", {}, `${x.name}: ${x.error}`)), quiet ? h("p.mut", {}, "Turn on the ones you want under Channels.") : null,
    none || down ? null : h("div.dtiles.t3", {}, num("live", "#ff8a7a", on.toLocaleString(), on === 1 ? "Channel" : "Channels", "Switched on"), own ? num("cal", "#6cb4ff", t.channels.guided.toLocaleString(), "With a TV guide", un ? `${un.toLocaleString()} without one` : on ? "Every one of them" : null) : null,
      own ? num("users", "#3fd0b6", max ? `${use} of ${max}` : String(use), "Connections in use", "Watching and recording both count") : null));
  // while it's fetching channels or a guide, the page keeps itself up to date
  if (own && t.busy) { const look = () => setTimeout(() => { if (!box.isConnected) return; if (document.hidden || settingsBusy()) look(); else again(); }, 4000); look(); }
  return box;
}
async function liveSettings({again}) {
  const d = await api("settings/live"), addr = h("input", {type: "password", autocomplete: "off", required: true, placeholder: "http://…/o/…/playlist.m3u"});
  const tuner = form([field(d.address ? "New Tunerkit address" : "Tunerkit address", addr)], d.address ? "Change address" : "Connect", async () => { await api("settings/tunerkit", {address: addr.value}); await load(); toast("Connected."); again(); });
  const intro = h("p.mut", {}, "In Tunerkit, copy your output's M3U link and paste it here. It's private, so it's never shown again.");
  const t = d.addon ? await api("tuner") : null, addon = t ? tunerPart(again, d, t) : [], state = liveState(d, t, again);
  if (!d.address) return [state, ...addon, h("h2", {}, "Connect Tunerkit"), intro, tuner];
  // which channels people see
  const groups = new Map(); d.channels.forEach(c => { if (!groups.has(c.group)) groups.set(c.group, []); groups.get(c.group).push(c); });
  const total = h("p.mut", {"aria-live": "polite"}), boxes = [], counts = [];
  const count = () => { counts.forEach(f => f()); total.textContent = `${boxes.filter(b => b.i.checked).length} of ${plural(boxes.length, "channel")} shown.`; };
  const lists = [...groups].map(([g, l]) => {
    const all = h("input", {type: "checkbox"}), n = h("span.sub"), mine = l.map(c => { const i = h("input", {type: "checkbox"}); i.checked = c.on; i.onchange = count; const b = {c, i, row: h("label.tick", {}, i, `${c.num} ${c.name}`.trim())}; boxes.push(b); return b; });
    all.onchange = () => { mine.forEach(b => { if (!b.row.hidden) b.i.checked = all.checked; }); count(); };
    counts.push(() => { const on = mine.filter(b => b.i.checked).length; all.checked = on === mine.length; all.indeterminate = on > 0 && on < mine.length; n.textContent = `${on} of ${mine.length} shown`; });
    return {mine, box: h("details.person", {}, h("summary", {}, h("b", {}, g), n), h("div.chans", {}, h("label.tick.all", {}, all, "All of these"), mine.map(b => b.row)))}; });
  const find = h("input", {type: "search", placeholder: "Find a channel", "aria-label": "Find a channel", oninput: () => { const q = find.value.trim().toLowerCase();
    lists.forEach(({mine, box}) => { mine.forEach(b => b.row.hidden = !!q && !b.row.textContent.toLowerCase().includes(q)); const any = mine.some(b => !b.row.hidden); box.hidden = !any; box.open = !!q && any; }); }});
  const chans = form(lists.map(l => l.box), "Save channels", async () => { const hidden = boxes.filter(b => !b.i.checked).map(b => b.c.id); await api("settings", {hidden}); toast("Saved."); again(); }); chans.classList.add("widepanel"); count();
  // recording: saved as it's picked, but anything that deletes recordings by itself asks first
  const r = {...d.dvr}, mins = l => l.map(m => [m, m ? plural(m, "minute") : "On time"]); let sport = d.sport_keep ?? 30, going = Promise.resolve();
  const early = choose(mins([0, 1, 2, 5, 10]), r.early), late = choose(mins([0, 3, 5, 10, 15, 30]), r.late), keep = choose([[0, "Until I delete them"], [7, "7 days"], [30, "30 days"], [90, "90 days"], [365, "A year"]], r.keep), streams = choose([1, 2, 3, 4].map(n => [n, n]), d.streams);
  const sportKeep = choose([[0, "Until I delete them"], [7, "7 days"], [14, "14 days"], [30, "30 days"], [60, "60 days"]], sport), warn = h("div.dagree", {hidden: true, role: "alert"});
  const put = (body, then, el, was) => going = going.then(async () => { try { await api("settings", body); then(); toast("Saved."); } catch (e) { el.value = was(); toast(e.message); } });
  early.onchange = () => put({dvr: {...r, early: +early.value}}, () => r.early = +early.value, early, () => r.early); late.onchange = () => put({dvr: {...r, late: +late.value}}, () => r.late = +late.value, late, () => r.late);
  let most = d.streams; streams.onchange = () => put({streams: +streams.value}, () => most = +streams.value, streams, () => most);
  let asking = 0;            // only the latest question may show: a "yes" must never answer an older one
  const agree = (el, now, what, save) => el.onchange = async () => {
    const n = +el.value, was = now(), mine = ++asking; warn.hidden = true; if (el !== keep) keep.value = r.keep; if (el !== sportKeep) sportKeep.value = sport;
    if (!n || was && n >= was) return save(n);                                   // kept for longer, or for good: nothing is lost
    let old = 0; if (el === keep) try { old = (await api("recordings")).items.filter(i => i.status === "done" && i.stop < Date.now() / 1000 - n * 86400).length; } catch { /* the question still stands */ }
    if (mine !== asking) return;
    warn.replaceChildren(h("div", {}, h("b", {}, `Delete ${what} after ${el.selectedOptions[0].text.toLowerCase()}?`), h("div.sub", {}, `They go for good, watched or not, unless you've pressed Keep on them.${old ? ` ${plural(old, "recording")} would go right away.` : ""}`)),
      h("div.acts", {}, h("button.main", {type: "button", onclick: () => { warn.hidden = true; if (mine === asking) save(n); }}, "Yes, delete them"), h("button.quiet", {type: "button", onclick: () => { warn.hidden = true; el.value = now(); el.focus(); }}, "Cancel")));
    warn.hidden = false; warn.scrollIntoView({block: "nearest"}); };
  agree(keep, () => r.keep, "recordings", n => put({dvr: {...r, keep: n}}, () => r.keep = n, keep, () => r.keep)); agree(sportKeep, () => sport, "sport recordings", n => put({sport_keep: n}, () => sport = n, sportKeep, () => sport));
  const dvr = [h("div.vrows", {}, pickLine("play", "#ff8a7a", "Start early by", "So you don't miss the beginning", early), pickLine("conv", "#ffd27a", "Carry on after by", "For when things run late", late), pickLine("backup", "#6cb4ff", "Keep recordings", "Press Keep on one to hold on to it", keep),
      pickLine("cup", "#6fcf97", "Keep sport recordings", "Live sport, boxing and UFC recorded from TV. Sportarr's folder isn't touched", sportKeep), pickLine("users", "#3fd0b6", "Streams at once", "What your IPTV subscription allows. Watching and recording both count", streams)), warn];
  return [state,
    ...addon, d.builtin ? null : [h("h2", {}, "Choose channels"), h("p.mut", {}, "Untick the ones you don't want. They disappear for everyone, on every device. Anything already set to record on them still records."), find, total, chans],
    d.records ? [h("h2", {}, "Recording"), ...dvr] : null, d.builtin ? null : [h("h2", {}, "Tunerkit"), h("p.mut", {}, "Connected to " + d.address), intro, tuner, h("p.sub", {}, "If you switch to a different Tunerkit, check your booked recordings afterwards.")]];
}
// ---------- the Live TV add-on: the built-in tuner (sources, guides, channels) ----------
function tunerPart(again, live, t) {
  const when = s => s ? ago(s) : "not yet";
  if (!t.running) return [h("h2", {}, "Built-in tuner"), h("p.warn", {}, t.why || "It isn't running. The server's log says why.")];
  const out = [], dot = (ic, c) => { const x = h("span.dico", {}, icon(ic)); x.style.setProperty("--c", c); return x; };
  // where Tellynest's live TV comes from
  const flip = on => sure(on ? "Use the built-in tuner" : "Go back to Tunerkit", on ? "Press again: channels and guide come from here" : "Press again to use Tunerkit",
    async () => { try { await api("tuner/use", {builtin: on}); await load(); toast(on ? "Live TV now comes from the built-in tuner." : "Live TV now comes from Tunerkit."); } catch (e) { toast(e.message); } again(); });
  const other = t.builtin ? (live.address && !live.address.includes("127.0.0.1") ? flip(false) : null) : t.sources.length ? flip(true) : null;
  if (!t.builtin && live.address) out.push(h("h2", {}, "Built-in tuner"), h("p.mut", {}, "Live TV still comes from Tunerkit. Switch when the channels below look right."), other);
  // sources
  const soon = s => s.expires && s.expires * 1000 - Date.now() < 30 * 864e5;            // the last month: worth noticing
  const facts = s => h("dl.facts", {}, [["Streams", s.streams.toLocaleString()], s.enabled ? ["In use", s.max ? `${s.in_use} of ${s.max}` : String(s.in_use)] : null, ["Updated", when(s.last)],
    s.expires ? [s.expires * 1000 < Date.now() ? "Ran out" : "Runs out", new Date(s.expires * 1000).toLocaleDateString([], {day: "numeric", month: "short", year: "numeric"}), soon(s)] : null]
    .filter(Boolean).map(([k, v, warn]) => h(warn ? "div.soon" : "div", {}, h("dt", {}, k), h("dd", {}, v))));
  out.push(h("h2", {}, "Sources"), h("p.mut", {}, "Where your channels come from. Logins are kept on the server and never shown again."),
    t.sources.length ? h("ul.libcards", {}, t.sources.map(s => h(s.enabled ? "li.libcard.source" : "li.libcard.source.isoff", {}, dot("live", "#ff8a7a"), h("div.lwhat", {}, h("div.srcname", {}, h("b", {}, s.name), h(s.enabled ? "span.state.on" : "span.state", {}, s.enabled ? "On" : "Off")),
      h("div.sub", {}, (s.server || "").replace(/^https?:\/\/(www\.)?/, "")), facts(s),
      s.error ? h("div.warn", {}, s.error) : null,
      h("div.acts.cardacts", {}, h("button.quiet", {onclick: async () => { await api(`tuner/sources/${s.id}/refresh`, {}); toast("Updating " + s.name + "…"); }}, "Update"),
        h("button.quiet", {"aria-expanded": "false", onclick: e => { const li = e.currentTarget.closest("li"), f = li.nextElementSibling; e.currentTarget.setAttribute("aria-expanded", String(!f?.matches(".editcard"))); if (f?.matches(".editcard")) f.remove(); else li.after(h("li.editcard", {}, sourceForm(s, again))); }}, "Change"),
        sure("Delete", "Press again: its channels go too", async () => { await api(`tuner/sources/${s.id}/delete`, {}); toast(s.name + " deleted."); again(); })))))) : h("p.mut", {}, "None yet. Add the details your IPTV provider gave you."),
    h("details.person", {open: !t.sources.length}, h("summary", {}, h("b", {}, "Add a source")), sourceForm(null, again)),
    h("details.person", {}, h("summary", {}, h("b", {}, "Import from Tunerkit")), importPart(async () => { await load(); again(); }, t.undo)));
  // guides
  out.push(h("h2", {}, "Guides"), h("p.mut", {}, "What's on, and when. Channels are matched by themselves; fix any that are wrong under Channels."),
    t.guides.length ? h("ul.libcards", {}, t.guides.map(g => h("li.libcard", {}, dot("cal", "#6cb4ff"), h("div.lwhat", {}, h("b", {}, g.name, g.enabled ? "" : " (off)"),
      h("div.sub", {}, [g.server, `${g.channels.toLocaleString()} channels`, `${g.programmes.toLocaleString()} programmes`, `updated ${when(g.last)}`].join(" · ")), g.error ? h("div.warn", {}, g.error) : null),
      h("div.acts", {}, h("button.quiet", {onclick: async () => { await api(`tuner/guides/${g.id}/refresh`, {}); toast("Updating " + g.name + "…"); }}, "Update"),
        sure("Delete", "Press again to delete", async () => { await api(`tuner/guides/${g.id}/delete`, {}); toast(g.name + " deleted."); again(); }))))) : h("p.mut", {}, "No guides yet."),
    h("details.person", {open: !t.guides.length && !!t.sources.length}, h("summary", {}, h("b", {}, "Add a free guide")), freeGuides(t.free, again)),
    h("details.person", {}, h("summary", {}, h("b", {}, "Add a guide by its address")), guideForm(again)));
  // 0.65: a list per country
  if (t.lists.length > 1) {
    const change = async (l, body, said) => { try { await api("tuner/lists/" + l.id, body); toast(said); } catch (e) { toast(e.message); } again(); };
    out.push(h("h2", {}, "Countries"), h("p.mut", {}, "People pick between these at the top of Live TV. The main one is what the home page, Sports and the Apple TV use."),
      h("ul.lines", {}, t.lists.map(l => { const name = h("input", {value: l.name, maxlength: 40, "aria-label": "Name of " + l.name, onchange: () => change(l, {name: name.value}, "Name saved.")});
        const on = h("input", {type: "checkbox", checked: l.on, onchange: () => change(l, {on: on.checked}, on.checked ? l.name + " is shown." : l.name + " is hidden.")});
        return h("li", {}, h("div", {}, name, h("div.sub", {}, plural(l.channels, "channel"))), h("div.acts", {}, l.main ? h("span.sub", {}, "✓ Main") : [h("label.tick", {}, on, "Show"), h("button.quiet", {onclick: () => change(l, {main: true}, l.name + " is the main list now.")}, "Make it the main one")])); })));
  }
  // closed to begin with, as it's long: read when it's opened, and it stays as this device left it
  const none = t.channels.on - t.channels.guided, chans = h("details.person.chanbox", {open: localStorage.chansOpen === "1", ontoggle: () => { localStorage.chansOpen = chans.open ? "1" : ""; if (chans.open && !chans.dataset.read) { chans.dataset.read = "1"; chans.append(...tunerChannels(t)); } }},
    h("summary", {}, h("b", {}, "Choose, number and match channels"), h("span.sub", {}, `${t.channels.on.toLocaleString()} on` + (none ? `, ${none.toLocaleString()} without a guide` : ""))));
  out.push(h("h2", {}, "Channels"), h("p.mut", {}, "Pick which ones people see, give them numbers, and match them to the guide."), chans,
    h("details.person", {}, h("summary", {}, h("b", {}, "Sky Q channel numbers"), h("span.sub", {}, "BBC One on 101, Sky Sports on 401")), skyNumbers(t.sky_undo, again)));
  if (t.builtin && other) out.push(h("h2", {}, "Tunerkit"), h("p.mut", {}, "Live TV comes from the built-in tuner. You can go back to Tunerkit if you need to."), other);
  return out;
}
// 0.64: a Tunerkit backup file. It's looked at first; nothing changes until Import is pressed twice
function importPart(done, undo) {
  const box = h("div", {"aria-live": "polite"}), file = h("input", {type: "file", accept: ".db", "aria-label": "Choose a Tunerkit backup"});
  file.onchange = async () => {
    const x = file.files[0]; if (!x) return; file.disabled = true; box.replaceChildren(h("p.mut", {}, "Sending and checking the file. A big one takes a minute…"));
    try {
      const r = await fetch("/api/tuner/import/file", {method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: x}), d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "That didn't work.");
      const line = choose(d.lineups.map(l => [l.id, `${l.name} (${plural(l.channels, "channel")})`]), d.lineups[0]?.id);
      const go = sure("Import", d.replaces ? `Press again to replace your ${plural(d.replaces, "channel")}` : "Press again to import", async () => {
        go.disabled = true; go.textContent = "Importing…";
        try { const g = await api("tuner/import", {token: d.token, lineup: +line.value}); toast(`Done: ${plural(g.on, "channel")} brought over.`); done(); } catch (e) { box.replaceChildren(h("p.warn", {}, e.message)); } });
      box.replaceChildren(h("p", {}, `Found ${plural(d.sources.length, "source")} (${d.sources.join(", ")}), ${plural(d.on, "channel")} switched on and ${plural(d.guides, "guide")}.`),
        ...(d.files.length ? [h("p.warn", {}, `${d.files.join(", ")} ${d.files.length === 1 ? "reads" : "read"} a file on the Tunerkit machine. Tellynest can't see it, so change its address afterwards.`)] : []),
        ...(d.lineups.length > 1 ? [field(d.lineups.length > 1 ? "Your main list (the others come too)" : "Line-up", line)] : []), ...(d.replaces ? [h("p.warn", {}, "This replaces the live TV set up here. You can undo it afterwards.")] : []), h("div.acts", {}, go));
    } catch (e) { box.replaceChildren(h("p.warn", {}, e.message)); }
    file.disabled = false; file.value = "";
  };
  return h("div.panel", {}, h("p.mut", {}, "In Tunerkit, go to Settings, then Backups, and download the newest one. Choose that file here. Your sources, channels, numbers, groups and guides come over. Accounts, films and recordings don't."),
    h("p.sub", {}, "The file holds your IPTV login, so keep it private and delete it when you're done. Switch Tunerkit off afterwards, or both use up your connections."), field("Backup file", file), box,
    undo ? h("div.acts", {}, h("span.sub", {}, `Imported ${ago(undo)}.`), sure("Undo the import", "Press again to put the old channels back", async () => { try { const g = await api("tuner/import/undo", {}); toast(`Put back: ${plural(g.on, "channel")}.`); done(); } catch (e) { toast(e.message); } })) : null);
}
function sourceForm(s, again) {
  const name = h("input", {required: true, maxlength: 60, value: s ? s.name : ""}), kind = choose([["xtream", "Xtream (server, username, password)"], ["m3u", "M3U playlist address"]], s ? s.kind : "xtream");
  const url = h("input", {type: "url", required: !s, placeholder: s ? "Leave empty to keep " + s.server : "http://…"}), user = h("input", {autocomplete: "off", placeholder: s && s.login ? "Saved: leave empty to keep" : ""}),
    pass = h("input", {type: "password", autocomplete: "new-password", placeholder: s && s.login ? "Saved: leave empty to keep" : ""}), most = choose([[0, "No limit"], 1, 2, 3, 4, 5, 6, 8, 10].map(x => Array.isArray(x) ? x : [x, String(x)]), s ? s.max : 2),
    groups = h("input", {maxlength: 600, value: s ? s.groups : "", placeholder: "e.g. UK*, Sports*"}), on = h("input", {type: "checkbox", checked: s ? s.enabled : true});
  const logins = [field("Username", user), field("Password", pass)], showLogins = () => logins.forEach(l => l.hidden = kind.value !== "xtream"); kind.onchange = showLogins; showLogins();
  if (s) kind.disabled = true;
  return form([field("Name", name), field("Kind", kind), field(s ? "New address" : "Address", url), ...logins, field("Connections your account allows at once", most),
    field("Only these groups (leave empty for all)", groups), h("label.tick", {}, on, "Switched on")], s ? "Save" : "Add and update", async () => {
    const r = await api("tuner/sources", {id: s ? s.id : null, name: name.value, kind: kind.value, url: url.value, username: user.value, password: pass.value, max_streams: +most.value, enabled: on.checked, groups: groups.value});
    if (r.on) await load(); toast(s ? "Saved. Updating…" : `Added${r.guide ? ", with its TV guide" : ""}. Its channels arrive in a minute or two, switched off: turn on the ones you want.`); again(); });
}
// Sky Q's numbers, from Sky's own TV guide. It shows what would change first; nothing moves until that's pressed
function skyNumbers(undone, again) {
  const box = h("div", {"aria-live": "polite"}), num = n => n == null ? "no number" : String(n);
  const line = (a, b, sub) => h("li", {}, h("div", {}, h("b", {}, a), sub ? h("div.sub", {}, sub) : null), h("span", {}, b));
  const more = (what, l) => l.length ? h("details.person", {}, h("summary", {}, h("b", {}, what), h("span.sub", {}, l.length.toLocaleString())), h("ul.lines", {}, l.map(x => line(x.name, num(x.number))))) : null;
  const check = h("button.main", {type: "button", onclick: async () => {
    check.disabled = true; box.replaceChildren(h("p.mut", {}, "Reading Sky's channel list…"));
    try {
      const p = await api("tuner/skyq/check", {}), n = p.changes.length;
      const use = h("button.main", {type: "button", onclick: async () => { use.disabled = true;
        try { const r = await api("tuner/skyq/apply", {sig: p.sig}); await load(); toast(`${plural(r.changed, "number")} changed.`); again(); } catch (e) { box.replaceChildren(h("p.warn", {}, e.message)); } }}, `Change ${plural(n, "number")}`);
      box.replaceChildren(...[p.note ? h("p.warn", {}, `${p.note} This uses the list read ${ago(p.fetched)}.`) : null,
        h("p", {}, !p.matched ? "None of your channels are on Sky's list." : n ? `${p.same ? plural(p.same, "channel") + " already right. " : ""}${plural(n, "number")} would change:` : `Nothing to change: all ${plural(p.matched, "channel")} on Sky's list already ${p.matched === 1 ? "has its" : "have their"} Sky number.`),
        n ? h("ul.lines", {}, p.changes.map(x => line(x.name, `${num(x.old)} → ${x.new}`, x.aside ? "Moves out of the way: Sky uses its number for another channel" : null))) : null, n ? h("div.acts", {}, use) : null,
        more("Not on Sky's list, so they stay as they are", p.left), more("On Sky, but not switched on here", p.missing)].filter(Boolean));
    } catch (e) { box.replaceChildren(h("p.warn", {}, e.message)); }
    check.disabled = false; }}, "Check my channels");
  return h("div.panel", {}, h("p.mut", {}, "Gives your channels the numbers they have on Sky Q. The numbers come from Sky's own TV guide, for the London area. You see every change before anything moves."), h("div.acts", {}, check), box,
    undone ? h("div.acts", {}, h("span.sub", {}, `Numbers changed ${ago(undone)}.`), sure("Undo", "Press again to put the old numbers back", async () => { try { const r = await api("tuner/skyq/undo", {}); await load();
      toast(`${plural(r.changed, "number")} put back.` + (r.left ? ` ${r.left} left alone, as they've changed since.` : "")); } catch (e) { toast(e.message); } again(); })) : null);
}
// the same free guides by country as Tunerkit has: pick one, nothing to type
function freeGuides(list, again) {
  const where = choose([["", "Choose a country"], ...list.map((x, i) => [i, x.country])], ""), which = h("select"), whichF = field("Guide", which);
  const box = form([h("p.sub", {}, "It only fills in channels that have no guide yet. Ones that are matched already stay as they are."), field("Country", where), whichF], "Add this guide", async () => {
    if (where.value === "") throw new Error("Choose a country first.");
    const g = await api("tuner/guides/free", {url: which.value}); toast(`${g.name} added. Reading it takes a minute or two.`); again(); });
  const go = box.querySelector("button.main"), pick = () => { const l = where.value === "" ? [] : list[+where.value].guides, left = l.find(g => !g.have);
    which.replaceChildren(...l.map(g => h("option", {value: g.url, disabled: g.have, selected: g === left}, g.name + (g.have ? " (added)" : "")))); whichF.hidden = !l.length; go.disabled = !!l.length && !left; };
  where.onchange = pick; pick(); return box;
}
function guideForm(again) {
  const name = h("input", {required: true, maxlength: 60}), url = h("input", {type: "url", required: true, placeholder: "http://…/guide.xml.gz"});
  return form([field("Name", name), field("Address", url)], "Add and update", async () => { await api("tuner/guides", {name: name.value, url: url.value}); toast("Added. Reading the guide…"); again(); });
}
function tunerChannels(t) {
  let rows0 = [];
  const st = {show: "on", q: "", start: 0, group: null}, list = h("ul.lines.tunerch"), more = h("button.quiet", {hidden: true, onclick: () => { st.start += 200; draw(true); }}, "Show more");
  const press = k => tabs.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.k === k)));
  const tabs = h("div.chips", {}, [["groups", "Groups"], ["on", `On (${t.channels.on})`], ["noguide", `No guide (${t.channels.on - t.channels.guided})`], ["off", "Off"]].map(([k, n]) =>
    h("button", {type: "button", "data-k": k, "aria-pressed": String(k === st.show), onclick: () => { st.show = k; st.start = 0; st.group = null; press(k); draw(); }}, n)));
  const groupRow = g => {
    const first = h("input.chnum", {type: "number", min: 1, step: 1, placeholder: "From", "aria-label": "First number for " + (g.group || "no group")});
    const act = async body => { try { toast((await api("tuner/groups", {group: g.group, ...body})).msg); draw(); } catch (e) { toast(e.message); } };
    return h("li", {}, h("div", {}, h("button.linkish", {onclick: () => { st.show = "all"; st.group = g.group; st.start = 0; press(""); draw(); }}, h("b", {}, g.group || "No group")),
        h("div.sub", {}, `${g.on} of ${plural(g.total, "channel")} on`)),
      h("div.acts", {}, g.on < g.total ? h("button.quiet", {onclick: () => act({action: "on"})}, "All on") : null, g.on ? h("button.quiet", {onclick: () => act({action: "off"})}, "All off") : null,
        g.on ? h("form.inline", {onsubmit: e => { e.preventDefault(); if (+first.value) act({action: "number", start: +first.value}); }}, first, h("button.quiet", {}, "Number")) : null));
  };
  const find = h("input", {type: "search", placeholder: "Find a channel or group", "aria-label": "Find a channel or group"}); let wait;
  find.oninput = () => { clearTimeout(wait); wait = setTimeout(() => { st.q = find.value; st.start = 0; draw(); }, 300); };
  const change = async (c, body, said) => { try { await api(`tuner/channels/${c.id}`, body); if (said) toast(said); } catch (e) { toast(e.message); } };
  const row = c => {
    const on = h("input", {type: "checkbox", checked: !!c.enabled, "aria-label": "Show " + c.name}), num = h("input.chnum", {type: "number", min: 0, step: "any", value: c.number ?? "", "aria-label": "Number for " + c.name});
    on.onchange = () => change(c, {enabled: on.checked}, on.checked ? c.name + " switched on." : c.name + " switched off.");
    num.onchange = () => change(c, num.value === "" ? {clear_number: true} : {number: +num.value}, "Number saved.");
    const pick = h("div.guidepick", {hidden: true}), guideB = h("button.quiet", {onclick: () => { pick.hidden = !pick.hidden; if (!pick.hidden) finder(c, pick, li); }}, c.guide ? "Change guide" : "Find guide");
    const li = h("li", {}, h("label.tick", {}, on), num, h("div", {}, h("b", {}, c.name), h("div.sub", {}, [c.group_title, c.guide ? `Guide: ${c.guide}${c.epg_manual ? " (picked)" : ""}` : "No guide"].filter(Boolean).join(" · ")), pick), h("div.acts", {}, guideB));
    return li;
  };
  const draw = async (append) => {
    if (st.show === "groups") {
      const q = st.q.trim().toLowerCase(), l = (await api("tuner/groups")).filter(g => !q || g.group.toLowerCase().includes(q));
      list.replaceChildren(...(l.length ? l.map(groupRow) : [h("li.mut", {}, "No groups here.")])); more.hidden = true; return;
    }
    const d = await api(`tuner/channels?show=${st.show}&q=${encodeURIComponent(st.q)}&start=${st.start}` + (st.group != null ? `&group=${encodeURIComponent(st.group)}` : ""));
    if (st.group != null && !append) rows0 = [h("li.mut", {}, h("b", {}, st.group || "No group"), " · ", h("button.linkish", {onclick: () => { st.show = "groups"; st.group = null; press("groups"); draw(); }}, "Back to groups"))]; else rows0 = [];
    const rows = d.rows.map(row); if (append) list.append(...rows); else list.replaceChildren(...rows0, ...(rows.length ? rows : [h("li.mut", {}, "No channels here.")])); more.hidden = !d.more;
  };
  draw();
  return [h("p.mut", {}, "Groups come from your provider: switch a whole group on or off, or number it in one go. Ticked channels are shown to everyone, on every device. Set their numbers, and pick the right guide for any that's wrong or missing. Anything already set to record still records."), tabs, find, list, more];
}
function finder(c, box, li) {
  const q = h("input", {type: "search", value: c.name, "aria-label": "Search the guides"}), res = h("ul.lines");
  const go = async () => { const l = await api("tuner/guide-search?q=" + encodeURIComponent(q.value)); res.replaceChildren(...(l.length ? l.map(g => h("li", {}, h("div", {}, h("b", {}, g.display_name), h("div.sub", {}, [g.guide, g.now ? "On now: " + g.now : null].filter(Boolean).join(" · "))),
    h("div.acts", {}, h("button", {onclick: async () => { try { await api(`tuner/channels/${c.id}/guide`, {source_id: g.source_id, xml_id: g.xml_id}); toast(`${c.name} now uses ${g.display_name}.`); c.guide = g.display_name; c.epg_manual = 1; box.hidden = true; li.querySelector(".sub").textContent = `${c.group_title} · Guide: ${g.display_name} (picked)`; } catch (e) { toast(e.message); } }}, "Use this")))) : [h("li.mut", {}, "Nothing found. Try fewer words.")])); };
  let wait; q.oninput = () => { clearTimeout(wait); wait = setTimeout(go, 300); };
  box.replaceChildren(q, res, c.guide ? h("button.quiet", {onclick: async () => { await api(`tuner/channels/${c.id}/guide`, {clear: true}); toast("Guide taken off " + c.name + "."); box.hidden = true; }}, "No guide for this channel") : ""); go();
}
const info = rows => h("ul.lines", {}, rows.map(([a, b]) => h("li", {}, h("div", {}, h("b", {}, a), h("div.sub", {}, b)))));
async function setVideo() {
  const d = await api("settings"), c = d.convert, rate = {low: .6, high: 1.5}[d.encode.rate] || 1, NAME = {2160: "4K", 1080: "1080p", 720: "720p", 480: "480p"};
  const hour = k => { const n = ({1080: 8000, 720: 4000, 480: 1500}[k] * rate + 192) * 3600 / 8e6; return `about ${n < 1 ? n.toFixed(1) : Math.round(n)} GB an hour`; };       // what the server makes when it converts, with the sound
  const top = () => c.quality || 2160, rows = [];
  const save = async (x, then) => { try { await api("settings", x); then(); toast("Saved. It's used from the next thing they play."); load().catch(() => {}); } catch (e) { toast(e.message); } draw(); };
  const draw = () => { most.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(+b.dataset.v === c.quality))); rows.forEach(r => r()); };
  const big = (v, name, what, sub) => h("button.vpick", {type: "button", "data-v": v, onclick: () => { if (c.quality !== v) save({convert: {...c, quality: v}}, () => c.quality = v); }}, h("b", {}, name), h("span", {}, what), h("small", {}, sub));
  const most = h("div.vpicks", {role: "group", "aria-label": "Highest quality"}, big(0, "Original", "As it was made, up to 4K", "Least work for the server"), big(1080, "1080p", "Full HD", "4K is converted, " + hour(1080)), big(720, "720p", "Good on a phone or small TV", "Bigger ones are converted, " + hour(720)), big(480, "480p", "For very slow internet", "Bigger ones are converted, " + hour(480)));
  // one device: what it gets, and the choices. Anything above the limit at the top of the page can't be picked, and says so
  const row = (ic, color, name, about, now, pick, list) => {
    const [b, box] = tip(name, ...about), says = h("small", {"aria-live": "polite"}), t = h("span.dico", {}, icon(ic)); t.style.setProperty("--c", color);
    const bs = list.map(([v]) => h("button", {type: "button", onclick: e => { if (e.currentTarget.getAttribute("aria-pressed") !== "true") pick(v); }}, NAME[v]));
    rows.push(() => { const v = now(), held = v > top(), gets = held ? list.find(([x]) => x <= top())?.[0] ?? v : v;
      bs.forEach((x, i) => { x.setAttribute("aria-pressed", String(list[i][0] === gets)); x.disabled = list[i][0] > top(); x.title = x.disabled ? "Above the highest quality" : ""; });
      says.textContent = held ? `Held to ${NAME[top()]} by the highest quality above.` : list.find(([x]) => x === v)?.[1] || ""; });
    return h("div.vrow", {}, t, h("div.vwhat", {}, h("div.opthead", {}, h("b", {}, name), b), says), h("div.seg", {role: "group", "aria-label": name}, bs), box); };
  const less = [[1080, "Full HD."], [720, "About half the data of 1080p."], [480, "The smallest, for very slow connections."]];
  const reach = (ic, color, name, about, k, list) => row(ic, color, name, about, () => d.reach[k], v => save({reach: {...d.reach, [k]: v}}, () => d.reach[k] = v), list);
  const out = [h("h2", {}, "Picture quality"), h("p.mut", {}, "The best picture anyone gets. Original is right for most homes: it looks best, and most devices play it without converting."), most,
    d.gpu ? null : h("p.sub", {}, "This server has no graphics card, so converting is done by its processor. It's slower, most of all with 4K."),
    h("h2", {}, "What each device gets"), h("p.mut", {}, "Pick a smaller picture for a device if it stutters or uses too much data."),
    h("div.vrows", {}, reach("devices", "#6cb4ff", "Apple TV app", ["The app shows the original picture, HDR included, when the TV can show it."], "tv", [[2160, "The original, 4K and HDR included."], ...less]),
      reach("phone", "#3fd0b6", "Browsers, phones and AirPlay", ["A browser that can't play the original gets a converted one, which is never bigger than 1080p."], "web", [[2160, "The original when the browser can play it. Otherwise converted, up to 1080p."], ...less]),
      reach("cast", "#ff8fc8", "Chromecast", ["Every Chromecast can show 1080p without HDR, so that's the most it gets."], "cast", [[1080, "Full HD, without HDR."], ...less.slice(1)]),
      row("globe", "#f0a63a", "Away from home", ["For everything watched away from home, on any device. It goes out through your broadband's upload.", "This is the same setting as on the Anywhere Access page, which can work out what your upload can take."], () => d.encode.away, v => save({encode: {...d.encode, away: v}}, () => d.encode.away = v),
        [[2160, "The same as at home. Allow about 30 Mbit/s of upload for each person."], ...less])),
    h("p.sub", {}, "Live TV isn't changed by the device choices.")];
  draw(); return out;
}
async function setAudio() {
  const d = await api("settings"), a = d.audio, L = d.language_choices, picks = h("div.vpicks.two", {role: "group", "aria-label": "Sound on TVs"}), gets = h("div.vrows", {}), sums = h("p.asum", {"aria-live": "polite"});
  let going = Promise.resolve();
  // saved as it's picked, one after another; if it isn't saved, it goes back
  const save = (part, said) => { const was = {...a}; Object.assign(a, part); draw(); const all = {...a};
    going = going.then(async () => { try { await api("settings", {audio: all}); toast(said); } catch (e) { Object.assign(a, was); draw(); toast(e.message); } }); };
  const big = (on, name, what, sub) => h("button.vpick", {type: "button", "data-on": String(on), onclick: () => { if (a.surround !== on) save({surround: on}, "Saved. It's used from the next thing you play."); }}, h("b", {}, name), h("span", {}, what), h("small", {}, sub));
  picks.append(big(true, "Surround", "5.1 sound on TVs that can play it", "Right for most homes, with or without a soundbar"), big(false, "Stereo", "Two speakers, everywhere", "Pick this if your TV or soundbar goes quiet or crackles"));
  const line = (ic, color, name, what, now) => { const t = h("span.dico", {}, icon(ic)); t.style.setProperty("--c", color); return h("div.arow", {}, t, h("div.vwhat", {}, h("b", {}, name), h("small", {}, what)), h("span.chip", {}, now)); };
  const pick = (ic, color, name, what, el) => { const t = h("span.dico", {}, icon(ic)); t.style.setProperty("--c", color); el.setAttribute("aria-label", name); return h("div.arow", {}, t, h("div.vwhat", {}, h("b", {}, name), h("small", {}, what)), el); };
  const lang = choose([...L, ["file", "Whatever the film starts with"]], a.lang), subs = choose([["off", "Off"], ["foreign", "Only when it's in another language"], ["always", "Always on"]], a.subs), sl = choose(L, a.sublang), people = "Saved. It's for people who join from now on.";
  lang.onchange = () => save({lang: lang.value}, people); subs.onchange = () => save({subs: subs.value}, people); sl.onchange = () => save({sublang: sl.value}, people);
  const slRow = pick("cc", "#ffd27a", "Subtitle language", "Used when there are subtitles in it", sl), called = v => (L.find(([k]) => k === v) || [v, v])[1];
  function draw() {
    picks.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String((b.dataset.on === "true") === a.surround)));
    gets.replaceChildren(line("devices", "#6cb4ff", "Apple TV", a.surround ? "Dolby Digital as it is. Other surround is turned into 5.1." : "Everything is turned into stereo.", a.surround ? "Surround" : "Stereo"), line("phone", "#3fd0b6", "Browsers and phones", "Always two speakers, or your headphones.", "Stereo"), line("cast", "#ff8fc8", "Chromecast", "The same as browsers.", "Stereo"));
    lang.value = a.lang; subs.value = a.subs; sl.value = a.sublang; slRow.hidden = a.subs === "off";
    sums.textContent = "Someone new hears " + (a.lang === "file" ? "whatever language the film starts with" : called(a.lang) + " when the film has it") + (a.subs === "off" ? ", without subtitles." : a.subs === "always" ? `, always with ${called(a.sublang)} subtitles.` : `, with ${called(a.sublang)} subtitles only when it's in another language.`);
  }
  draw();
  return [h("h2", {}, "Surround sound"), h("p.mut", {}, "How films and shows sound on your TVs."), picks, h("h3.dayhead", {}, "What each device gets"), gets,
    h("h2", {}, "Languages for new people"), h("p.mut", {}, "What someone starts with when you invite them. They can change it themselves, so nothing changes for people who are here already."),
    h("div.vrows", {}, pick("audio", "#3fd0b6", "Sound", "The language they hear first", lang), pick("cc", "#a594ff", "Subtitles", "When they come on by themselves", subs), slRow), sums];
}
// an (i) that opens its explanation underneath: works with a finger, a mouse and the keyboard
let tips = 0;
function tip(name, ...text) {
  const id = "tip" + ++tips, box = h("div.tipbox", {id, hidden: true}, text.map(t => h("p", {}, t)));
  const b = h("button.tip", {type: "button", "aria-label": "About: " + name, "aria-expanded": "false", "aria-controls": id, onclick: () => { box.hidden = !box.hidden; b.setAttribute("aria-expanded", String(!box.hidden)); }}, "i");
  return [b, box];
}
// one setting: its name, an (i), what the choice means in a line, and the choices. Saved as soon as it's picked
function optRow(name, about, now, pick, list) {
  const [b, box] = tip(name, ...about), says = h("small", {"aria-live": "polite"});
  const bs = list.map(([v, label]) => h("button", {type: "button", onclick: async () => { if (now() !== v) { await pick(v); draw(); } }}, label));
  const draw = () => { bs.forEach((x, i) => x.setAttribute("aria-pressed", String(list[i][0] === now()))); says.textContent = (list.find(([v]) => v === now()) || list[0])[2]; };
  draw();
  return h("div.opt", {}, h("div.opthead", {}, h("b", {}, name), b), says, h("div.seg", {role: "group", "aria-label": name}, bs), box);
}
// the same on one line: the name and what it means on the left, the choices on the right
const optLine = (...x) => { const o = optRow(...x); o.classList.add("line"); return o; };
// 0.70: Pack for a trip, on the Transcoding page
function tripSettings(d, x) {
  const p = d.pack, on = h("input", {type: "checkbox", "aria-label": "Let people pack for a trip"}); on.checked = !!p.on;
  const save = async change => { const was = {...p}; Object.assign(p, change); try { await api("settings", {pack: p}); toast("Saved."); load().catch(() => {}); return true; } catch (e) { Object.assign(p, was); toast(e.message); return false; } };
  on.onchange = async () => { if (!await save({on: +on.checked})) on.checked = !!p.on; more.hidden = !p.on || !!x.why; };
  const row = (name, about, k, list) => optLine(name, about, () => p[k], v => save({[k]: v}), list), size = l => l.map(([v, s]) => [v, v >= 1000 ? "1 TB" : v + " GB", s]);
  const more = h("div", {hidden: !p.on || !!x.why});           // no use while nobody can pack
  const part = p.all ? Math.min(100, x.used / (p.all * 1e9) * 100) : 0;
  const out = [h("h2", {}, "Pack for a trip"), h("p.mut", {}, "People can download films and episodes to watch without internet. They're made one at a time, and wait whenever someone's video needs converting."),
    h("div.switchrow", {}, h("div", {}, h("b", {}, "Let people pack for a trip"), h("small", {}, x.why && p.on ? x.why : x.files || x.waiting ? `${plural(x.files, "file")} ready${x.waiting ? `, ${x.waiting} to make` : ""}, ${gb(x.used)} in all.` : "Nothing is packed at the moment.")), on), more];
  more.append(...[x.used ? h("div.dbar", {}, h("div.meter", {}, h("i", {"width%": part}))) : null,
    row("Room for each person", ["How much one person can have packed at once.", "50 GB is about 28 hours at 720p, or 70 hours at 480p."], "each", size([[20, "About 11 hours at 720p."], [50, "About 28 hours at 720p."], [100, "About 55 hours at 720p."], [200, "About 110 hours at 720p."]])),
    row("Room for everyone together", ["Packing also stops when the disk has less than 50 GB free."], "all", size([[100, "Everyone's packed files together."], [200, "Everyone's packed files together."], [500, "Everyone's packed files together."], [1000, "Everyone's packed files together."]])),
    row("Keep them for", ["After this, packed files are deleted by themselves. Your own films and shows are never touched."], "keep", [7, 14, 30].map(n => [n, `${n} days`, `Deleted ${n} days after they're made.`]))].filter(Boolean));
  return out;
}
async function setConvert({again}) {
  const d = await api("settings"), c = d.convert, e = d.encode, usual = d.encode_usual, card = d.gpu ? d.gpu.replace("NVIDIA GeForce ", "") : null;
  const save = async (key, change, msg) => {
    const old = key === "encode" ? e : c, was = {...old}; Object.assign(old, change);
    try { await api("settings", {[key]: old}); toast(msg || "Saved. It's used from the next thing you play."); load().catch(() => {}); return true; } catch (x) { Object.assign(old, was); toast(x.message); return false; } };
  const row = (name, about, key, item, list) => optLine(name, about, () => (key === "encode" ? e : c)[item], v => save(key, {[item]: v}), list);

  // now: redrawn by itself every few seconds, without touching the choices below
  const nowBox = h("div"), room = h("div");
  const draw = x => {
    const conv = x.rows.filter(r => !r.copy), same = x.rows.length - conv.length, busy = conv.length;
    const how = r => [r.user, `${r.height}p at about ${(r.kbps / 1000).toFixed(1)} Mbit/s`, HOW[r.engine] || "starting"].filter(Boolean).join(" · ");
    const bar = (name, said, part, sub) => h("div.dbar", {}, h("div.dline", {}, h("span", {}, name), h("b", {}, said)), part == null ? null : h("div.meter" + (part >= 95 ? ".full" : ""), {}, h("i", {"width%": Math.max(0, Math.min(100, part))})), sub ? h("div.sub", {}, sub) : null);
    nowBox.replaceChildren(...[
      h("div.dstate" + (busy ? ".wants" : ""), {}, h("span.dmark", {"aria-hidden": "true"}, icon(busy ? "conv" : "ok")), h("div", {}, h("b", {}, busy ? `${plural(busy, "video")} being converted` : "Nothing is being converted"),
        h("div.sub", {}, same ? `${busy ? same + " more" : plural(same, "video")} playing as the original, which is no work for the server` : busy ? "It stops by itself when they stop watching" : "Nobody needs it at the moment"))),
      busy ? h("ul.dneeds", {}, conv.map(r => h("li.cnow", {}, h("div", {}, h("b", {}, r.what || "Starting…"), h("div.sub", {}, how(r)), r.why ? h("div.sub", {}, "Why: " + r.why) : null,
        r.ahead == null ? null : h("div.meter", {}, h("i", {"width%": Math.min(100, 100 * r.ahead / e.ahead)})), r.ahead == null ? null : h("div.sub", {}, `${r.ahead} seconds ahead${r.resting ? ", resting" : ""}`))))) : null,
      h("div.dbars.cbars", {}, x.gpu ? bar("Graphics card", `${x.gpu.use ?? 0}%`, x.gpu.use ?? 0, [card, x.gpu.temp != null ? x.gpu.temp + "°C" : null].filter(Boolean).join(", ")) : bar("Graphics card", "None", null, "The processor does the converting"),
        bar("Processor", `${x.load}%`, x.load, x.load > 100 ? "Busy: more to do than it can manage at once" : "Everything on the server"), bar("Temporary space", gb(x.space.free) + " free", null, x.space.used ? small(x.space.used) + " in use now" : "Empty now"))].filter(Boolean));
    room.replaceChildren(info([["Temporary folder", `${x.space.folder} inside Tellynest's container. It's set when Tellynest is installed, and it empties itself when a video stops.`]]));
  };
  const first = await api("settings/converting"), pks = first.packs; draw(first);
  const timer = setInterval(async () => {
    if (!nowBox.isConnected) return clearInterval(timer);
    if (!document.hidden) try { draw(await api("settings/converting")); } catch { /* next time */ } }, 5000);

  // how good the converted picture is
  const hour = k => { const g = (8000 * k + 192) * 3600 / 8e6; return `About ${g.toFixed(1)} GB an hour in 1080p`; };
  const rates = h("div.vpicks.three", {role: "group", "aria-label": "Quality when converting"}, [["low", "Save data", "For slow connections", .6], ["normal", "Normal", "Right for most people", 1], ["high", "High", "The cleanest picture, for fast connections", 1.5]].map(([k, name, what, x]) =>
    h("button.vpick", {type: "button", "data-k": k, onclick: async () => { if (e.rate !== k) { await save("encode", {rate: k}); rated(); } }}, h("b", {}, name), h("span", {}, what), h("small", {}, hour(x)))));
  const rated = () => rates.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.k === e.rate))); rated();
  const [rateB, rateBox] = tip("Quality when converting", "More data gives a cleaner picture, mostly in fast or dark scenes. It also needs a faster connection.", "A film that plays as the original isn't changed by this. Live TV is always converted, so it is. HDR channels on an Apple TV stay as they are.");

  // the looks, on a picture from one of their own films
  const LOOK = [["natural", "Natural", "Softest, and a little dark"], ["bright", "Brighter", "Easier to see in a light room"], ["rich", "Richer", "Bright, with stronger contrast and colour"]];
  const looks = h("div.hdrlooks", {role: "group", "aria-label": "HDR look"}, LOOK.map(([k, name, what]) => h("button", {type: "button", "data-k": k, onclick: async () => { if (e.look !== k) { await save("encode", {look: k}); mark(); } }}, h("span.shot"), h("b", {}, name), h("small", {}, what))));
  const mark = () => looks.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.k === e.look))); mark();
  const from = h("small", {"aria-live": "polite"}, "Making sample pictures…"), other = h("button.quiet", {type: "button", hidden: true, onclick: () => shots(true)}, "Try another film");
  const shots = async another => {
    other.disabled = true; from.textContent = "Making sample pictures…";
    try {
      const {looks: s} = await api("settings/looks", {another});
      if (s) looks.querySelectorAll("button").forEach(b => b.querySelector(".shot").replaceChildren(h("img", {src: `/api/settings/looks/${s.id}/${b.dataset.k}.jpg`, alt: ""})));
      else looks.classList.add("plain");
      from.textContent = s ? `Sample: ${s.film}` : "Sample pictures appear here when you have an HDR film."; other.hidden = !s;
    } catch (x) { from.textContent = x.message; other.hidden = false; }
    other.disabled = false;
  };
  shots(false);
  const [lookB, lookBox] = tip("HDR on ordinary screens", "HDR films hold brighter light and more colour than an ordinary screen can show, so they're squeezed to fit. This picks how.", "Screens that can show HDR, like an Apple TV on an HDR telly, get the original and never use this.");

  // never convert
  const never = h("input", {type: "checkbox", id: "never"}); never.checked = !!e.never;
  never.onchange = async () => { if (!await save("encode", {never: +never.checked}, never.checked ? "Films and shows won't be converted now." : "Converting is back on.")) never.checked = !!e.never; };
  const [neverB, neverBox] = tip("Never convert films and shows", "Everything plays as the original or not at all. It saves the most power, but some browsers, phones and Chromecasts will say they can't play a film.",
    "Picking 720p or 480p and subtitles that are pictures both need converting, so they aren't offered while this is on. Live TV still works, as it's always converted.");

  // the test
  const out = h("div", {"aria-live": "polite"}), go = h("button.main", {type: "button", onclick: async () => {
    go.disabled = true; out.replaceChildren(h("p.mut", {}, "Testing. It takes up to a minute…"));
    try {
      const r = await api("settings/converting/test", {});
      const line = (name, v) => h("li", {}, h("div", {}, h("b", {}, name), h("div.sub", {}, v == null ? "There isn't one that Tellynest can use." : !v ? "It didn't work. The server's log says why." : v < 1.5 ? `Only ${v} times faster than watching, so videos may stop to load.` : `Converts ${v} times faster than you watch.`)),
        h("span", {class: v == null ? "sub" : v >= 1.5 ? "good" : "warn"}, v == null ? "None" : v >= 1.5 ? "Working" : v ? "Slow" : "Not working"));
      out.replaceChildren(h("ul.lines", {}, line("Graphics card" + (card ? ` (${card})` : ""), r.gpu), line("Processor", r.cpu)), h("p.sub", {}, "Measured on a 1080p video. 4K and HDR films are several times more work."));
    } catch (x) { out.replaceChildren(h("p.warn", {}, x.message)); }
    go.disabled = false; }}, "Test converting");

  const reset = sure("Put it all back to normal", "Press again to put it back", async () => {
    try { await api("settings", {encode: {...usual, away: e.away}, convert: {...c, most: 2, engine: "auto"}}); load().catch(() => {}); toast("Converting is back to normal."); again(); } catch (x) { toast(x.message); } });
  return [
    h("h2", {}, "Converting now"), nowBox, h("p.sub", {}, "Films and shows play as they are when a device can show them. When it can't, Tellynest converts them as you watch."),

    h("h2", {}, "Picture"),
    h("div.opt", {}, h("div.opthead", {}, h("b", {}, "Quality when converting"), rateB), rateBox, rates),
    h("div.opt", {}, h("div.opthead", {}, h("b", {}, "HDR on ordinary screens"), lookB), lookBox, looks, h("div.lookfoot", {}, from, other)),

    ...tripSettings(d, pks),

    ...advanced("Which chip does the converting, how many at once, how far it gets ahead, never converting, and a speed test", e.cpu_most !== usual.cpu_most || e.ahead !== usual.ahead || e.never !== usual.never || c.most !== 2 || c.engine !== "auto", [
    h("h2", {}, "Speed and limits"),
    !card ? h("div.opt.line", {}, h("div.opthead", {}, h("b", {}, "Convert with")), h("small", {}, "No graphics card was found, so the processor does it."), h("span.chip", {}, "Processor")) : row("Convert with", ["A graphics card does this many times faster than the processor. If it can't manage a film, the processor takes over by itself.", "Even with a graphics card, the colours of an HDR film are worked out by the processor."], "convert", "engine",
      [["auto", card || "Graphics card", "The graphics card, with the processor as a backup."], ["cpu", "Processor only", "Slower. 4K films may stop to load."]]),
    row("Films and shows at once", ["How many can be converted at the same time. The next person is asked to wait.", "Films playing as the original don't count, and live TV has its own limit on the Live TV & DVR page."], "convert", "most",
      [1, 2, 3, 4].map(n => [n, String(n), n === 1 ? "One film or show converted at a time." : `Up to ${n} films or shows converted at the same time.`])),
    row("Of those, by the processor", ["Used when there's no graphics card, or when the card can't manage a film. A lower number keeps the rest of the server quick."], "encode", "cpu_most",
      [[0, "Same", "No lower limit for the processor."], ...[1, 2, 3].map(n => [n, String(n), `The processor converts ${n} at most.`])]),
    row("Get ahead by", ["Tellynest converts faster than you watch, then rests. Getting further ahead copes better with a busy server, but it's wasted work if you stop early.", "It needs a little more temporary space. Films and shows only, as live TV can't be made early."], "encode", "ahead",
      [[30, "30 sec", "Least work. Fine when the server is quiet."], [60, "1 min", "Right for most people."], [120, "2 min", "Safer when the server is often busy."], [300, "5 min", "The most cover, and the most temporary space."]]),
    h("div.opt", {}, h("div.switchrow", {}, h("div", {}, h("div.opthead", {}, h("label", {for: "never"}, h("b", {}, "Never convert films and shows")), neverB), h("small", {}, "Play the original, or say it can't be played.")), never), neverBox),


    h("h2", {}, "Check it works"), h("p.mut", {}, "Converts a short test video with the graphics card and the processor, and tells you how fast each one is."), h("div.acts", {}, go), out, room,

    h("h2", {}, "Good to know"), h("details.lrest", {}, h("summary", {}, "What converting never changes"), info([["Apple TV app", "Films and shows it can play go out as the original: 4K, HDR10, HLG, Dolby Vision and Dolby sound, untouched."], ["Your files", "Converting makes a temporary copy as you watch. The film itself is never altered."], ["Sound", "Surround sound has its own setting on the Audio page."]])),
    h("div.acts", {}, reset)])];
}
// ---------- 0.63: Anywhere Access ----------
const REACH = {good: ["Working", "People you've invited can watch away from home."], off: ["Switched off", "Tellynest only works at home."], bad: ["Needs a look", "Something below is stopping it, or soon will."],
  wait: ["Nearly there", "The server is still changing over. Give it about 5 minutes."], unknown: ["Switched on", "Visitors are let in, but the server hasn't said whether the way in works."], none: ["Not set up", "Tellynest has no address outside your home yet."]};
const CHECKS = {port: "Router port", address: "Web address", cert: "Security certificate", uk: "UK visitors only"}, MARK = {good: ["good", "Working"], bad: ["warn", "Problem"], wait: ["sub", "Changing"], unknown: ["sub", "Not known"]};
const sizeName = n => n === 2160 ? "4K" : n + "p";
async function setNetwork({again}) {
  let d = await api("settings/anywhere"); const net = await api("settings/network"), bare = u => u.replace(/^https?:\/\//, "");
  const save = async (change, msg) => { try { await api("settings/anywhere", change); d = await api("settings/anywhere"); draw(); toast(msg || "Saved."); return true; } catch (x) { toast(x.message); return false; } };

  // the state, the picture of the way in and the checks: redrawn by themselves
  const head = h("div", {"aria-live": "polite"}), way = h("div.way", {role: "img"}), list = h("ul.lines"), now = h("div"), sum = h("p.sub");
  const draw = () => {
    const [word, what] = REACH[d.state], one = k => d.checks.find(c => c.id === k).state, dot = {good: "ok", bad: "no", wait: "mid", unknown: "mid"};
    head.replaceChildren(h("div.reach." + (d.state === "none" ? "idle" : d.state), {}, h("i"), h("div", {}, h("b", {}, word), h("div.sub", {}, what))));
    const off = !d.on || d.state === "none", port = off ? "idle" : dot[one("port")], net2 = off ? "idle" : ["address", "cert"].map(one).includes("bad") ? "no" : ["address", "cert"].every(k => one(k) === "good") ? "ok" : "mid";
    const node = (ic, name, sub) => h("div.node", {}, h("span", {}, icon(ic)), h("b", {}, name), h("small", {}, sub));
    way.replaceChildren(node("dash", "Tellynest", "At home"), h("i." + port), node("live", "Your router", "Port 443"), h("i." + net2), node("globe", "Anywhere", d.url ? bare(d.url).replaceAll(".", ".\u200b") : "No address yet"));
    way.setAttribute("aria-label", `The way in: ${word}`);
    list.replaceChildren(...d.checks.map(c => h("li", {}, h("div", {}, h("b", {}, CHECKS[c.id]), h("div.sub", {}, c.text)), h("span", {class: MARK[c.state][0]}, MARK[c.state][1]))));
    sum.textContent = d.checked ? `The server last checked ${ago(d.checked)}, and does it every 5 minutes.` : "";
    const lines = [...d.playing.map(p => h("li", {}, h("div", {}, h("b", {}, p.user), h("div.sub", {}, `Watching ${p.what || "something"}, ${p.height}p${p.copy ? ", the original" : ""}`)), h("span.good", {}, "Watching"))),
      ...d.recent.map(r => h("li", {}, h("div", {}, h("b", {}, r.user), h("div.sub", {}, `${r.home ? "From your home, using the outside address" : r.ip}, ${ago(r.at)}`))))];
    now.replaceChildren(...[lines.length ? h("ul.lines", {}, lines) : h("p.mut", {}, "Nobody in the last 15 minutes."), d.last ? h("p.sub", {}, `The last visit from outside your home was ${ago(d.last)}.`) : null,
      d.fails.length ? h("details.person", {}, h("summary", {}, h("b", {}, plural(d.fails.length, "wrong sign-in"))), h("ul.lines", {}, d.fails.map(f => h("li", {}, h("div", {}, h("b", {}, f.name || "A name that isn't an account"), h("div.sub", {}, `${f.ip}, ${ago(f.at)}`)))))) : null].filter(Boolean));
    sw.checked = !!d.on; suggest();
  };
  const sw = h("input", {type: "checkbox", id: "anyw", disabled: d.state === "none"});
  sw.onchange = async () => { sw.disabled = true; if (!await save({on: +sw.checked}, sw.checked ? "On. The router opens within about 5 minutes." : "Off. Visitors are refused from now.")) sw.checked = !!d.on; sw.disabled = false; };
  const [swB, swBox] = tip("Let people watch away from home", "On lets people with an account sign in from outside your home. Everyone needs a password, nobody is an admin from outside, and these settings only open at home.",
    "Off turns visitors away at once and stops what they're watching. The router's port closes within about 5 minutes.", "Chromecasts, and AirPlay from this website, use the outside address even at home, so they stop working while it's off. The Apple TV app at home isn't affected.");

  // limits
  const up = h("input", {type: "number", min: 1, max: 10000, step: 1, inputmode: "numeric", value: d.upload || "", placeholder: "For example, 20"}), advice = h("div.advice", {"aria-live": "polite"});
  const suggest = () => {
    if (!d.upload) return advice.replaceChildren(h("p.sub", {}, "Search the web for “speed test” on a computer at home, then type in the upload number."));
    const room = need => Math.floor(d.upload * .8 / need), rows = d.needs.map(([q, need]) => [q, need, room(need)]), want = Math.max(1, d.most || 1), best = rows.find(r => r[2] >= want) || rows.at(-1);
    advice.replaceChildren(h("ul.lines", {}, rows.map(([q, need, n]) => h("li", {}, h("div", {}, h("b", {}, sizeName(q)), h("div.sub", {}, `About ${need} Mbit/s each`)), h("span", {class: n ? "good" : "warn"}, n ? plural(n, "person").replace("persons", "people") + " at once" : "Too much")))),
      h("p.sub", {}, best[2] ? `Suggested: ${sizeName(best[0])}. A fifth of your upload is left for everything else at home. Films that play as the original can need more.` : "That's a slow upload. Even 480p may stop to load."),
      best[0] !== d.height && best[2] ? h("div.acts", {}, h("button", {type: "button", onclick: async () => { try { await api("settings", {encode: {...(await api("settings")).encode, away: best[0]}}); toast("Saved."); again(); } catch (x) { toast(x.message); } }}, `Use ${sizeName(best[0])} away from home`)) : "");
  };
  const speed = form([field("Your upload speed, in Mbit/s", up)], "Work it out", async () => { await api("settings/anywhere", {upload: Math.round(+up.value) || 0}); d = await api("settings/anywhere"); draw(); });
  const height = optRow("Best quality away from home", ["What people get at most. Automatic goes lower by itself when their connection is slow.", "At home nothing changes. This is the same setting as on the Video page."], () => d.away,
    async v => { try { await api("settings", {encode: {...(await api("settings")).encode, away: v}}); d = await api("settings/anywhere"); draw(); toast("Saved. It's used from the next thing they play."); } catch (x) { toast(x.message); } },
    [[2160, "4K", "The original, up to 4K. For fast upload: about 30 Mbit/s for each person."], [1080, "1080p", "Full HD. Right for most people."], [720, "720p", "About half the data of 1080p."], [480, "480p", "Smallest, for very slow connections."]]);
  const most = optRow("Watching away at once", ["How many videos can go out of your home at the same time. The next person is asked to wait.", "Each account's own limit on screens still counts too."], () => d.most, v => save({most: v}),
    [[0, "Any", "No limit besides each person's own."], ...[1, 2, 3, 4].map(n => [n, String(n), n === 1 ? "One video at a time." : `Up to ${n} videos at the same time.`])]);

  // people
  const who = d.people.map(p => { const i = h("input", {type: "checkbox", id: "aw-" + p.username}); i.checked = p.away;
    i.onchange = async () => { try { await api(`people/${encodeURIComponent(p.username)}/away`, {on: i.checked}); toast(i.checked ? `${p.username} can watch away from home.` : `${p.username} can only watch at home now.`); } catch (x) { i.checked = !i.checked; toast(x.message); } };
    return h("div.switchrow", {}, h("div", {}, h("label", {for: "aw-" + p.username}, h("b", {}, p.username)), h("small", {}, [p.admin ? "Admin, but only at home" : null, p.twostep ? "Two-step sign-in is on" : "Password only"].filter(Boolean).join(". "))), i); });
  const [whoB, whoBox] = tip("Who can use it", "Switching someone off ends what they're watching away from home. They can still use Tellynest at home.", "Two-step sign-in also asks for a code from their phone when they sign in from outside. Each person turns it on for themselves, on their Password page.");

  // the address in invites, and the connection test
  const url = h("input", {value: net.url, placeholder: net.usual || location.origin, autocapitalize: "none", spellcheck: "false", inputmode: "url"}), out = h("ul.lines", {"aria-live": "polite"}), use = net.url || net.usual;
  const line = (name, ok, why) => h("li", {}, h("div", {}, h("b", {}, name), why ? h("div.sub", {}, why) : null), h("span", {class: ok ? "good" : "warn"}, ok ? "Working" : "Not working"));
  // a picture may come from another address, so it shows whether this device can really open it
  const opens = u => new Promise(done => { const i = new Image(), t = setTimeout(() => done(false), 8000); i.onload = () => { clearTimeout(t); done(true); }; i.onerror = () => { clearTimeout(t); done(false); }; i.src = `${u}/static/icon-180.png?test=${Date.now()}`; });
  const test = h("button", {type: "button", onclick: async () => { test.disabled = true; test.textContent = "Testing…"; out.replaceChildren();
    const mine = [...new Set([use, d.on && d.url].filter(Boolean))];
    try { const [a, l] = await Promise.all([Promise.all(mine.map(opens)), api("settings/test", {})]); out.replaceChildren(...mine.map((u, i) => line(bare(u), a[i], (a[i] ? "This device can open it" : "This device can't open it") + (u === d.url ? ". For a true test, use a phone on mobile data." : ""))), ...l.map(x => line(x.name, x.ok))); } catch (e) { toast(e.message); }
    test.disabled = false; test.textContent = "Test connections"; }}, "Test connections");

  draw();
  const timer = setInterval(async () => { if (!head.isConnected) return clearInterval(timer); if (!document.hidden && !sw.disabled) try { d = await api("settings/anywhere"); if (!sw.disabled) draw(); } catch { /* next time */ } }, 10000);
  const set = d.state !== "none";
  return [h("h2", {}, "Anywhere Access"), head, way,
    set ? h("div.opt", {}, h("div.switchrow", {}, h("div", {}, h("div.opthead", {}, h("label", {for: "anyw"}, h("b", {}, "Let people watch away from home")), swB), h("small", {}, "Signed-in people only. Settings stay at home.")), sw), swBox) :
      h("p.mut", {}, "It needs a web address, a security certificate and an entrance for visitors. Whoever installed Tellynest sets those up on the server, then gives Tellynest the address as TELLYNEST_CAST_URL."),
    ...set ? [h("h2", {}, "Checks"), list, sum,
      h("h2", {}, "Away from home now"), now,
      h("h2", {}, "Limits"), height, most, h("h3", {}, "What your broadband can carry"), speed, advice,
      h("h2", {}, "Who can use it"), h("div.opthead", {}, h("p.mut", {}, "Everyone starts switched on."), whoB), whoBox, h("div", {}, who)] : [],
    ...advanced("The address in invites, and a connection test", !!net.url, [
    h("h2", {}, "Address in invites"), h("p.mut", {}, "Used in invite links and in the steps for phones. Changing it here doesn't set the address up, so test it afterwards."),
    form([field("Address", url), net.usual ? h("p.sub", {}, `Leave it empty to use ${net.usual}`) : null].filter(Boolean), "Save", async () => { await api("settings", {network: {url: url.value}}); await load(); toast("Saved."); again(); }),
    h("h2", {}, "Connection test"), h("p.mut", {}, `This device is ${net.you}, using ${location.origin}.`), h("div.acts", {}, test), out])];
}
// 0.70.1: everything that's signed in, whoever it belongs to
const devFind = {text: "", who: ""};
// Drawings from Simple Icons 9.21 (CC0). The logos belong to their owners and only say what kind of device it is
const LOGO = {"apple": "M12.152 6.896c-.948 0-2.415-1.078-3.96-1.04-2.04.027-3.91 1.183-4.961 3.014-2.117 3.675-.546 9.103 1.519 12.09 1.013 1.454 2.208 3.09 3.792 3.039 1.52-.065 2.09-.987 3.935-.987 1.831 0 2.35.987 3.96.948 1.637-.026 2.676-1.48 3.676-2.948 1.156-1.688 1.636-3.325 1.662-3.415-.039-.013-3.182-1.221-3.22-4.857-.026-3.04 2.48-4.494 2.597-4.559-1.429-2.09-3.623-2.324-4.39-2.376-2-.156-3.675 1.09-4.61 1.09zM15.53 3.83c.843-1.012 1.4-2.427 1.245-3.83-1.207.052-2.662.805-3.532 1.818-.78.896-1.454 2.338-1.273 3.714 1.338.104 2.715-.688 3.559-1.701", "appletv": "M20.57 17.735h-1.815l-3.34-9.203h1.633l2.02 5.987c.075.231.273.9.586 2.012l.297-.997.33-1.006 2.094-6.004H24zm-5.344-.066a5.76 5.76 0 0 1-1.55.207c-1.23 0-1.84-.693-1.84-2.087V9.646h-1.063V8.532h1.121V7.081l1.476-.602v2.062h1.707v1.113H13.38v5.805c0 .446.074.75.214.932.14.182.396.264.75.264.207 0 .495-.041.883-.115zm-7.29-5.343c.017 1.764 1.55 2.358 1.567 2.366-.017.042-.248.842-.808 1.658-.487.71-.99 1.418-1.79 1.435-.783.016-1.03-.462-1.93-.462-.89 0-1.17.445-1.913.478-.758.025-1.344-.775-1.838-1.484-.998-1.451-1.765-4.098-.734-5.88.51-.89 1.426-1.451 2.416-1.46.75-.016 1.468.512 1.93.512.461 0 1.327-.627 2.234-.536.38.016 1.452.157 2.136 1.154-.058.033-1.278.743-1.27 2.219M6.468 7.988c.404-.495.685-1.18.61-1.864-.585.025-1.294.388-1.723.883-.38.437-.71 1.138-.619 1.806.652.05 1.328-.338 1.732-.825Z", "android": "M17.523 15.3414c-.5511 0-.9993-.4486-.9993-.9997s.4483-.9993.9993-.9993c.5511 0 .9993.4483.9993.9993.0001.5511-.4482.9997-.9993.9997m-11.046 0c-.5511 0-.9993-.4486-.9993-.9997s.4482-.9993.9993-.9993c.5511 0 .9993.4483.9993.9993 0 .5511-.4483.9997-.9993.9997m11.4045-6.02l1.9973-3.4592a.416.416 0 00-.1521-.5676.416.416 0 00-.5676.1521l-2.0223 3.503C15.5902 8.2439 13.8533 7.8508 12 7.8508s-3.5902.3931-5.1367 1.0989L4.841 5.4467a.4161.4161 0 00-.5677-.1521.4157.4157 0 00-.1521.5676l1.9973 3.4592C2.6889 11.1867.3432 14.6589 0 18.761h24c-.3435-4.1021-2.6892-7.5743-6.1185-9.4396", "windows": "M0,0H11.377V11.372H0ZM12.623,0H24V11.372H12.623ZM0,12.623H11.377V24H0Zm12.623,0H24V24H12.623", "linux": "M12.504 0c-.155 0-.315.008-.48.021-4.226.333-3.105 4.807-3.17 6.298-.076 1.092-.3 1.953-1.05 3.02-.885 1.051-2.127 2.75-2.716 4.521-.278.832-.41 1.684-.287 2.489a.424.424 0 00-.11.135c-.26.268-.45.6-.663.839-.199.199-.485.267-.797.4-.313.136-.658.269-.864.68-.09.189-.136.394-.132.602 0 .199.027.4.055.536.058.399.116.728.04.97-.249.68-.28 1.145-.106 1.484.174.334.535.47.94.601.81.2 1.91.135 2.774.6.926.466 1.866.67 2.616.47.526-.116.97-.464 1.208-.946.587-.003 1.23-.269 2.26-.334.699-.058 1.574.267 2.577.2.025.134.063.198.114.333l.003.003c.391.778 1.113 1.132 1.884 1.071.771-.06 1.592-.536 2.257-1.306.631-.765 1.683-1.084 2.378-1.503.348-.199.629-.469.649-.853.023-.4-.2-.811-.714-1.376v-.097l-.003-.003c-.17-.2-.25-.535-.338-.926-.085-.401-.182-.786-.492-1.046h-.003c-.059-.054-.123-.067-.188-.135a.357.357 0 00-.19-.064c.431-1.278.264-2.55-.173-3.694-.533-1.41-1.465-2.638-2.175-3.483-.796-1.005-1.576-1.957-1.56-3.368.026-2.152.236-6.133-3.544-6.139zm.529 3.405h.013c.213 0 .396.062.584.198.19.135.33.332.438.533.105.259.158.459.166.724 0-.02.006-.04.006-.06v.105a.086.086 0 01-.004-.021l-.004-.024a1.807 1.807 0 01-.15.706.953.953 0 01-.213.335.71.71 0 00-.088-.042c-.104-.045-.198-.064-.284-.133a1.312 1.312 0 00-.22-.066c.05-.06.146-.133.183-.198.053-.128.082-.264.088-.402v-.02a1.21 1.21 0 00-.061-.4c-.045-.134-.101-.2-.183-.333-.084-.066-.167-.132-.267-.132h-.016c-.093 0-.176.03-.262.132a.8.8 0 00-.205.334 1.18 1.18 0 00-.09.4v.019c.002.089.008.179.02.267-.193-.067-.438-.135-.607-.202a1.635 1.635 0 01-.018-.2v-.02a1.772 1.772 0 01.15-.768c.082-.22.232-.406.43-.533a.985.985 0 01.594-.2zm-2.962.059h.036c.142 0 .27.048.399.135.146.129.264.288.344.465.09.199.14.4.153.667v.004c.007.134.006.2-.002.266v.08c-.03.007-.056.018-.083.024-.152.055-.274.135-.393.2.012-.09.013-.18.003-.267v-.015c-.012-.133-.04-.2-.082-.333a.613.613 0 00-.166-.267.248.248 0 00-.183-.064h-.021c-.071.006-.13.04-.186.132a.552.552 0 00-.12.27.944.944 0 00-.023.33v.015c.012.135.037.2.08.334.046.134.098.2.166.268.01.009.02.018.034.024-.07.057-.117.07-.176.136a.304.304 0 01-.131.068 2.62 2.62 0 01-.275-.402 1.772 1.772 0 01-.155-.667 1.759 1.759 0 01.08-.668 1.43 1.43 0 01.283-.535c.128-.133.26-.2.418-.2zm1.37 1.706c.332 0 .733.065 1.216.399.293.2.523.269 1.052.468h.003c.255.136.405.266.478.399v-.131a.571.571 0 01.016.47c-.123.31-.516.643-1.063.842v.002c-.268.135-.501.333-.775.465-.276.135-.588.292-1.012.267a1.139 1.139 0 01-.448-.067 3.566 3.566 0 01-.322-.198c-.195-.135-.363-.332-.612-.465v-.005h-.005c-.4-.246-.616-.512-.686-.71-.07-.268-.005-.47.193-.6.224-.135.38-.271.483-.336.104-.074.143-.102.176-.131h.002v-.003c.169-.202.436-.47.839-.601.139-.036.294-.065.466-.065zm2.8 2.142c.358 1.417 1.196 3.475 1.735 4.473.286.534.855 1.659 1.102 3.024.156-.005.33.018.513.064.646-1.671-.546-3.467-1.089-3.966-.22-.2-.232-.335-.123-.335.59.534 1.365 1.572 1.646 2.757.13.535.16 1.104.021 1.67.067.028.135.06.205.067 1.032.534 1.413.938 1.23 1.537v-.043c-.06-.003-.12 0-.18 0h-.016c.151-.467-.182-.825-1.065-1.224-.915-.4-1.646-.336-1.77.465-.008.043-.013.066-.018.135-.068.023-.139.053-.209.064-.43.268-.662.669-.793 1.187-.13.533-.17 1.156-.205 1.869v.003c-.02.334-.17.838-.319 1.35-1.5 1.072-3.58 1.538-5.348.334a2.645 2.645 0 00-.402-.533 1.45 1.45 0 00-.275-.333c.182 0 .338-.03.465-.067a.615.615 0 00.314-.334c.108-.267 0-.697-.345-1.163-.345-.467-.931-.995-1.788-1.521-.63-.4-.986-.87-1.15-1.396-.165-.534-.143-1.085-.015-1.645.245-1.07.873-2.11 1.274-2.763.107-.065.037.135-.408.974-.396.751-1.14 2.497-.122 3.854a8.123 8.123 0 01.647-2.876c.564-1.278 1.743-3.504 1.836-5.268.048.036.217.135.289.202.218.133.38.333.59.465.21.201.477.335.876.335.039.003.075.006.11.006.412 0 .73-.134.997-.268.29-.134.52-.334.74-.4h.005c.467-.135.835-.402 1.044-.7zm2.185 8.958c.037.6.343 1.245.882 1.377.588.134 1.434-.333 1.791-.765l.211-.01c.315-.007.577.01.847.268l.003.003c.208.199.305.53.391.876.085.4.154.78.409 1.066.486.527.645.906.636 1.14l.003-.007v.018l-.003-.012c-.015.262-.185.396-.498.595-.63.401-1.746.712-2.457 1.57-.618.737-1.37 1.14-2.036 1.191-.664.053-1.237-.2-1.574-.898l-.005-.003c-.21-.4-.12-1.025.056-1.69.176-.668.428-1.344.463-1.897.037-.714.076-1.335.195-1.814.12-.465.308-.797.641-.984l.045-.022zm-10.814.049h.01c.053 0 .105.005.157.014.376.055.706.333 1.023.752l.91 1.664.003.003c.243.533.754 1.064 1.189 1.637.434.598.77 1.131.729 1.57v.006c-.057.744-.48 1.148-1.125 1.294-.645.135-1.52.002-2.395-.464-.968-.536-2.118-.469-2.857-.602-.369-.066-.61-.2-.723-.4-.11-.2-.113-.602.123-1.23v-.004l.002-.003c.117-.334.03-.752-.027-1.118-.055-.401-.083-.71.043-.94.16-.334.396-.4.69-.533.294-.135.64-.202.915-.47h.002v-.002c.256-.268.445-.601.668-.838.19-.201.38-.336.663-.336zm7.159-9.074c-.435.201-.945.535-1.488.535-.542 0-.97-.267-1.28-.466-.154-.134-.28-.268-.373-.335-.164-.134-.144-.333-.074-.333.109.016.129.134.199.2.096.066.215.2.36.333.292.2.68.467 1.167.467.485 0 1.053-.267 1.398-.466.195-.135.445-.334.648-.467.156-.136.149-.267.279-.267.128.016.034.134-.147.332a8.097 8.097 0 01-.69.468zm-1.082-1.583V5.64c-.006-.02.013-.042.029-.05.074-.043.18-.027.26.004.063 0 .16.067.15.135-.006.049-.085.066-.135.066-.055 0-.092-.043-.141-.068-.052-.018-.146-.008-.163-.065zm-.551 0c-.02.058-.113.049-.166.066-.047.025-.086.068-.14.068-.05 0-.13-.02-.136-.068-.01-.066.088-.133.15-.133.08-.031.184-.047.259-.005.019.009.036.03.03.05v.02h.003z", "chrome": "M12 0C8.21 0 4.831 1.757 2.632 4.501l3.953 6.848A5.454 5.454 0 0 1 12 6.545h10.691A12 12 0 0 0 12 0zM1.931 5.47A11.943 11.943 0 0 0 0 12c0 6.012 4.42 10.991 10.189 11.864l3.953-6.847a5.45 5.45 0 0 1-6.865-2.29zm13.342 2.166a5.446 5.446 0 0 1 1.45 7.09l.002.001h-.002l-5.344 9.257c.206.01.413.016.621.016 6.627 0 12-5.373 12-12 0-1.54-.29-3.011-.818-4.364zM12 16.364a4.364 4.364 0 1 1 0-8.728 4.364 4.364 0 0 1 0 8.728Z", "safari": "M12 24C5.373 24 0 18.627 0 12S5.373 0 12 0s12 5.373 12 12-5.373 12-12 12zm0-.75c6.213 0 11.25-5.037 11.25-11.25S18.213.75 12 .75.75 5.787.75 12 5.787 23.25 12 23.25zM12 2a.25.25 0 0 1 .25.25v1a.25.25 0 1 1-.5 0v-1A.25.25 0 0 1 12 2zm0 18.5a.25.25 0 0 1 .25.25v1a.25.25 0 1 1-.5 0v-1a.25.25 0 0 1 .25-.25zm7.071-15.571a.25.25 0 0 1 0 .353l-.707.708a.25.25 0 0 1-.354-.354l.708-.707a.25.25 0 0 1 .353 0zM5.99 18.01a.25.25 0 0 1 0 .354l-.708.707a.25.25 0 1 1-.353-.353l.707-.708a.25.25 0 0 1 .354 0zM4.929 4.93a.25.25 0 0 1 .353 0l.708.707a.25.25 0 0 1-.354.354l-.707-.708a.25.25 0 0 1 0-.353zM18.01 18.01a.25.25 0 0 1 .354 0l.707.708a.25.25 0 1 1-.353.353l-.708-.707a.25.25 0 0 1 0-.354zM2 12a.25.25 0 0 1 .25-.25h1a.25.25 0 1 1 0 .5h-1A.25.25 0 0 1 2 12zm18.5 0a.25.25 0 0 1 .25-.25h1a.25.25 0 1 1 0 .5h-1a.25.25 0 0 1-.25-.25zm-4.593-9.205a.25.25 0 0 1 .133.328l-.391.92a.25.25 0 1 1-.46-.195l.39-.92a.25.25 0 0 1 .328-.133zM8.68 19.825a.25.25 0 0 1 .132.327l-.39.92a.25.25 0 0 1-.46-.195l.39-.92a.25.25 0 0 1 .328-.133zM21.272 8.253a.25.25 0 0 1-.138.325l-.927.375a.25.25 0 1 1-.188-.464l.927-.374a.25.25 0 0 1 .326.138zm-17.153 6.93a.25.25 0 0 1-.138.326l-.927.374a.25.25 0 1 1-.188-.463l.927-.375a.25.25 0 0 1 .326.138zM8.254 2.728a.25.25 0 0 1 .325.138l.375.927a.25.25 0 0 1-.464.188l-.374-.927a.25.25 0 0 1 .138-.326zm6.93 17.153a.25.25 0 0 1 .326.138l.374.927a.25.25 0 1 1-.463.188l-.375-.927a.25.25 0 0 1 .138-.326zM2.795 8.093a.25.25 0 0 1 .328-.133l.92.391a.25.25 0 0 1-.195.46l-.92-.39a.25.25 0 0 1-.133-.328zm17.03 7.228a.25.25 0 0 1 .327-.132l.92.39a.25.25 0 1 1-.195.46l-.92-.39a.25.25 0 0 1-.133-.328zM12.879 12.879L11.12 11.12l-4.141 5.9 5.899-4.142zm6.192-7.95l-5.834 8.308-8.308 5.834 5.834-8.308 8.308-5.834z", "firefox": "M8.824 7.287c.008 0 .004 0 0 0zm-2.8-1.4c.006 0 .003 0 0 0zm16.754 2.161c-.505-1.215-1.53-2.528-2.333-2.943.654 1.283 1.033 2.57 1.177 3.53l.002.02c-1.314-3.278-3.544-4.6-5.366-7.477-.091-.147-.184-.292-.273-.446a3.545 3.545 0 01-.13-.24 2.118 2.118 0 01-.172-.46.03.03 0 00-.027-.03.038.038 0 00-.021 0l-.006.001a.037.037 0 00-.01.005L15.624 0c-2.585 1.515-3.657 4.168-3.932 5.856a6.197 6.197 0 00-2.305.587.297.297 0 00-.147.37c.057.162.24.24.396.17a5.622 5.622 0 012.008-.523l.067-.005a5.847 5.847 0 011.957.222l.095.03a5.816 5.816 0 01.616.228c.08.036.16.073.238.112l.107.055a5.835 5.835 0 01.368.211 5.953 5.953 0 012.034 2.104c-.62-.437-1.733-.868-2.803-.681 4.183 2.09 3.06 9.292-2.737 9.02a5.164 5.164 0 01-1.513-.292 4.42 4.42 0 01-.538-.232c-1.42-.735-2.593-2.121-2.74-3.806 0 0 .537-2 3.845-2 .357 0 1.38-.998 1.398-1.287-.005-.095-2.029-.9-2.817-1.677-.422-.416-.622-.616-.8-.767a3.47 3.47 0 00-.301-.227 5.388 5.388 0 01-.032-2.842c-1.195.544-2.124 1.403-2.8 2.163h-.006c-.46-.584-.428-2.51-.402-2.913-.006-.025-.343.176-.389.206-.406.29-.787.616-1.136.974-.397.403-.76.839-1.085 1.303a9.816 9.816 0 00-1.562 3.52c-.003.013-.11.487-.19 1.073-.013.09-.026.181-.037.272a7.8 7.8 0 00-.069.667l-.002.034-.023.387-.001.06C.386 18.795 5.593 24 12.016 24c5.752 0 10.527-4.176 11.463-9.661.02-.149.035-.298.052-.448.232-1.994-.025-4.09-.753-5.844z", "edge": "M21.86 17.86q.14 0 .25.12.1.13.1.25t-.11.33l-.32.46-.43.53-.44.5q-.21.25-.38.42l-.22.23q-.58.53-1.34 1.04-.76.51-1.6.91-.86.4-1.74.64t-1.67.24q-.9 0-1.69-.28-.8-.28-1.48-.78-.68-.5-1.22-1.17-.53-.66-.92-1.44-.38-.77-.58-1.6-.2-.83-.2-1.67 0-1 .32-1.96.33-.97.87-1.8.14.95.55 1.77.41.82 1.02 1.5.6.68 1.38 1.21.78.54 1.64.9.86.36 1.77.56.92.2 1.8.2 1.12 0 2.18-.24 1.06-.23 2.06-.72l.2-.1.2-.05zm-15.5-1.27q0 1.1.27 2.15.27 1.06.78 2.03.51.96 1.24 1.77.74.82 1.66 1.4-1.47-.2-2.8-.74-1.33-.55-2.48-1.37-1.15-.83-2.08-1.9-.92-1.07-1.58-2.33T.36 14.94Q0 13.54 0 12.06q0-.81.32-1.49.31-.68.83-1.23.53-.55 1.2-.96.66-.4 1.35-.66.74-.27 1.5-.39.78-.12 1.55-.12.7 0 1.42.1.72.12 1.4.35.68.23 1.32.57.63.35 1.16.83-.35 0-.7.07-.33.07-.65.23v-.02q-.63.28-1.2.74-.57.46-1.05 1.04-.48.58-.87 1.26-.38.67-.65 1.39-.27.71-.42 1.44-.15.72-.15 1.38zM11.96.06q1.7 0 3.33.39 1.63.38 3.07 1.15 1.43.77 2.62 1.93 1.18 1.16 1.98 2.7.49.94.76 1.96.28 1 .28 2.08 0 .89-.23 1.7-.24.8-.69 1.48-.45.68-1.1 1.22-.64.53-1.45.88-.54.24-1.11.36-.58.13-1.16.13-.42 0-.97-.03-.54-.03-1.1-.12-.55-.1-1.05-.28-.5-.19-.84-.5-.12-.09-.23-.24-.1-.16-.1-.33 0-.15.16-.35.16-.2.35-.5.2-.28.36-.68.16-.4.16-.95 0-1.06-.4-1.96-.4-.91-1.06-1.64-.66-.74-1.52-1.28-.86-.55-1.79-.89-.84-.3-1.72-.44-.87-.14-1.76-.14-1.55 0-3.06.45T.94 7.55q.71-1.74 1.81-3.13 1.1-1.38 2.52-2.35Q6.68 1.1 8.37.58q1.7-.52 3.58-.52Z", "opera": "M8.051 5.238c-1.328 1.566-2.186 3.883-2.246 6.48v.564c.061 2.598.918 4.912 2.246 6.479 1.721 2.236 4.279 3.654 7.139 3.654 1.756 0 3.4-.537 4.807-1.471C17.879 22.846 15.074 24 12 24c-.192 0-.383-.004-.57-.014C5.064 23.689 0 18.436 0 12 0 5.371 5.373 0 12 0h.045c3.055.012 5.84 1.166 7.953 3.055-1.408-.93-3.051-1.471-4.81-1.471-2.858 0-5.417 1.42-7.14 3.654h.003zM24 12c0 3.556-1.545 6.748-4.002 8.945-3.078 1.5-5.946.451-6.896-.205 3.023-.664 5.307-4.32 5.307-8.74 0-4.422-2.283-8.075-5.307-8.74.949-.654 3.818-1.703 6.896-.205C22.455 5.25 24 8.445 24 12z"}, LOGOC = {apple: "#f2f4f7", appletv: "#f2f4f7", android: "#3ddc84", windows: "#3aa0f3", linux: "#fcd34d", chrome: "#5b9bff", safari: "#3fb4ff", firefox: "#ff8a3d", edge: "#35c1b1", opera: "#ff4b4b"};
function devLogo(x) {
  const find = l => l.find(([re]) => re.test(x.kind))?.[1], mark = (k, cls) => { const s = h("span." + cls, {}); s.innerHTML = `<svg viewBox="0 0 24 24" fill="currentColor"><path d="${LOGO[k]}"/></svg>`; s.style.color = LOGOC[k]; return s; };
  const on = x.tv ? "appletv" : find([[/iPhone|iPad|on Mac/, "apple"], [/Android/, "android"], [/Windows/, "windows"], [/Linux|Chromebook/, "linux"]]);
  const by = x.tv ? null : find([[/^Safari/, "safari"], [/^Chrome/, "chrome"], [/^Firefox/, "firefox"], [/^Edge/, "edge"], [/^Opera/, "opera"]]);
  return h("div.devlogo", {"aria-hidden": "true"}, on || by ? mark(on || by, "devmain") : glyph("away"), on && by ? mark(by, "devby") : null);
}
async function setRequests({again}) {
  const d = await api("requests"), names = l => l.map(n => n ? "season " + n : "specials").join(", "), line = (r, extra) => h("li", {}, h("div", {}, h("a.link", {href: "#/discover/" + r.ref}, r.title), h("div.sub", {}, extra)), h("span.sub", {}, ago(r.at)));
  const no = r => { const t = h("input", {maxlength: 200, placeholder: "Why, if you like", "aria-label": "Why"}), err = h("p.err", {role: "alert"});
    const box = h("dialog.ask", {"aria-label": "Say no to " + r.title}, h("form", {onsubmit: async e => { e.preventDefault(); try { await api("requests/decline", {key: r.key, note: t.value}); box.close(); toast("Declined."); again(); } catch (x) { err.textContent = x.message; } }},
      h("h2", {}, "Say no to " + r.title), h("p.sub", {}, `${r.who.join(" and ")} will see this.`), t, err, h("div.acts", {}, h("button.main", {}, "Decline"), h("button.quiet", {type: "button", onclick: () => box.close()}, "Cancel"))));
    box.addEventListener("close", () => box.remove()); document.body.append(box); box.showModal(); };
  const wait = d.waiting.map(r => { const yes = h("button.main", {onclick: async () => { yes.disabled = true; await requestBox(r, x => { toast(x.said + (x.note ? ": " + x.note : "")); again(); }, r); yes.disabled = false; }}, "Approve");
    return h("li.libcard", {}, tintIcon(r.kind === "show" ? "devices" : "film", r.kind === "show" ? "#6cb4ff" : "#f0a63a"), h("div.lwhat", {}, h("a.link", {href: "#/discover/" + r.ref}, r.title), h("div.sub", {}, [r.who.join(" and "), ago(r.at), r.kind === "show" ? names(r.seasons) + (r.more ? (r.seasons.length ? " and " : "") + "new seasons when they come out" : "") : "Film"].filter(Boolean).join("  ·  "))),
      h("div.acts", {}, yes, h("button.quiet", {onclick: () => no(r)}, "Decline"))); });
  const who = d.people.map((p, n) => { if (p.admin) return h("li.libcard", {}, faceIcon(p.username, n), h("div.lwhat", {}, h("b", {}, p.username), h("div.sub", {}, "Admin: always straight away")));
    const how = h("select", {"aria-label": "Requests for " + p.username}, [["no", "Can't ask"], ["ask", "Ask me first"], ["yes", "Straight away"]].map(([v, n]) => h("option", {value: v, selected: v === p.how}, n)));
    const most = h("select", {"aria-label": "How many a week for " + p.username}, [...new Set([...d.limits.filter(Boolean), p.most, 0])].filter((n, i, l) => n || i === l.length - 1).map(n => h("option", {value: n, selected: n === p.most}, n ? n + " a week" : "No limit")));
    const save = async () => { try { await api("people/" + encodeURIComponent(p.username) + "/requests", {how: how.value, most: +most.value}); toast("Saved."); } catch (e) { toast(e.message); } again(); }; how.onchange = most.onchange = save;
    return h("li.libcard", {}, faceIcon(p.username, n), h("div.lwhat", {}, h("b", {}, p.username), h("div.sub", {}, `${plural(p.used, "request")} in the last 7 days`)), h("div.acts", {}, how, p.how === "no" ? null : most)); });
  return [h("h2", {}, "Requests"), pageTop(wait.length ? "wants" : "", wait.length ? "plus" : "ok", wait.length ? `${plural(wait.length, "request")} waiting for you` : "Nothing is waiting", wait.length ? "Say yes and it goes to Radarr or Sonarr." : "When someone asks for a film or series, it shows here and on your bell."), wait.length ? h("ul.libcards", {}, wait) : null,
    d.going.length ? [h("h2", {}, "On the way"), h("ul.lines", {}, d.going.map(r => line(r, `${r.who}  ·  ${r.said}${r.note ? ": " + r.note : ""}`)))] : null,
    h("h2", {}, "Who can request"), h("p.mut", {}, "Profiles count with their account, and ones with an age limit can't ask. People only get things for libraries they can open."), h("ul.libcards", {}, who),
    d.declined.length ? [h("h2", {}, "Turned down"), h("ul.lines", {}, d.declined.map(r => line(r, r.who + (r.note ? "  ·  " + r.note : ""))))] : null];
}
async function setConnected({act, again}) {
  const l = (await api("devices")).sort((a, b) => !!b.playing - !!a.playing || b.used - a.used), people = [...new Set(l.map(x => x.who))].sort();
  if (!people.includes(devFind.who)) devFind.who = "";
  const rename = x => { const t = h("input", {value: x.own, maxlength: 40, placeholder: x.kind, "aria-label": "Name"}), said = h("p.sub", {"aria-live": "polite"}, "For example, Living room TV. Leave it empty for the usual name.");
    const box = h("dialog.ask", {"aria-label": "Rename"}, h("form", {onsubmit: async e => { e.preventDefault(); try { await api(`devices/${x.id}/name`, {name: t.value}); box.close(); toast("Saved."); again(); } catch (er) { said.textContent = er.message; } }},
      h("h2", {}, "Rename " + x.name), t, said, h("div.acts", {}, h("button.main", {type: "submit"}, "Save"), h("button.quiet", {type: "button", onclick: () => box.close()}, "Cancel"))));
    box.addEventListener("close", () => box.remove()); document.body.append(box); box.showModal(); t.select(); };
  const row = x => h("li.dev", {}, devLogo(x), h("div.devtext", {}, h("b", {}, x.name), x.this ? h("span.sub", {}, "  · This one") : null,
      h("div.sub", {}, [x.who, x.own ? x.kind : null, x.outside ? "Away from home" : "At home"].filter(Boolean).join(" · ")),
      x.playing ? h("div.good", {}, "Watching now: " + x.playing) : h("div.sub", {}, `Last used ${ago(x.used)}` + (x.watched ? `, watched ${x.watched}` : "")),
      x.created ? h("div.sub", {}, "Signed in " + new Date(x.created * 1000).toLocaleDateString([], {day: "numeric", month: "long", year: "numeric"})) : null),
    h("div.acts", {}, h("button.quiet", {type: "button", "aria-label": "Rename " + x.name, onclick: () => rename(x)}, "Rename"), x.this ? null : sure("Sign out", "Press again to sign it out", () => act(`devices/${x.id}/remove`, {}, x.name + " was signed out."))));
  const list = h("ul.lines"), draw = () => { const t = devFind.text.trim().toLowerCase(), now = l.filter(x => (!devFind.who || x.who === devFind.who) && (!t || [x.name, x.kind, x.who, x.watched, x.playing].join(" ").toLowerCase().includes(t)));
    list.replaceChildren(...(now.length ? now.map(row) : [h("li", {}, h("span.mut", {}, "No device matches that."))])); };
  const find = h("input", {type: "search", placeholder: "Search devices", "aria-label": "Search devices", value: devFind.text, oninput: () => { devFind.text = find.value; draw(); }});
  const who = h("select", {"aria-label": "Whose devices", onchange: () => { devFind.who = who.value; draw(); }}, h("option", {value: ""}, "Everyone"), people.map(p => h("option", {value: p, selected: p === devFind.who}, p)));
  draw();
  const busy = l.filter(x => x.playing).length;
  return [h("h2", {}, "Connected Devices"), pageTop("", "devices", `${plural(l.length, "device")} signed in`, (busy ? `${busy} watching right now. ` : "") + "Sign out anything you don't recognise."),
    l.length > 5 || people.length > 1 ? h("div.devfind", {}, find, people.length > 1 ? who : null) : null, list];
}
async function setPeople({act, again, opened}) {
  const [d, px] = await Promise.all([api("people"), api("settings/plex").catch(() => null)]);
  const links = px?.links || [], who = px?.people, tints = ["#a594ff", "#3fd0b6", "#f0a63a", "#6cb4ff", "#ff8fc8", "#6fcf97", "#ff8a7a"];
  const mine = (p, name) => name.toLowerCase().split("~")[0] === p.username.toLowerCase();       // the account, or one of its profiles
  const plexPick = (username, name, what) => { let cur = links.find(l => l.username === username)?.plex ?? "";
    const s = h("select", {}, h("option", {value: ""}, "Not linked"), who.map(p => h("option", {value: p.id, selected: p.id === cur}, p.name)));
    s.onchange = async () => { s.disabled = true; try { const r = await api("settings/plex/link", {username, plex_user: s.value === "" ? null : +s.value}); cur = s.value; toast(s.value === "" ? "No longer follows Plex." : r.added ? `Linked: ${plural(r.added, "change")} brought over.` : "Linked."); } catch (e) { s.value = cur; toast(e.message); } s.disabled = false; };
    return pickLine("play", "#ffd27a", name, what, s); };
  const person = (p, n) => {
    const self = p.username === LIB.user, where = "people/" + encodeURIComponent(p.username), boss = p.role === "admin", playing = d.watching.find(w => mine(p, w.user)), wants = links.some(l => l.asked && mine(p, l.username));
    const about = h("div.sub"), warn = h("div.dagree", {hidden: true, role: "alert"}), role = choose([["viewer", "Viewer"], ["admin", "Admin"]], p.role), many = boss ? choose([1, 2, 3, 4, 5, 6].map(i => [i, i]), p.streams) : null;
    const say = () => about.textContent = [boss ? "Everything, and these settings" : access(p), plural(p.streams, "screen"), p.profiles.length ? plural(p.profiles.length, "profile") : null, p.twostep ? "two-step sign-in" : null].filter(Boolean).join(" · ");
    // saved as it's changed, one at a time. The switches always end up showing what the server has
    let left = 0, going = Promise.resolve(), asking = 0;
    const back = () => { if (left) return; role.value = p.role; if (many) many.value = p.streams; setAll?.(p); };
    const put = (change, then) => { left++; going = going.then(async () => { const x = {role: p.role, libs: p.libs, live: p.live, record: p.record, streams: p.streams, ...change()}; let ok = false;
      try { await api(where, x); Object.assign(p, x); say(); ok = true; toast("Saved."); } catch (e) { toast(e.message); } left--; back(); if (ok) await then?.(); }); };
    const ask = (title, text, yes, go) => { const me = ++asking;
      warn.replaceChildren(h("div", {}, h("b", {}, title), h("div.sub", {}, text)), h("div.acts", {}, h("button.main", {type: "button", onclick: () => { warn.hidden = true; if (me === asking) go(); }}, yes), h("button.quiet", {type: "button", onclick: () => { warn.hidden = true; back(); }}, "Cancel")));
      warn.hidden = false; warn.scrollIntoView({block: "nearest"}); };
    const quiet = () => { asking++; if (!warn.hidden) { warn.hidden = true; return true; } return false; };       // something else was pressed: the question goes, and what it was about goes back
    const changed = (k, el) => { const on = el.checked, v = el.value; if (quiet()) { back(); if (el.type === "checkbox") el.checked = on; else el.value = v; }
      if (k === "streams") return put(() => ({streams: +v}));
      const change = () => k === "live" ? {live: on, record: on && p.record} : k === "record" ? {record: on} : {libs: Object.keys(LIBNAMES).filter(l => l === k ? on : p.libs.includes(l))};
      if (!on && p.record && (k === "live" || k === "record")) return ask(k === "live" ? `Take live TV away from ${p.username}?` : `Stop ${p.username} recording?`, "Anything they've set to record is cancelled. Recordings already made stay.", k === "live" ? "Yes, take it away" : "Yes, stop it", () => put(change));
      put(change); };
    const [els, , setAll] = boss ? [[pickLine("devices", "#6cb4ff", "Screens at once", "How many things they can watch at the same time", many)]] : accessFields(p, changed);
    if (many) many.onchange = () => changed("streams", many);
    role.onchange = () => { const v = role.value; if (quiet()) { back(); role.value = v; } if (v === p.role) return;
      const go = () => put(() => ({role: v}), async () => { if (self) { await load(); location.hash = "#/"; } else again(p.username); });
      v === "admin" ? ask(`Make ${p.username} an admin?`, "They can watch everything, change these settings, and open or delete anyone's account.", "Yes, make them an admin", go)
        : ask(self ? "Stop being an admin?" : `Make ${p.username} a viewer?`, self ? "You won't be able to open the server's settings any more. Another admin would have to change it back." : "They can't open the server's settings any more. You can then choose what they watch.", "Yes, change it", go); };
    let cap = p.sport.limit / 1e9; const lim = choose([...new Set([20, 50, 100, 200, 500, cap, 0])].map(x => [x, x ? x + " GB" : "No limit"]), cap);
    lim.onchange = async () => { const v = +lim.value; lim.disabled = true; try { await api(where + "/sport-folder", {gb: v}); toast("Saved."); again(p.username); } catch (e) { lim.value = cap; lim.disabled = false; toast(e.message); } };
    const pw = h("input", {type: "text", autocomplete: "off", minlength: 10, required: true, placeholder: "10 or more characters"}), profs = links.filter(l => l.username.toLowerCase().startsWith(p.username.toLowerCase() + "~"));
    const face = h("span.dico.uface", {"aria-hidden": "true"}, p.username[0].toUpperCase()); face.style.setProperty("--c", tints[n % tints.length]); say();
    return h("details.person.ucard", {open: p.username === opened}, h("summary", {}, face, h("div.lwhat", {}, h("div.srcname", {}, h("b", {}, p.username), boss ? h("span.state", {}, "Admin") : null, self ? h("span.state", {}, "You") : null), about,
        playing ? h("div.sub.good", {}, "Watching now: " + playing.what) : null, wants ? h("div.sub.uwants", {}, "Wants their Plex history") : null), h("span.uchev", {"aria-hidden": "true"}, icon("chev"))),
      h("div.ubody", {}, pickLine("users", "#a594ff", "Type of account", "An admin can watch everything and change these settings", role), els, warn,
        pickLine("cup", "#6fcf97", "Sports folder", folderText(p.sport) + (p.sport.booked ? `, ${gb(p.sport.booked)} booked` : ""), lim), folderBar(p.sport),
        who ? [plexPick(p.username, "Follows in Plex", "Their watch history comes over now, then every night"), profs.map(l => plexPick(l.username, "Profile: " + l.label.split(" › ")[1], "Follows in Plex"))] : p.profiles.length ? h("p.sub", {}, "Profiles: " + p.profiles.join(", ")) : null,
        self ? h("p.sub", {}, "Change your own password in ", h("a.link", {href: "#/account"}, "your account"), ".") : [h("details.lrest", {}, h("summary", {}, "Set a new password"), form([h("p.sub", {}, "They're signed out everywhere and sign in again with this one."), field("New password for " + p.username, pw)], "Set password", async () => { await api(where + "/password", {password: pw.value}); toast("Password set. They need to sign in again."); again(p.username); })),
          h("div.acts.uacts", {}, p.twostep ? sure("Turn off two-step sign-in", "Press again: for a lost phone and lost backup codes", () => act(where + "/twostep-off", {}, "Two-step sign-in is off for " + p.username + ".")) : null,
            sure("Delete account", "Press again to delete " + p.username + " and its profiles", () => act(where + "/delete", {}, p.username + " was deleted.")))]));
  };
  // first on the page: how many people, who's watching, and what's waiting
  const num = (ic, c, v, name, sub) => { const x = h("span.dico", {}, icon(ic)), b = h("b", {}, v); x.style.setProperty("--c", c); return [h("div.dtile", {}, x, h("div", {}, b, h("div.dname", {}, name), h("div.sub", {}, sub))), b]; };
  const all = d.people.length, bosses = d.people.filter(p => p.role === "admin").length, wanting = links.filter(l => l.asked).length, busy = new Set(d.watching.map(w => w.user.toLowerCase())).size;
  const [gifts, giftN] = num("gift", "#f0a63a", d.invites.length, "Invites waiting", "Not used yet"), invite = inviteBox({}, async () => pending((await api("people")).invites));
  const top = h("div.dtop", {}, h("div.lline", {}, h("div.dstate" + (wanting ? ".wants" : ""), {}, h("span.dmark", {"aria-hidden": "true"}, icon("users")), h("div", {}, h("b", {}, wanting ? `${wanting === 1 ? "Someone has" : wanting + " people have"} asked for their Plex history` : all === 1 ? "It's just you so far" : `${all} people have an account`),
        h("div.sub", {}, wanting ? "Open their account and pick who they are in Plex." : all === 1 ? "Send someone a link and they make their own account." : "Press someone to change what they can watch."))),
      h("button", {type: "button", onclick: () => { const b = invite[0].querySelector("input"); b.scrollIntoView({block: "center"}); b.focus({preventScroll: true}); }}, "Invite someone")),
    h("div.dtiles.t3", {}, num("users", "#a594ff", all, all === 1 ? "Account" : "Accounts", plural(bosses, "admin"))[0], num("play", "#3fd0b6", busy, "Watching now", busy ? "Right this minute" : "Nobody at the moment")[0], gifts));
  const waiting = h("div"), pending = l => { giftN.textContent = l.length; waiting.replaceChildren(...(l.length ? [h("h3", {}, "Not used yet"), h("ul.libcards", {}, l.map(i => { const t = h("span.dico", {}, icon("gift")); t.style.setProperty("--c", "#f0a63a");
    return h("li.libcard", {}, t, h("div.lwhat", {}, h("b", {}, i.note || "No name"), h("div.sub", {}, `${access(i)}. Ends ${new Date(i.expires * 1000).toLocaleDateString([], {day: "numeric", month: "long"})}`)), h("div.acts", {}, sure("Cancel", "Press again: the link stops working", () => act(`invites/${i.id}/delete`, {}, "Invite cancelled.")))); }))] : [])); };
  pending(d.invites);
  return [top, h("h2", {}, "Accounts"), h("p.mut", {}, "Press someone to choose what they can watch. It saves as you go."), h("div.ucards", {}, d.people.map(person)),
    h("h2", {}, "Invite someone"), h("p.mut", {}, "Makes a link that works once. They choose their own username and password."), invite, waiting,
    plexSettings(px, again)];
}
function inviteBox({name, plex}, done) {       // a form that makes an invite link, and shows it once
  const note = h("input", {maxlength: 60, placeholder: "For example, Mum", value: name || ""}), [els, read] = accessFields({libs: ["movies", "tv"], live: false, record: false, streams: 1}), result = h("div", {"aria-live": "polite"});
  const box = form([field("Who is it for?", note), ...els], "Create invite link", async () => {
    const r = await api("invites", {note: note.value, plex_user: plex ?? null, ...read()}), link = (LIB.url || location.origin) + "/#/invite/" + r.token, box = h("input", {value: link, readonly: true, "aria-label": "Invite link", onfocus: e => e.target.select()});
    result.replaceChildren(h("div.ulink", {}, h("b", {}, "Your link is ready"), h("p.sub", {}, `Send it to them. It works once, for ${r.days} days, and won't be shown again.`), h("div.copy", {}, box, h("button.main", {type: "button", onclick: async () => {
      try { await navigator.clipboard.writeText(link); } catch { box.focus(); box.select(); document.execCommand("copy"); } toast("Link copied."); }}, "Copy"))));
    note.value = name || ""; await done?.();
  });
  box.classList.add("uinvite"); return [box, result];
}
function plexSettings(d, again) {
  if (!d?.people) return [];
  const on = h("input", {type: "checkbox"}); on.checked = d.sync;
  on.onchange = async () => { try { await api("settings", {plex_sync: on.checked}); toast(on.checked ? "It'll catch up every night at 4 am." : "Nightly catching up is off."); } catch (e) { on.checked = !on.checked; toast(e.message); } };
  const now = h("button.btn", {type: "button", onclick: async () => { now.disabled = true; now.textContent = "Working…"; try { const r = await api("settings/plex/sync", {}); toast(r.people ? `${plural(r.people, "account")} caught up, ${plural(r.changed, "change")}.` : "Nobody is linked to Plex yet."); } catch (e) { toast(e.message); } again(); }}, "Catch up now");
  const linked = id => d.links.filter(l => l.plex === id);
  return [h("h2", {}, "Watch history from Plex"), h("p.mut", {}, "Brings over what people have watched in Plex. Plex isn't changed, and nothing watched here is undone."),
    pickLine("cal", "#6cb4ff", "Catch up every night", "At 4 am. Anyone can switch it off for themselves", on), pickLine("conv", "#ffd27a", "Catch up now", `Last read from Plex ${day(d.made)} ${hm(d.made)}`, now),
    h("h3", {}, "People in Plex"), d.people.length ? null : h("p.empty", {}, "Nobody in Plex has watched anything that's in your library."), d.people.map(p => {
      const l = linked(p.id);
      return h("details.person", {}, h("summary", {}, h("b", {}, p.name), h("span.sub", {}, [`${p.watched.toLocaleString()} watched, ${p.part.toLocaleString()} part way`, l.length ? "followed by " + l.map(x => x.label + (x.off ? " (not nightly)" : "")).join(", ") : "not followed", d.invited.includes(p.id) ? "invite waiting" : null].filter(Boolean).join(" · "))),
        h("h3", {}, "They have an account here"), h("p.mut", {}, "Open their account at the top of this page and choose this Plex user. Their history comes over straight away, then every night."),
        h("h3", {}, "They're new"), h("p.mut", {}, "Their history comes over when they use the link, then every night."), inviteBox({name: p.name, plex: p.id}));
    })];
}
// who watched what, on which device, and whether it had to be converted
async function setActivity() {
  const d = await api("settings/activity"), groups = new Map();
  for (const r of d.plays) { const k = day(r.last); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
  const how = r => r.live ? "Live TV" : r.mode === "copy" ? "Direct play" : r.mode ? `Converted${r.height ? ", " + r.height + "p" : ""}` : "";
  const mins = s => s < 3600 ? Math.max(1, Math.round(s / 60)) + " min" : (s / 3600).toFixed(1).replace(/\.0$/, "") + " h";
  const days = [...groups], played = l => h("ul.lines", {}, l.map(r => h("li", {}, h("div", {}, h("b", {}, r.title_id ? h("a", {href: `#/title/${r.title_id}`}, r.what) : r.what),
      h("div.sub", {}, [r.who, r.device, how(r), `${hm(r.at)}${r.last - r.at > 120 ? "–" + hm(r.last) : ""}`].filter(Boolean).join(" · "))))));
  const longest = Math.max(1, ...d.people.map(x => x.secs || 0)), watching = new Set(d.now.map(x => x.user)).size;
  return [h("h2", {}, "Activity"), pageTop("", "play", watching ? `${watching === 1 ? "1 person is" : watching + " people are"} watching` : "Nobody is watching right now", d.plays.length ? `Last played ${ago(d.plays[0].last)}.` : "What people play shows up here."),
    d.now.length ? h("ul.lines", {}, d.now.map(x => h("li", {}, h("div", {}, h("b", {}, x.what), h("div.sub", {}, `${x.user} · ${x.live ? "Live TV" : x.mode === "copy" ? "Direct play" : "Converted " + x.height + "p"} · since ${hm(x.began)}`))))) : null,
    h("h2", {}, "The last 30 days"),
    d.people.length ? h("ul.libcards", {}, d.people.map((x, n) => h("li.libcard", {}, faceIcon(x.who, n), h("div.lwhat", {}, h("b", {}, x.who), h("div.meter.ameter", {"aria-hidden": "true"}, h("i", {"width%": Math.max(2, 100 * (x.secs || 0) / longest)})), h("div.sub", {}, `${x.plays} ${x.plays === 1 ? "thing" : "things"} played · about ${mins(x.secs || 0)}${x.live ? ` · ${x.live} live TV` : ""} · ${Math.round(100 * (x.direct || 0) / Math.max(1, x.plays - (x.live || 0)))}% direct play`))))) : h("p.mut", {}, "Nothing played yet. New plays show here from now on."),
    ...(d.deleted?.length ? [h("h2", {}, "Deleted recordings"), h("p.mut", {}, "Recordings the clean-up removed (Settings > Live TV & DVR), kept on this list for 90 days."),
      h("ul.lines", {}, d.deleted.map(r => h("li", {}, h("div", {}, h("b", {}, r.title), h("div.sub", {}, [r.chname, "recorded " + day(r.recorded), gb(r.size), "booked by " + r.who, "deleted " + day(r.at) + " " + hm(r.at), r.why].join(" · "))))))] : []),
    h("h2", {}, "History"), h("p.mut", {}, groups.size ? "Each time something was played, kept for 90 days." : "Nothing yet. It's kept for 90 days."),
    groups.size ? [h("h3.dayhead", {}, days[0][0]), played(days[0][1])] : null,          // the latest day, and the rest folded away (0.70.3)
    days.slice(1).map(([k, l]) => h("details.person", {}, h("summary", {}, h("b", {}, k), h("span.sub", {}, `${l.length} played`)), played(l)))];
}

// what's missing or doubled up, found from the files themselves
// Library health: on the Reports page since 0.70.1. Read once per visit, so the page refreshing itself doesn't read it again
let HEALTH = null;
function healthParts() {
  const eps = l => l.length > 12 ? l.slice(0, 12).join(", ") + "…" : l.join(", ");
  const parts = {
    gaps: ["Missing episodes", "Episodes missing between ones you have. New episodes still to come aren't counted.", d => { const shows = new Map();
      for (const g of d.gaps) { if (!shows.has(g.id)) shows.set(g.id, {title: g.title, seasons: []}); shows.get(g.id).seasons.push(g); }
      return [shows.size ? plural(shows.size, "show") : "None", [...shows].map(([id, x]) => h("li", {}, h("div", {}, h("b", {}, h("a", {href: `#/title/${id}`}, x.title)),
        h("div.sub", {}, x.seasons.map(g => `Season ${g.season}: episode${g.count > 1 ? "s" : ""} ${eps(g.missing)}`).join(" · ")))))]; }],
    dupes: ["More than one copy", "The same film or episode twice in one library. A 4K copy in its own library isn't counted.", d => [d.dupes.length ? d.dupes.length.toLocaleString() + " found" : "None",
      d.dupes.map(x => h("li", {}, h("div", {}, h("b", {}, h("a", {href: `#/title/${x.id}`}, x.title + (x.ep ? ` S${x.season} E${x.ep}` : ""))), ...x.files.map(f => h("div.sub", {}, `${f.path} · ${gb(f.size)}`)))))]],
    nopic: ["No poster", "Titles that show a plain tile instead of a picture.", d => [d.nopic.length ? plural(d.nopic.length, "title") : "None", d.nopic.map(t => h("li", {}, h("a", {href: `#/title/${t.id}`}, t.title + (t.year ? ` (${t.year})` : ""))))]]};
  const H = HEALTH, boxes = Object.entries(parts).map(([k, [name, about, make]]) => {
    const said = h("span.sub", {}, "Looking…"), body = h("div.sportset", {}, h("p.mut", {}, about)), box = foldCard({open: !!H.open[k], ontoggle: () => { H.open[k] = box.open; }}, tintIcon(...{gaps: ["devices", "#6cb4ff"], dupes: ["conv", "#a594ff"], nopic: ["film", "#f0a63a"]}[k]), [h("b", {}, name), said], body);
    H.read.then(d => { const [n, rows] = make(d); said.textContent = n; if (rows.length) body.append(h("ul.lines", {}, rows)); }, e => { said.textContent = "Couldn't look"; body.append(h("p.mut", {}, e.message)); });
    return box; });
  return [h("h2", {}, "Library health"), h("p.mut", {}, "Things Tellynest noticed by itself. Press one to see the list."), h("div.ucards", {}, boxes)];
}

async function setReports({act, again, quiet}) {
  if (!quiet || !HEALTH) HEALTH = {open: HEALTH?.open || {}, read: api("settings/health")};
  const [d, subs] = await Promise.all([api("settings/reports"), api("settings/bazarr").catch(() => null)]);
  const reply = g => { const t = h("textarea", {rows: 3, maxlength: 300, "aria-label": "Reply"}, "We had a look and couldn't find a problem.");
    const box = h("dialog.ask", {"aria-label": "Dismiss"}, h("h2", {}, "Dismiss"), h("div.sub", {}, `${g.title}. This goes to ${g.people.map(p => p.who).join(", ")}.`), t,
      h("div.acts", {}, h("button.main", {onclick: () => { box.close(); act(`reports/${g.id}/act`, {what: "dismiss", reply: t.value}, "Dismissed."); }}, "Dismiss and send"), h("button.quiet", {onclick: () => box.close()}, "Cancel")));
    box.addEventListener("close", () => box.remove()); document.body.append(box); box.showModal(); };
  const item = g => h("li", {}, h("div", {},
      h("b", {}, g.title_id ? h("a", {href: `#/title/${g.title_id}`}, g.title) : g.title), g.state === "fixing" ? h("span.sub", {}, "  · Being fixed") : null,
      ...g.people.map(p => h("div.sub", {}, `${p.who}: ${p.reason}${p.note ? ` "${p.note}"` : ""} · ${ago(p.at)}`)),
      h("div.sub.rfile", {}, `${g.path.split("/").pop()} · ${gb(g.size)}`), g.facts && !(g.check && !g.check.checking) ? h("div.sub", {}, g.facts) : null,
      g.here ? null : h("div.sub", {}, "This file isn't in the library any more."),
      g.check ? g.check.checking ? h("div.sub", {}, "Checking the file…") : h("div.rcheck" + (g.check.ok ? ".ok" : ".bad"), {}, g.check.lines.map(x => h("div", {}, x))) : null,
      g.sending ? h("div.sub", {}, `Sending it to ${g.fixer}…`) : g.job ? h("div.sub", {}, g.job) : null),
    h("div.acts", {}, g.can_fix && !g.sending ? [sure("Find a new copy", "Press again to replace it", () => act(`reports/${g.id}/act`, {what: "replace"}, `Sent to ${g.fixer}.`)),
        h("button.quiet", {onclick: () => act(`reports/${g.id}/act`, {what: "search"}, `${g.fixer} will search.`)}, "Search again")] : null,
      g.here && !g.check?.checking ? h("button.quiet", {onclick: () => act(`reports/${g.id}/check`, {}, "Checking it now.")}, "Check file") : null,
      h("button.quiet", {onclick: () => reply(g)}, "Dismiss")));
  if (d.open.some(g => g.check?.checking || g.sending)) { const next = () => { if (document.querySelector(".setbody [data-sure]")) setTimer = setTimeout(next, 4000); else again(); }; setTimer = setTimeout(next, 4000); }
  const fixing = d.open.filter(g => g.state === "fixing").length, todo = d.open.length - fixing;
  return [h("h2", {}, "Reports"), pageTop(todo ? "wants" : "", todo ? "flag" : "ok", todo ? `${plural(todo, "problem")} to look at` : fixing ? `${plural(fixing, "problem")} being fixed` : "No problems reported", d.open.length ? "Whoever reported it is told in their bell when it's dealt with." : "People press Something's wrong on a film or episode, and it shows here."),
    d.open.length ? [h("h2", {}, "Problems people reported"), h("ul.lines", {}, d.open.map(item)),
      h("details.lrest", {}, h("summary", {}, "What the buttons do"), h("p.sub", {}, "Find a new copy removes the file through Radarr or Sonarr (it stays in their recycle bin for 7 days), blocks the release it came from and searches for another."), h("p.sub", {}, "Search again keeps the file and only searches."))] : null,
    d.done.length ? h("h2", {}, "Finished") : null, d.done.length ? h("ul.lines", {}, d.done.map(r => h("li", {}, h("div", {}, h("b", {}, r.title),
      h("div.sub", {}, `${r.who || r.username}: ${r.reason} · ${r.state === "fixed" ? "Fixed" : "Dismissed" + (r.reply ? ` ("${r.reply}")` : "")} · ${ago(r.updated)}`))))) : null,
    subs ? subtitleParts(subs) : null, healthParts()];
}

// 0.69: Bazarr: what it's still looking for and what people asked for. On the Reports page since 0.70.1
function subtitleParts(d) {
  const m = d.missing, out = [];
  if (d.on) {
    const row = (n, k) => h("li", {}, h("div", {}, n), k ? h("span.sub", {}, plural(k, "episode")) : null), more = m && h("details.person", {}, h("summary", {}, h("b", {}, "All of them"), h("span.sub", {}, plural(m.shows.length, "show") + (m.films.length ? `, ${plural(m.films.length, "film")}` : ""))), h("ul.lines", {}, m.shows.map(([n, k]) => row(n, k)), m.films.map(n => row(n))));
    out.push(h("h2", {}, "Missing subtitles"), !m ? h("p.mut", {}, "Bazarr is being asked. Look again in a few minutes.") : !m.episodes && !m.films.length ? h("p.mut", {}, "Nothing. Everything Bazarr looks after has subtitles.")
      : [h("p", {}, [m.episodes ? plural(m.episodes, "episode") : null, m.films.length ? plural(m.films.length, "film") : null].filter(Boolean).join(" and ") + " have none yet."), h("p.mut", {}, `Bazarr keeps looking by itself. Checked ${ago(m.made)}.`), m.shows.length + m.films.length > 5 ? [h("ul.lines", {}, m.shows.slice(0, 5).map(([n, k]) => row(n, k))), more] : h("ul.lines", {}, m.shows.map(([n, k]) => row(n, k)), m.films.map(n => row(n)))]);
    out.push(h("h2", {}, "Subtitles people asked for"), h("p.mut", {}, "In the player: Find subtitles when there are none, and Subtitles wrong? when there are. Kids' profiles don't have these."),
      d.jobs.length ? h("ul.lines", {}, d.jobs.map(j => h("li", {}, h("div", {}, h("b", {}, j.title), h("div.sub", {}, `${j.who}: ${j.what}  ·  ${ago(j.at)}`), h("div.sub", {}, j.state === "queued" || j.state === "claimed" ? "Being done now" : j.note))))) : h("p.mut", {}, "Nothing yet."));
  }
  else if (d.host) out.push(h("h2", {}, "Missing subtitles"), h("p.mut", {}, "This server's own job looks after Bazarr here, and it isn't running at the moment."));
  return out;
}

// its address and key, on servers without a job of their own: on the Radarr & Sonarr page
async function bazarrPart(again) {
  const d = await api("settings/bazarr"); if (d.host) return [];
  const rows = Object.entries(d.links).map(([k, a]) => {
    const url = h("input", {value: a.url, placeholder: "http://192.168.1.20:6767", autocomplete: "off", spellcheck: "false", "aria-label": a.name + " address"}), key = h("input", {type: "password", autocomplete: "off", placeholder: a.key ? "Kept (leave empty to keep it)" : "API key", "aria-label": a.name + " API key"}), said = h("span.sub", {"aria-live": "polite"});
    const test = h("button", {type: "button", onclick: async () => { said.textContent = "Trying…"; test.disabled = true;
      try { const r = await api("settings/bazarr/test", {kind: k, url: url.value.trim(), key: key.value.trim()}); said.textContent = (r.ok ? "✓ " : "✗ ") + r.said; } catch (e) { said.textContent = "✗ " + e.message; } test.disabled = false; }}, "Test");
    return {k, url, key, box: h("div.arrrow", {}, h("b", {}, a.name), field("Address", url), field("API key", key), h("div.acts", {}, test, said))}; });
  return [h("h2", {}, "Bazarr"), h("p.mut", {}, "Optional. With Bazarr connected, people can find subtitles and fix bad ones from the player. Its API key is in Bazarr under Settings > General. Leave the 4K one empty if you don't have a second Bazarr."),
    form(rows.map(r => r.box), "Save", async () => { await api("settings/bazarr", {change: Object.fromEntries(rows.map(r => [r.k, {url: r.url.value.trim(), key: r.key.value.trim()}]))}); toast("Saved."); again(); })];
}
let olderBackups = false;            // stays open after deleting one of them
async function setBackups({act, again}) {
  const d = await api("settings"), b = d.backup, pick = (l, v) => h("select", {}, l.map(([k, n]) => h("option", {value: k, selected: k === v}, n))), KIND = {auto: "Nightly", manual: "Made by you", "before-restore": "Made before a restore"};
  let was = {on: b.on, hour: b.hour, keep: b.keep}, going = Promise.resolve();
  const on = h("input", {type: "checkbox"}), hour = pick([...Array(24).keys()].map(i => [i, String(i).padStart(2, "0") + ":00"]), b.hour), keep = pick([[7, "7 days"], [14, "14 days"], [30, "30 days"]], b.keep), ask = h("div.dagree", {hidden: true, role: "alert"}); on.checked = b.on;
  // saved as it's changed, one at a time; what's shown goes back if it wasn't saved
  const put = change => going = going.then(async () => { try { await api("settings", {backup: {...was, ...change}}); was = {...was, ...change}; toast("Saved."); } catch (e) { toast(e.message); } on.checked = was.on; hour.value = was.hour; keep.value = was.keep; hour.disabled = keep.disabled = !was.on; });
  on.onchange = () => { ask.hidden = true; put({on: on.checked}); }; hour.onchange = () => { ask.hidden = true; put({hour: +hour.value}); }; hour.disabled = keep.disabled = !b.on;
  keep.onchange = () => { const n = +keep.value; ask.hidden = true; if (n >= was.keep) return put({keep: n});
    ask.replaceChildren(h("div", {}, h("b", {}, `Keep only ${n} days?`), h("div.sub", {}, "Older nightly backups are deleted for good.")), h("div.acts", {}, h("button.main", {type: "button", onclick: () => { ask.hidden = true; put({keep: n}); }}, "Yes, delete them"), h("button.quiet", {type: "button", onclick: () => { ask.hidden = true; keep.value = was.keep; }}, "Cancel"))); ask.hidden = false; };
  const done = async () => { toast("Backup restored."); await load(); route(); }, chosen = h("div"), file = h("input", {type: "file", accept: ".gz", hidden: true, "aria-label": "Choose a backup file", onchange: () => { const x = file.files[0]; chosen.replaceChildren(...(x ? [h("span.sub", {}, x.name + " "), sure("Restore this file", "Press again to replace what's here", async () => {
    try { const r = await fetch("/api/backups/upload", {method: "POST", headers: {"Content-Type": "application/gzip"}, body: x}), j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "That didn't work."); await done(); } catch (e) { toast(e.message); } })] : [])); }});
  const row = x => h("li.libcard", {}, tintIcon("backup", "#3fd0b6"), h("div.lwhat", {}, h("b", {}, `${day(x.made)} ${hm(x.made)}`), h("div.sub", {}, `${KIND[x.kind]}, ${small(x.size)}`)), h("div.acts", {}, h("a.quietlink", {href: "/api/backups/" + x.name, download: ""}, "Download"),
      sure("Restore", "Press again to replace what's here", async () => { try { await api(`backups/${x.name}/restore`, {}); await done(); } catch (e) { toast(e.message); } }), sure("Delete", "Press again to delete", () => act(`backups/${x.name}/delete`, {}, "Deleted."))));
  const older = d.backups.length > 1 ? h("details.person", {open: olderBackups, ontoggle: () => { olderBackups = older.open; }}, h("summary", {}, h("b", {}, "Earlier backups"), h("span.sub", {}, plural(d.backups.length - 1, "backup"))), h("ul.libcards", {}, d.backups.slice(1).map(row))) : null;
  const last = d.backups[0], old = last && Date.now() / 1000 - last.made > 8 * 86400;
  return [h("h2", {}, "Backups"), pageTop(!last || old ? "wants" : "", !last || old ? "backup" : "ok", !last ? "No backup yet" : old ? "The last backup is old" : "You're backed up", last ? `Last one ${ago(last.made)}.` : "Press Back up now to make the first one.", h("button.main", {type: "button", onclick: () => act("backups", {}, "Backed up.")}, "Back up now")),
    h("p.sub", {}, "Saves accounts, places in films, favourites, series to record and these settings. Films, shows and recordings aren't included."),
    last ? [h("ul.libcards", {}, row(last)), older] : null,
    h("h2", {}, "Every night"), h("div.vrows", {}, pickLine("backup", "#3fd0b6", "Back up every night", "By itself, while nobody's watching", on), pickLine("cal", "#6cb4ff", "At", "The time it starts", hour), pickLine("libs", "#f0a63a", "Keep them for", "Older nightly ones are deleted", keep)), ask,
    h("h2", {}, "Restore from a file"), pickLine("conv", "#a594ff", "Use a backup you downloaded", "Your own account stays as it is now, and a backup is made first", h("button.btn", {type: "button", onclick: () => file.click()}, "Choose a file")), file, h("div.acts", {}, chosen)];
}

// ---------- pages ----------
function route() {
  if (LIB) tourBtn();
  closePlayer(); meMenu(false); noCardMenu();
  if (!LIB) return;
  const [, a, b, c, d] = location.hash.split("/");
  settingsWindow(a);
  document.querySelectorAll("#top nav a,#setlink").forEach(n => n.classList.toggle("on", n.hash === "#/" + (a || "")));
  if (a !== "search") $("#search").value = "";
  if (a === "films") section("film", b, c); else if (a === "shows") section("show", b, c); else if (a === "live" && LIB.live) { live.q = ""; gridPage(); } else if (a === "tvguide") return location.replace("#/live"); else if (a === "guide" && LIB.live) guidePage(b); else if (a === "recordings" && LIB.recs) recordingsPage(); else if (a === "watchlist") watchlistPage(); else if (a === "account") accountPage(b); else if (a === "me") mePage(b); else if (a === "list") listPage(+b); else if (a === "tv") accountPage("devices", b);
  else if (a === "settings" && LIB.role === "admin") { if (b === "languages") return location.replace("#/account/playback"); settingsPage({shares: "users", network: "remote"}[b] || b); }
  else if (a === "people") return location.replace("#/settings/users");
  else if (a === "title") titlePage(b, c, d);
  else if (kidsOnly() && (a === "discover" || a === "calendar")) home();
  else if (a === "discover") b ? discoverPage(decodeURIComponent(b)) : discoverHome();
  else if (a === "calendar") calendarPage();
  else if (a === "sports") sportsPage();
  else if (a === "night") nightPage(b); else if (a === "trip") tripPage(b);
  else if (a === "soon") soonPage(b); else if (a === "person" && b) personPage(b, c, d);
  else if (a === "search" && b) search(decodeURIComponent(b)); else home();
}
addEventListener("hashchange", () => { if (location.hash.startsWith("#/invite/")) return invitePage(location.hash.slice(9)); if (location.hash.startsWith("#/reset/")) return resetPage(location.hash.slice(8)); const to = TRAIL.moved(); route(); TRAIL.settle(to); });
$("#search").oninput = e => { const q = e.target.value.trim(); history.replaceState(history.state, "", q ? "#/search/" + encodeURIComponent(q) : "#/"); route(); };
(async () => {
  if (location.hash.startsWith("#/invite/")) return invitePage(location.hash.slice(9));
  if (location.hash.startsWith("#/reset/")) return resetPage(location.hash.slice(8));
  const s = await fetch("/api/setup").then(r => r.ok ? r.json() : {}).catch(() => ({}));       // 0.53: a brand-new install, with no accounts yet
  if (s.needed) return setupPage();
  load().then(route).catch(() => { if (!LIB) loginPage(); });
})();
