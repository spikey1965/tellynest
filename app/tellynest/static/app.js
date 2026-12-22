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

function loginPage() {
  $("#top").hidden = true;
  const err = h("p.err", {role: "alert"});
  const u = h("input", {name: "username", autocomplete: "username", autocapitalize: "none", required: true});
  const p = h("input", {name: "password", type: "password", autocomplete: "current-password", required: true});
  // two-step sign-in, away from home only: asked for after the password
  const code = h("input", {name: "code", autocomplete: "one-time-code", inputmode: "numeric", maxlength: 20, spellcheck: false}), codeL = h("label", {hidden: true}, "Code from your authenticator app", code,
    h("span.sub", {}, "Lost your phone? Type one of your backup codes instead."));
  show(h("form.login", {onsubmit: async e => {
    e.preventDefault(); err.textContent = "";
    try { await api("login", {username: u.value.trim(), password: p.value, ...(codeL.hidden ? {} : {code: code.value.trim()})}); await load(); if (LIB.profile?.others) return whoPage(); route(); }
    catch (x) { if (x.data?.code && codeL.hidden) { codeL.hidden = false; code.focus(); } else err.textContent = x.message; if (!codeL.hidden) code.value = ""; }
  }}, h("img", {src: "/static/icon.svg", width: 56, height: 56, alt: ""}), h("h1", {}, "Sign in to Tellynest"),
    h("label", {}, "Username", u), h("label", {}, "Password", p), codeL, err, h("button.main", {}, "Sign in")));
  u.focus();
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
    h("a", {href: "#/watchlist", onclick: () => meMenu(false)}, "Watchlist"), h("button", {onclick: signOut}, "Sign out")].filter(Boolean));      // replaceChildren would show a gap as "null"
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
    h("div.acts", {}, h("button", {onclick: save}, "Save screen time"), on ? h("button.quiet", {onclick: async () => { try { await api(`profiles/${encodeURIComponent(p.name)}/more`, {}); toast(`30 more minutes for ${p.display} today.`); again(); } catch (e) { toast(e.message); } }}, "+30 minutes today") : null,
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
  const box = h("dialog.ask", {"aria-label": "Something's wrong"}, h("h2", {}, "Something's wrong"), h("div.sub", {}, what), form);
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
  $("#bellmenu").replaceChildren(h("b", {}, "Notices"), ...(BELL.items.length ? BELL.items.map(n => h(n.title_id ? "a" : "span", {class: "bellitem" + (n.seen ? "" : " new"), href: n.title_id ? "#/title/" + n.title_id : null, onclick: () => bellMenu(false)},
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
async function shrink(file) {
  const i = await createImageBitmap(file).catch(() => { throw new Error("That picture can't be read. Try a JPG or PNG."); }), n = Math.min(i.width, i.height), c = h("canvas", {width: 192, height: 192});
  const x = c.getContext("2d"); x.fillStyle = "#1c2430"; x.fillRect(0, 0, 192, 192); x.drawImage(i, (i.width - n) / 2, (i.height - n) / 2, n, n, 0, 0, 192, 192);
  return c.toDataURL("image/jpeg", .85).split(",")[1];
}
function picturePart() {
  const face = h("div.face.mine", {}, avatar()), said = h("p.err", {role: "alert"}), off = h("button.quiet", {hidden: !LIB.picture, onclick: () => save("")}, "Remove");
  const save = async data => { said.textContent = ""; try { LIB.picture = (await api("account/picture", {picture: data})).picture; topRight(); face.replaceChildren(avatar()); off.hidden = !LIB.picture; toast(LIB.picture ? "Picture saved." : "Picture removed."); } catch (e) { said.textContent = e.message; } };
  const pick = h("input", {type: "file", accept: "image/jpeg,image/png,image/webp", hidden: true, onchange: async () => { const f = pick.files[0]; pick.value = ""; if (f) try { await save(await shrink(f)); } catch (e) { said.textContent = e.message; } }});
  const kind = !LIB.profile || LIB.profile.main ? (LIB.role === "admin" ? "Admin account" : "Viewer account") : kidsOnly() ? `Profile, up to age ${AGE[LIB.profile.limit]}` : "Profile";
  return [h("div.who", {}, face, h("div", {}, h("h1", {}, myName()), h("p.mut", {}, kind), h("button", {onclick: () => pick.click()}, "Change picture"), " ", off, pick)), said];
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
function onNow() {
  const favs = live.list.filter(c => c.fav), l = (favs.length ? favs : live.list.filter(c => c.now)).slice(0, 20), t = Date.now() / 1000;
  return slider(favs.length ? "On now: your favourites" : "On now", l.map(c => wideCard(`Watch ${c.name}${c.now ? ": " + c.now.title : ""}`, c.logo ? h("img.logo", {src: c.logo, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}) : null, c.logo ? "" : c.name,
    c.now ? c.now.title : c.name, c.now ? `${c.name}  ·  until ${hm(c.now.stop)}` : "No guide for this channel", c.now ? Math.min(100, 100 * (t - c.now.start) / (c.now.stop - c.now.start)) : null, () => openLive(c))), {wide: true, all: "#/live"}) || h("section", {hidden: true});
}
function feature(picks) {
  const box = h("section.feat", {"aria-label": "Featured"}), dots = h("div.dots"), cache = {};
  let cur = 0;
  const open = async n => {
    const p = picks[n]; let t; cur = n;
    try { t = cache[p.id] ||= await api("title/" + p.id); } catch { return; }
    const it = upNext(t), f = it.files[0], show_ = t.kind === "show", img = h("img.back", {src: t.fanart, alt: ""}); img.addEventListener("error", () => img.remove());
    dots.replaceChildren(...picks.map((x, i) => h("button", {"aria-label": x.title, "aria-current": i === n ? "true" : null, onclick: () => open(i).then(() => dots.children[i]?.focus())})));
    box.replaceChildren(img, h("div.feattext", {}, h("div.kick", {}, show_ ? "New on TV" : "New film"), titleMark(t),
      h("div.facts", {}, [t.year, !show_ && t.runtime ? t.runtime + " min" : null, t.cert, t.rating ? "★ " + t.rating : null, t.genres.slice(0, 3).join(", ")].filter(Boolean).join("  ·  ")), h("p", {}, t.overview),
      h("div.acts", {}, h("button.main", {onclick: () => openPlayer(t, it, f, it.pos)}, (it.pos ? "Resume" : "Play") + (show_ ? " " + epName(it) : "")), h("a.btn", {href: "#/title/" + t.id}, "More info"))), dots);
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
  const at = location.hash;
  if (LIB.live) { try { await liveLoad(); } catch { live.list = []; } if (location.hash !== at || P || !LIB) return; }
  const nf = recent("film").filter(t => !t.watched), ns = recent("show"), rows = homeRowsOn();
  let because = [];
  if (rows.includes("because")) { try { because = await api("home/because"); } catch {} if (location.hash !== at || P || !LIB) return; }
  let season = {};
  if (rows.includes("season")) { try { season = await api("home/season"); } catch {} if (location.hash !== at || P || !LIB) return; }
  let now = LIB.live && rows.includes("onnow") ? onNow() : null, sp = null;
  if (LIB.live && rows.includes("sport")) { try { sp = await api("live/sport"); } catch {} if (location.hash !== at || P || !LIB) return; }
  const by = new Map(LIB.titles.map(t => [t.id, t]));
  const make = {banner: () => feature([nf[0], ns[0], nf[1], ns[1], nf[2]].filter(Boolean)), continue: () => contShelf(), watchlist: () => slider("Watchlist", saved().slice(0, 20), {all: "#/watchlist"}), onnow: () => now, sport: () => sportRow(sp), night: () => nightCard(),
    because: () => because.map(b => slider("Because you watched " + b.title, poster(b.items.map(i => by.get(i)).filter(t => t && !t.watched).slice(0, 20)))),
    season: () => season.season ? [slider(season.name, poster(season.films.map(i => by.get(i)).filter(Boolean))),
      slider(season.episodes_name || "", season.episodes.map(e => seasonEp(e)), {wide: true})] : null,
    newfilms: () => newShelf("film"), newtv: () => newShelf("show"), soon: () => soonShelf(), rated: () => ratedShelf("film"), genres: () => genreShelves("film", 1)};
  show(rows.map(r => make[r]?.()).flat(), h("p.sub.homefoot", {}, LIB.role === "admin" ? [`${LIB.scan.titles} titles, ${LIB.scan.files} files. `, h("button.quiet", {onclick: rescan}, "Rescan library"), " "] : null,
    h("a.quietlink", {href: "#/account/home"}, "Change this page")));
  if (!now) return;
  clearInterval(live.timer);
  live.timer = setInterval(async () => { if (!now.isConnected || !LIB) return clearInterval(live.timer); if (P || document.hidden || now.contains(document.activeElement)) return; try { await liveLoad(); } catch { return; } const x = now.querySelector(".row")?.scrollLeft || 0, n = onNow(); now.replaceWith(n); now = n; if (n.querySelector(".row")) n.querySelector(".row").scrollLeft = x; }, 60000);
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
  show(h("section.hero", {}, picture(t), h("div", {}, h("h1", {}, t.title), h("div.mut", {}, [t.year, t.cert, t.runtime && t.kind === "film" ? t.runtime + " min" : null, t.genres.slice(0, 3).join(", ")].filter(Boolean).join("  ·  ")), h("div.mut", {}, soonWhen(t).join("  ·  ") || "No release date yet")),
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
  const next = wide ? [`/api/art/${x.id}/fanart`, `/api/art/${x.id}/poster`] : [];      // the episode's picture, then the show's backdrop, then its poster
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
  const bg = h("div.mebg"); if (last) { const i = new Image(); i.onload = () => bg.style.backgroundImage = `url("${i.src}")`; i.src = `/api/art/${last.id}/fanart`; }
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
      l.slice(0, 3).map((x, i) => sport ? h("span.calent.game" + (i ? "" : ".lead"), {}, badge({name: x.g.league, badge: x.g.badge}), h("span", {}, x.title)) : h("span.calent" + (i ? "" : ".lead"), {}, h("img", {src: x.poster, alt: "", loading: "lazy"}), h("span", {}, x.title))),
      l.length > 3 ? h("span.calmore", {}, `+${l.length - 3} more`) : null));
  }
  const tab = (k, name) => h("button" + (want === k ? ".on" : ""), {type: "button", "aria-pressed": String(want === k), onclick: () => calendarPage(k, k === "sport" || sport ? null : shown, null)}, name);
  const again = () => calendarPage(want, shown, null);
  // 0.61: a day of games: who, when, on which channel, and Record when it's in the TV guide
  const gameLine = (x, box) => { const g = x.g, c = g.channels[0], t = Date.now() / 1000, on = c && c.start <= t && c.stop > t;
    return h("li.evline", {}, badge({name: g.league, badge: g.badge}), h("div", {}, h("b", {}, g.name), h("div.sub", {}, [g.league, g.timed ? hm(g.start) : "time not known yet", c ? g.channels.slice(0, 3).map(c => c.name).join(", ") + (g.channels.length > 3 ? ` and ${g.channels.length - 3} more` : "") : "not in the TV guide yet"].join("  ·  "))),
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
    (sp.looking.length ? ` Still getting games for ${names(sp.looking)}: look again in a few minutes.` : "") + (sp.nokey ? " Only games in the TV guide show" + (LIB.role === "admin" ? " until you add a TheSportsDB key in Settings > Sports data." : ".") : "")), add);
}
// Discover: the latest films and series, whether they're here or not. Made every morning on the NAS.
const DISC = {at: 0, d: null};
async function discoverLoad(fresh) { if (fresh || !DISC.d || Date.now() - DISC.at > 300000) { DISC.d = await api("discover"); DISC.at = Date.now(); } return DISC.d; }
function dTile(t) {
  const tag = t.id ? h("span.tag.seen", {}, "In library") : t.request ? h("span.tag", {}, t.request.state === "available" ? "Downloaded" : "Requested") : null;
  const soon = t.kind === "film" ? t.cinema : t.started, ahead = soon && soon > new Date().toISOString().slice(0, 10);
  return h("a.tile", {href: "#/discover/" + enc(t.key)}, picture(t, [tag, h("div.badges.b", {}, dlTag(t.id, t.key))]), h("div.name", {}, t.title), h("div.sub", {}, ahead ? (t.kind === "film" ? "In cinemas " : "Starts ") + niceWhen(soon) : [t.year, t.kind === "show" ? "Series" : "Film"].filter(Boolean).join("  ·  ")));
}
async function discoverHome() {
  const at = location.hash; let d;
  try { d = await discoverLoad(); } catch (e) { return show(h("p.empty", {}, e.message)); }
  if (location.hash !== at) return;
  const rows = d.rows.map(r => slider(r.name, r.items.map(dTile)));
  show(h("div.bar", {}, h("h1", {}, "Discover")), h("p.mut", {}, "New and popular films and series, whether they're in the library or not." + (d.may_request ? " Open one to request it." : "")),
    rows.length ? rows : h("p.empty", {}, "Nothing here yet. Discover fills in each morning."));
}
async function discoverPage(key) {
  const at = location.hash; let d;
  try { d = await discoverLoad(); } catch (e) { return show(h("p.empty", {}, e.message)); }
  if (location.hash !== at) return;
  const t = [...d.rows.flatMap(r => r.items), ...(d.more || [])].find(x => x.key === key);
  if (!t) return show(h("p.empty", {}, "That one has dropped out of Discover."));
  const day = s => s ? new Date(s + "T12:00").toLocaleDateString("en-GB", {day: "numeric", month: "short", year: "numeric"}) : "";
  const facts = [t.year, t.cert, t.kind === "film" && t.runtime ? t.runtime + " min" : null, t.kind === "show" && t.seasons ? plural(t.seasons, "season") : null, t.rating && !Object.keys(t.scores || {}).length ? "★ " + t.rating : null, t.genres.join(", ")].filter(Boolean).join("  ·  ");
  const when = (t.kind === "film" ? [t.cinema ? "In cinemas " + day(t.cinema) : "", t.home ? "To stream or buy " + day(t.home) : ""] : [t.network, t.latest ? "Latest: " + t.latest.replace(/(\d{4}-\d\d-\d\d)/, (_, x) => day(x)) : ""]).filter(Boolean).join("  ·  ");
  const said = h("p.mut", {role: "status"}, t.request ? t.request.said + (t.request.note ? ": " + t.request.note : "") : "");
  const keep = h("button", {onclick: async () => { const on = !t.saved; keep.disabled = true;
    try { await api("discover/watchlist", {key: t.key, on}); t.saved = on; await load(); toast(on ? "Added to your watchlist." : "Removed from your watchlist."); } catch (e) { toast(e.message); } keep.disabled = false; keep.textContent = t.saved ? "Remove from watchlist" : "Add to watchlist"; }},
    t.saved ? "Remove from watchlist" : "Add to watchlist");
  const ask = d.may_request && !t.id && (!t.request || t.request.state === "failed") ? h("button.main", {onclick: async () => { ask.disabled = true;
    try { const r = await api("discover/request", {key: t.key}); t.request = {state: r.state, said: r.said, note: ""}; said.textContent = r.said + ". It reaches Seerr within a minute."; ask.remove(); DISC.at = 0; }
    catch (e) { toast(e.message); ask.disabled = false; } }}, "Request") : null;
  const play = t.id ? h("a.btn.main", {href: "#/title/" + t.id}, "Play") : null;
  const trailer = t.trailer ? h("a.btn", {href: "https://www.youtube.com/watch?v=" + encodeURIComponent(t.trailer), target: "_blank", rel: "noopener noreferrer"}, "Trailer ↗") : null;
  const cast = t.cast.length ? h("p.mut", {}, "Starring " + t.cast.slice(0, 6).map(c => c.name).join(", ")) : null;
  show(h("section.hero", {}, picture(t), h("div", {}, h("h1", {}, t.title), h("div.mut", {}, facts), when ? h("div.mut", {}, when) : null),
    h("div.long", {}, h("p", {}, t.overview || "No description yet."), cast, h("div.acts", {}, play, ask, trailer, keep), said, dlLine(t.id, t.key))));
  if (innerWidth > 700) { const hero = $("#page .hero"), l = hero.lastChild; hero.children[1].append(...l.childNodes); l.remove(); }
}
async function rescan() {
  try {
    await api("scan", {}); toast("Rescanning…");
    do { await new Promise(r => setTimeout(r, 1500)); await load(); } while (LIB.scan.running);
    toast(LIB.scan.error || "Library is up to date."); route();
  } catch (e) { toast(e.message); }
}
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
// ---------- Recommended, Library, Collections, Categories ----------
const WORD = {film: "films", show: "shows"}, some = (kind, n) => n + " " + (n === 1 ? kind : WORD[kind]), enc = encodeURIComponent;
const tabs = (kind, on) => h("div.tabbar", {}, h("h1", {}, kind === "film" ? "Films" : "TV Shows"), h("nav.tabs", {"aria-label": kind === "film" ? "Films" : "TV Shows"},
  ["recommended", "library", "collections", "categories"].map(t => h("a", {href: `#/${WORD[kind]}/${t}`, "aria-current": t === on ? "page" : null}, t[0].toUpperCase() + t.slice(1)))));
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
    c ? slider((kind === "film" ? "Collection: " : "From ") + c.n, poster(c.l.sort((a, b) => (a.year || 0) - (b.year || 0)).slice(0, 20)), {all: `#/${WORD[kind]}/collections/${enc(c.n)}`}) : null, genreShelves(kind, 3), soonShelf(kind));
}
function collections(kind, name) {
  const all = collMap(kind), l = name && all.get(name);
  if (l) return group(kind, "collections", name, [...l].sort((a, b) => (a.year || 0) - (b.year || 0) || a.title.localeCompare(b.title)));
  const names = [...all].sort((a, b) => kind === "film" ? a[0].localeCompare(b[0]) : b[1].length - a[1].length || a[0].localeCompare(b[0]));
  show(tabs(kind, "collections"), h("div.bar", {}, h("h2", {}, kind === "film" ? "Film series " : "By channel or service ", h("span.mut", {}, names.length))),
    names.length ? h("div.grid", {}, names.map(([n, l]) => { const f = kind === "film" ? [...l].sort((a, b) => (a.year || 0) - (b.year || 0))[0] : best(l)[0];
      return h("a.tile.stack", {href: `#/${WORD[kind]}/collections/${enc(n)}`}, picture({title: n, poster: f.poster}, h("span.tag", {}, l.length)), h("div.name", {}, n), h("div.sub", {}, some(kind, l.length))); })) : h("p.empty", {}, "No collections yet. One appears when you have two or more " + WORD[kind] + " that belong together."));
}
function categories(kind, name) {
  const all = genreMap(kind), l = name && all.get(name), used = new Set();
  if (l) return group(kind, "categories", name, best(l));
  show(tabs(kind, "categories"), all.size ? h("div.cats", {}, [...all].sort((a, b) => a[0].localeCompare(b[0])).map(([n, l]) => {
    const f = best(l).find(t => !used.has(t.id)) || l[0], img = h("img", {src: `/api/art/${f.id}/wide`, alt: "", loading: "lazy"}); used.add(f.id); img.addEventListener("error", () => img.remove());
    return h("a.cat", {href: `#/${WORD[kind]}/categories/${enc(n)}`}, img, h("span", {}, h("b", {}, n), h("span.sub", {}, some(kind, l.length)))); })) : h("p.empty", {}, "No categories yet."));
}
const group = (kind, tab, name, l) => show(tabs(kind, tab), h("div.bar", {}, h("h2", {}, name + " ", h("span.mut", {}, l.length)), h("a.quietlink", {href: `#/${WORD[kind]}/${tab}`}, tab === "collections" ? "All collections" : "All categories")), h("div.grid", {}, poster(l)));
function section(kind, tab, name) {
  try { name = name && decodeURIComponent(name); } catch { name = ""; }
  if (tab === "library") browse(kind); else if (tab === "collections") collections(kind, name); else if (tab === "categories") categories(kind, name); else recommended(kind);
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
async function personPage(name) {
  try { name = decodeURIComponent(name); } catch { }
  const at = location.hash; let d;
  try { d = await api("person?name=" + enc(name)); } catch (e) { if (LIB) show(h("p.empty", {}, e.message)); return; }
  if (location.hash !== at) return;
  const by = new Map(LIB.titles.map(t => [t.id, t])), l = d.titles.filter(x => by.has(x.id));
  show(h("div.who", {}, face(d), h("div", {}, h("h1", {}, d.name), h("div.mut", {}, l.length === 1 ? "1 title in your library" : l.length + " titles in your library"))),
    h("div.grid", {}, l.map(x => { const e = tile(by.get(x.id)); if (x.role) e.append(h("div.sub", {}, "as " + x.role)); return e; })));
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
    return [it.pos ? h("button.main", {onclick: () => go(it.pos)}, "Resume " + clock(it.pos)) : h("button.main", {onclick: () => go(0)}, "Play"),
      it.pos && film ? h("button", {onclick: () => go(0)}, "Start again") : null, sel,
      h("button.watchbtn" + (it.done ? ".on" : ""), {type: "button", "aria-pressed": String(it.done), title: it.done ? "Watched. Press to mark it unwatched" : "Mark as watched",
        onclick: () => mark(it, !it.done)}, h("span.wtick", {"aria-hidden": "true"}, "✓"), it.done ? " Watched" : " Mark watched"),
      h("button.quiet.rbtn", {type: "button", "aria-label": `Something's wrong with ${film ? t.title : epName(it)}`, onclick: () => reportBox(f, film ? t.title : `${t.title} ${epName(it)}`, rl.reload)}, "Something's wrong")];
  };
  const body = [];
  const extra = x => { const f = {id: x.id}, it = {season: 0, ep: 0, files: [f]}; openPlayer({title: t.title, year: x.name, kind: "film", items: [it]}, it, f, 0); };
  const trailer = t.extras.find(x => x.name === "Trailer"), tb = trailer ? h("button", {onclick: () => extra(trailer)}, "Trailer") : null;
  const again = () => titlePage(id, season, ep);
  if (film) { const b = buttons(t.items[0]).filter(Boolean); b.splice(1, 0, tb, listButton(t.id), addToList(t.id)); b.push(...posterButtons(t, again)); body.push(h("div.acts", {}, b)); } else {
    const all = async done => { try { await api("watched/" + t.id, {done, whole: true}); await load(); titlePage(id, season, ep); toast(`The whole show is marked as ${done ? "watched" : "unwatched"}.`); } catch (e) { toast(e.message); } };
    body.push(h("div.acts", {}, tb, listButton(t.id), addToList(t.id), t.items.some(i => !i.done) ? h("button.quiet", {onclick: () => all(true)}, "Mark whole show watched") : null,
      t.items.some(i => i.done || i.pos) ? sure("Mark whole show unwatched", "Press again to mark it all unwatched", () => all(false)) : null, ...posterButtons(t, again))); }
  const by = new Map(LIB.titles.map(x => [x.id, x]));
  const more = [
    slider(film ? "Actors" : "Cast", t.cast.map(p => h("a.actor", {href: "#/person/" + enc(p.name)}, face(p), h("div.name", {}, p.name), h("div.sub", {}, p.role)))),
    ownReviews(t),
    slider("Latest reviews", t.latest.map(r => h("article.review", {}, h("div", {}, h("b", {}, r.by), h("div.sub", {}, [r.date ? new Date(r.date + "T12:00").toLocaleDateString("en-GB", {day: "numeric", month: "short", year: "numeric"}) : null, r.score ? `★ ${r.score}/10` : null].filter(Boolean).join("  ·  "))), h("p.clamp", {}, r.text),
      /^https:\/\//.test(r.link) ? h("a.quietlink", {href: r.link, target: "_blank", rel: "noopener noreferrer", "aria-label": `Read the full review by ${r.by}`}, "Full review on TMDB ↗") : null)), {cls: "reviews"}),
    slider("Critics' reviews", t.reviews.map(r => h("article.review", {}, h("div", {}, h("b", {}, r.by), h("div.sub", {}, r.source)), r.good == null ? null : h("div.verdict" + (r.good ? ".good" : ".bad"), {}, r.good ? "Positive" : "Negative"), h("p", {}, r.text),
      /^https?:\/\//.test(r.link) ? h("a.quietlink", {href: r.link, target: "_blank", rel: "noopener noreferrer", "aria-label": `Read the full review by ${r.by}`}, "Full review ↗") : null)), {cls: "reviews"}),
    slider("Extras", t.extras.map(x => wideCard(`Play ${x.name}: ${t.title}`, h("img", {src: `/api/art/${t.id}/wide`, alt: "", loading: "lazy"}), t.title, x.name, t.title, null, () => extra(x))), {wide: true}),
    slider(film ? "Similar films" : "Similar shows", poster(t.similar.map(i => by.get(i)).filter(Boolean)))];
  if (t.seasons && isMain()) more.push(seasonPick(t));
  const nx = t.next, nextLine = nx ? h("div.next", {}, (nx.ep === 1 ? (nx.season === 1 ? "New series " : `Season ${nx.season} starts `) : `Next episode, S${nx.season} E${nx.ep}, `) + niceWhen(nx.at)) : null;
  const sc = t.scores || {}, chip = (cls, name, val) => val ? h("span.score." + cls, {title: name}, h("b", {}, name), " " + val) : null;
  const scoreRow = Object.keys(sc).length ? h("div.scores", {}, chip("imdb", "IMDb", sc.imdb && sc.imdb.toFixed(1)), chip("rt", "Rotten Tomatoes", sc.rt && sc.rt + "%"),
    chip("mc", "Metacritic", sc.mc), chip("tmdb", "TMDB", sc.tmdb && sc.tmdb + "%")) : null;
  // a full-width backdrop, with the poster, the logo and everything else over it
  const back = h("img.back", {src: t.fanart, alt: ""}); back.addEventListener("error", () => back.remove()); back.addEventListener("load", () => back.classList.add("in"));
  const hero = h("section.tophero", {}, back, h("div.heroin", {}, picture(t), h("div.heroinfo", {}, titleMark(t), h("div.facts", {}, facts), scoreRow, nextLine, dlLine(t.id), rl,
    h("p.over", {}, t.overview || "No description yet."), t.directors.length ? h("p.mut", {}, "Directed by " + t.directors.join(", ")) : null, body)));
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
  return h("label", {}, h("span", {}, "Sleep"), s);
}
const STEPS = [["1080", 8000], ["720", 4000], ["480", 1500]], stepsBelow = size => STEPS.filter(([a]) => +a < size * .9);
function openPlayer(title, item, file, pos) {
  closePlayer();
  const v = h("video", {playsinline: true}), note = h("div.note", {role: "status"}, "Starting…");
  const seek = h("input", {type: "range", min: 0, max: 1, step: 1, value: 0, "aria-label": "Position"}), now = h("span", {}, "0:00"), total = h("span", {}, "");
  const playB = h("button", {onclick: () => toggle()}, "Pause"), subS = h("select", {"aria-label": "Subtitles"}), audS = h("select", {"aria-label": "Audio"});
  const qS = h("select", {"aria-label": "Quality"}, [["auto", "Automatic"], ["best", "Best picture"], ["1080", "1080p"], ["720", "720p"], ["480", "480p"]].filter(([a]) => !+a || !LIB.most || +a <= LIB.most).map(([a, b]) => h("option", {value: a}, b)));
  const vol = h("input.vol", {type: "range", min: 0, max: 1, step: .05, value: localStorage.vol || 1, "aria-label": "Volume"});
  const i = title.items.indexOf(item), nextItem = title.kind === "show" ? title.items.slice(i + 1).find(x => x.season >= item.season && item.season) : null;
  const goNext = () => openPlayer(title, nextItem, nextItem.files.find(f => f.uhd === file.uhd) || nextItem.files[0], 0);
  const info = h("span.sub"), soonB = h("button.main", {onclick: () => goNext()}), soon = h("div.nextup", {hidden: true}, h("div.sub", {}, "Next episode"), h("b", {}, nextItem ? epName(nextItem) + "  " + (nextItem.title || "") : ""),
    h("div.acts", {}, soonB, h("button", {onclick: () => { me.declined = true; soon.hidden = true; }}, "Cancel")));
  const castB = h("button.castbtn", {hidden: !CAST.devices(), onclick: () => castToggle()}, "Cast");
  let airB;
  // chapters: marks on the bar and a list to jump to
  const chapS = h("select", {"aria-label": "Chapters", onchange: () => { if (chapS.value !== "") go(+chapS.value); chapS.value = ""; }}), chapL = h("label", {hidden: true}, h("span", {}, "Chapters"), chapS), marks = h("div.chmarks", {"aria-hidden": "true"});
  const thumb = h("div.thumb", {hidden: true, "aria-hidden": "true"}, h("i"), h("span")), skipB = h("button.main.skipin", {hidden: true, onclick: () => { skipB.hidden = true; go(me.intro[1]); }}, "Skip Intro");
  // a film's credits: jump to the end, which counts it as watched
  const creditsB = h("button.main.skipin", {hidden: true, onclick: () => { creditsB.hidden = true; me.skippedCredits = true; go(Math.max(0, me.dur - 2)); }}, "Skip credits");
  // picture in picture: keep watching in a small window while using the rest of the page or other apps
  const pipOK = document.pictureInPictureEnabled || HTMLVideoElement.prototype.webkitSupportsPresentationMode;
  const pip = () => { try { if (document.pictureInPictureElement) document.exitPictureInPicture(); else if (v.requestPictureInPicture) v.requestPictureInPicture().catch(e => toast("Picture in picture isn't available here.")); else v.webkitSetPresentationMode?.(v.webkitPresentationMode === "picture-in-picture" ? "inline" : "picture-in-picture"); } catch { toast("Picture in picture isn't available here."); } };
  const ui = h("div.ui", {}, h("div.head", {}, h("button", {onclick: () => leave()}, "‹ Back"), h("div", {}, h("b", {}, title.title), h("div.sub", {}, title.kind === "show" ? epName(item) + "  " + (item.title || "") : title.year || ""))),
    h("div.foot", {}, h("div.seek", {}, now, h("div.track", {}, thumb, marks, seek), total), h("div.ctl", {}, playB, h("button", {onclick: () => jump(-10), "aria-label": "Back 10 seconds"}, "−10s"), h("button", {onclick: () => jump(30), "aria-label": "Forward 30 seconds"}, "+30s"), vol, info, h("span.gap"),
      nextItem ? h("button", {onclick: goNext}, "Next episode") : null, castB, airB = h("span.airslot"), h("label", {}, h("span", {}, "Subtitles"), subS), h("label", {}, h("span", {}, "Audio"), audS), chapL, h("label", {}, h("span", {}, "Quality"), qS), napPick(true),
      file.id > 0 && title.kind !== "trailer" ? h("button", {onclick: () => { if (!me.casting) v.pause(); reportBox(file, title.kind === "show" ? `${title.title} ${epName(item)}` : title.title); }}, "Something's wrong") : null,
      pipOK ? h("button", {onclick: pip, title: "Keep watching in a small window while you use other apps"}, "Picture in picture") : null, h("button", {onclick: full}, "Full screen"))));
  box.replaceChildren(v, ui, note, soon, skipB, creditsB); box.hidden = false; document.body.style.overflow = "hidden";
  const me = P = {v, sid: null, offset: 0, dur: 0, hls: null, gen: 0, dragging: false, beat: 0, hide: 0, retries: 0, sub: "", forceConvert: false, started: false, file, item, level: null, pace: new Pace(), declined: false,
    casting: CAST.connected(), castT: 0, castConvert: false, subList: []};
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
      hevc: CAPS.hevc && !me.forceConvert, hevc10: CAPS.hevc10 && !me.forceConvert, cast: casting, airplay: AIRPLAY && !casting, burn: me.burn ?? null}); }
    catch (e) { if (gen === me.gen && P === me) { if (timesUpErr(e)) return; say(e.message); wake(true); } return; }
    if (gen !== me.gen || P !== me || casting !== me.casting) { fetch("/api/stop/" + d.sid, {method: "POST"}); if (gen === me.gen && P === me) start(t); return; }
    Object.assign(me, {sid: d.sid, offset: d.offset, dur: d.duration, seekTo: casting ? t : null});
    seek.max = Math.floor(d.duration); total.textContent = clock(d.duration);
    info.textContent = me.level ? d.size + "p, slower connection" : d.mode !== "copy" ? d.size + "p converted" : d.size < d.best * .9 ? d.size + "p copy" : "Original picture";
    Object.assign(me, {size: d.size, best: d.best, need: d.need, sheets: d.previews, intro: d.intro, credits: d.credits}); me.pace.began();
    const ch = d.chapters || [], len = d.duration || 0;
    chapL.hidden = !ch.length;
    chapS.replaceChildren(h("option", {value: ""}, "Jump to…"), ...ch.map((c, n) => h("option", {value: c.t}, `${c.title || "Chapter " + (n + 1)}  ${clock(c.t)}`)));
    marks.replaceChildren(...(len ? ch.slice(1).map(c => { const i = h("i"); i.style.left = (c.t / len * 100).toFixed(2) + "%"; return i; }) : []));      // the page's rules block style="…"
    if (!me.started) {
      audS.replaceChildren(...d.audios.map(a => h("option", {value: a.index, selected: a.index === d.audio}, a.name)));
      subS.replaceChildren(h("option", {value: ""}, "Off"), ...d.subs.map(s => h("option", {value: s.id, selected: s.id === d.sub}, s.name))); me.sub = d.sub || "";
      audS.parentNode.hidden = d.audios.length < 2; subS.parentNode.hidden = !d.subs.length; me.started = true; me.subList = d.subs;
    }
    if (casting) return castLoad(d, gen);
    if (window.Hls && Hls.isSupported()) {
      const hl = me.hls = new Hls({startPosition: 0, maxBufferLength: 40, backBufferLength: 30, maxBufferSize: 120e6});
      hl.on(Hls.Events.ERROR, (_, e) => { if (e.fatal && me.hls === hl && !me.airplay) broken(e.type); });
      hl.on(Hls.Events.FRAG_BUFFERED, () => { me.retries = Math.max(0, me.retries - .1); });
      hl.loadSource(d.url); hl.attachMedia(v); airplayFor(v, me, d.airplay);
      if (me.airplay) hl.stopLoad();         // already on the TV: it takes the new address
    } else v.src = d.airplay || d.url;
    subtitles(gen);
    v.play().catch(() => { say(""); wake(true); playB.textContent = "Play"; });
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
      const r = await fetch(`/api/subs/${file.id}/${sub.id}?offset=${d.offset}`).catch(() => null);
      if (r?.status === 200) {
        const tr = new m.Track(1, m.TrackType.TEXT);
        Object.assign(tr, {trackContentId: `${d.cast.subs}${sub.id}.vtt?offset=${d.offset}`, trackContentType: "text/vtt", subtype: m.TextTrackType.SUBTITLES, name: sub.name, language: sub.lang || "en"});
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
    me.castT = 0; me.seekTo = null; playB.textContent = "Pause"; say(`Playing on ${CAST.name()}`); castB.textContent = "Stop casting";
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
    else if (field === "isPaused") { playB.textContent = value ? "Play" : "Pause"; if (value) save(); }
    else if (field === "volumeLevel" && typeof value === "number") vol.value = value;
    else if (field === "playerState" && value === "IDLE" && me.seekTo == null && me.sid) {
      const why = CAST.ctx.getCurrentSession()?.getMediaSession()?.idleReason;
      if (why === "FINISHED" || at() > me.dur - 15) ended();
      else if (why === "ERROR") say(`${CAST.name()} stopped playing. Press Play to try again.`);
    }
  }
  me.castHook = castHook; CAST.hooks.add(castHook);
  function broken(type) {
    if (++me.retries > 3) { say("Playback stopped. Go back and try again, or pick a lower quality."); wake(true); return; }
    if (type === "mediaError") me.forceConvert = true;      // this browser said it could show the original, but can't
    start(at());
  }
  v.addEventListener("error", () => { if (!me.hls && me.sid && P === me && !me.airplay) broken("mediaError"); });
  async function subtitles(gen) {
    [...v.querySelectorAll("track")].forEach(t => t.remove());
    const id = me.sub; if (!id) return;
    for (let n = 0; n < 200 && P === me && gen === me.gen && id === me.sub; n++) {
      const r = await fetch(`/api/subs/${file.id}/${id}?offset=${me.offset}`).catch(() => null);
      if (r && r.status === 200) {
        if (P !== me || gen !== me.gen || id !== me.sub) return;
        const tr = h("track", {kind: "subtitles", src: `/api/subs/${file.id}/${id}?offset=${me.offset}`, default: true, label: "Subtitles"});
        v.append(tr); tr.track.mode = "showing"; return;
      }
      if (!r || (r.status !== 202 && r.status !== 503)) return toast("Those subtitles couldn't be loaded.");
      if (n === 1) toast("Reading subtitles from the video. The first time can take a minute or two.");
      await new Promise(x => setTimeout(x, 3000));
    }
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
  function wake(stay) { stay = stay || me.casting; ui.classList.remove("off"); clearTimeout(me.hide); if (!stay) me.hide = setTimeout(() => { if (!v.paused && !me.dragging && !ui.contains(document.activeElement?.closest("select"))) ui.classList.add("off"); }, 3500); }
  function save() { if (me.dur && me.started && me.seekTo == null) return api("progress/" + file.id, {pos: at(), dur: me.dur, sid: me.sid}).catch(() => {}); }
  async function leave() { const s = save(); closePlayer(); await s; try { await load(); } catch { return; } if (!P) route(); }
  Object.assign(me, {save, leave, toggle, jump, full});
  subS.onchange = () => {            // a picture subtitle is drawn into the video, so the video starts again with it (or without it)
    const burn = subS.value.startsWith("p") ? +subS.value.slice(1) : null;
    if (burn !== (me.burn ?? null)) { me.burn = burn; me.sub = burn === null ? subS.value : ""; if (burn !== null) toast("Putting the subtitles into the picture. It takes a few seconds."); return start(at()); }
    me.sub = subS.value; subtitles(me.gen); };
  audS.onchange = () => start(at()); qS.onchange = () => { me.level = null; me.pace = new Pace(); start(at()); };
  function quality() {                  // Automatic: is this the right size for the connection?
    if (me.casting || me.airplay || qS.value !== "auto" || !me.sid || me.seekTo != null || v.paused || document.hidden) return;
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
    creditsB.hidden = !(title.kind === "film" && me.credits && me.sid && !me.skippedCredits && t >= me.credits[0] && t < me.dur - 15);
    if (me.dragging || target != null || me.seekTo != null) return; now.textContent = clock(at()); seek.value = at(); };
  v.onplaying = () => { if (me.casting) return v.pause(); say(""); playB.textContent = "Pause"; wake(); };
  v.onwaiting = () => { if (me.sid && !me.casting) say("Loading…"); };
  v.onpause = () => { if (me.casting) return; playB.textContent = "Play"; wake(true); if (me.sid) save(); };
  const ended = v.onended = async () => { if (me.sid && at() > me.dur - 15) { await api("progress/" + file.id, {pos: me.dur, dur: me.dur, sid: me.sid}).catch(() => {}); if (P !== me) return; const stop = nap.end; if (stop) nap.off(); nextItem && !me.declined && !stop ? goNext() : leave(); } };
  v.onclick = () => { if (ui.classList.contains("off")) wake(); else toggle(); };
  box.onmousemove = () => wake();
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
  if (!P || P.mini || /SELECT/.test(e.target.tagName)) return;
  const k = {" ": P.toggle, k: P.toggle, ArrowLeft: () => P.jump(-10), ArrowRight: () => P.jump(30), ArrowUp: P.zap && (() => P.zap(1)), ArrowDown: P.zap && (() => P.zap(-1)), f: P.full, Escape: () => { if (!document.fullscreenElement) P.leave(); }}[e.key];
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
async function liveLoad() { const d = await api("live"); live.list = d.channels; live.error = d.error; }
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
  const playB = h("button", {onclick: () => toggle()}, "Pause"), liveB = h("button", {onclick: () => edge()}, "Go to live"); let airB;
  const recB = h("button", {onclick: async () => { recB.disabled = true; try { const r = await api("recordings", {channel: ch.id, start: ch.now.start}); ch.now.rec = true; bookedToast(r, `Recording ${ch.now.title} until ${hm(ch.now.stop)}.`); } catch (e) { toast(e.message); } title(); }}, "Record");
  const qS = h("select", {"aria-label": "Quality"}, [["auto", "Automatic"], ["1080", "1080p"], ["720", "720p"], ["480", "480p"]].filter(([a]) => a === "auto" || !LIB.most || +a <= LIB.most).map(([a, b]) => h("option", {value: a, selected: a === keep.quality}, b)));
  const audS = h("select", {"aria-label": "Sound"}), audL = h("label", {hidden: true}, h("span", {}, "Sound"), audS);
  const vol = h("input.vol", {type: "range", min: 0, max: 1, step: .05, value: localStorage.vol || 1, "aria-label": "Volume"});
  const ui = h("div.ui", {}, h("div.head", {}, h("button", {onclick: () => leave()}, "‹ Back"), h("div", {}, name, on)),
    h("div.foot", {}, h("div.ctl", {}, playB, recB, h("button", {onclick: () => zap(-1)}, "Channel −"), h("button", {onclick: () => zap(1)}, "Channel +"), liveB, vol, info, h("span.gap"),
      airB = h("span.airslot"), audL, h("label", {}, h("span", {}, "Quality"), qS), napPick(false), h("button", {onclick: () => full()}, "Full screen"))));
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
    v.play().catch(() => { say(""); wake(true); playB.textContent = "Play"; });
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
    const up = me.level ? ups[i - 1] || [null, 8000] : null, speed = (me.hls?.bandwidthEstimate || 0) / 1000;
    const c = me.pace.tick(performance.now() / 1000, v.readyState < 3, speed, up && up[1]);
    if (c === "up") me.level = up[0]; else if (c === "down" && stepsBelow(size).length && speed < 1.5 * (STEPS.find(([a]) => +a <= size)?.[1] || 0)) me.level = stepsBelow(size)[0][0]; else return;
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
  function wake(stay) { ui.classList.remove("off"); clearTimeout(me.hide); if (!stay) me.hide = setTimeout(() => { if (!v.paused) ui.classList.add("off"); }, 3500); }
  function leave() {                    // back to the guide, still playing in the corner
    if (!onLive() || !me.sid) { closePlayer(); if (onLive()) gridPage(); return; }
    clearTimeout(zapT); to = null; title(); setMini(true); if (v.paused) v.play().catch(() => {}); gridPage();
  }
  Object.assign(me, {leave, wake, toggle, full, zap, jump: () => {}});
  qS.onchange = () => { me.quality = qS.value; me.level = null; me.pace = new Pace(); start(); }; audS.onchange = () => { me.audio = +audS.value; start(); };
  vol.oninput = () => { v.volume = +vol.value; localStorage.vol = vol.value; };
  let pausedT;
  v.onplaying = () => { clearTimeout(pausedT); say(""); playB.textContent = "Pause"; describe(); wake(); };
  v.onwaiting = () => { if (me.sid) say("Loading…"); };
  v.onpause = () => { playB.textContent = "Play"; wake(true); clearTimeout(pausedT);       // only about 5 minutes are kept: then give the stream back
    pausedT = setTimeout(() => { if (P !== me || !me.sid) return; fetch("/api/stop/" + me.sid, {method: "POST"}); me.sid = null; me.gen++; if (me.hls) { me.hls.destroy(); me.hls = null; } say("Paused for 4 minutes, so the stream was released. Press Play to return to live."); }, 240000); };
  v.onended = () => { if (!me.airplay) again(); };
  v.addEventListener("error", () => { if (!me.hls && me.sid && !me.airplay) again(); });
  v.onclick = () => { if (ui.classList.contains("off")) wake(); else toggle(); };
  box.onmousemove = () => wake();
  if (mini) gridPage(true);
  me.watch = setInterval(() => { if (nap.due()) { nap.off(); closePlayer(); location.hash = "#/"; toast("Sleep timer: stopped."); return; } quality(); }, 500);
  me.beat = setInterval(async () => {
    if (me.sid) api("beat/" + me.sid, {}).catch(() => {});
    if (ch.now && Date.now() / 1000 > ch.now.stop) { try { await liveLoad(); } catch { return; } ch = me.ch = live.list.find(c => c.id === ch.id) || ch; if (to == null) title(); }
  }, 10000);
  wake(); start(keep.sid);
}

// ---------- TV guide: the same grid as Tunerkit ----------
const sportOnly = () => localStorage.liveSport === "1" && live.list.some(c => c.sport);        // 0.61: Live TV without everything that isn't sport
const tvg = {start: 0, run: 0, all: false, d: null, timer: 0, scroll: 0};
async function gridPage(quiet) {
  clearInterval(tvg.timer); const run = ++tvg.run;
  const here = () => onLive() && (!P || P.mini) && LIB && run === tvg.run;
  try { const [, d] = await Promise.all([liveLoad(), api("live/guide?start=" + tvg.start)]); tvg.d = d; } catch (e) { if (here() && !quiet) return show(h("p.empty", {}, e.message)); }
  if (!here() || !tvg.d) return;
  const d = tvg.d, now = Date.now() / 1000, span = d.stop - d.start, pc = t => 100 * (t - d.start) / span, put = (e, left, width) => { e.style.left = left + "%"; if (width != null) e.style.width = width + "%"; return e; };
  const go = t => { tvg.start = t; gridPage(); }, at = (days, hour) => { const x = new Date(); x.setDate(x.getDate() + days); if (hour != null) x.setHours(hour, 0, 0, 0); return Math.floor(x / 1000); };
  const listed = c => c.now || c.next || d.rows[c.id], groups = [...new Set(live.list.map(c => c.group))];
  if (live.group && live.group !== "*" && !groups.includes(live.group)) live.group = "";
  const only = sportOnly(), inGroup = live.list.filter(c => !only || c.sport).filter(c => !live.group || (live.group === "*" ? c.fav : c.group === live.group)), normal = inGroup.filter(c => tvg.all || listed(c)), off = inGroup.filter(c => !listed(c)).length;
  const pick = (g, name) => h("button.pill", {"aria-pressed": String(live.group === g), onclick: () => { live.q = ""; live.group = localStorage.liveGroup = g; tvg.scroll = 0; gridPage(); }}, name);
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
      h("div.gridline", {}, now >= d.start && now < d.stop ? put(h("i.nowline"), pc(now)) : null, cells.length ? cells : h("button.none", {onclick: () => openLive(c)}, "No listings · watch")));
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
    playing, h("div.pills", {role: "group", "aria-label": "Channel group"}, pick("", "All channels"), live.list.some(c => c.sport) ? h("button.pill.sportonly", {"aria-pressed": String(only), onclick: () => { live.q = ""; localStorage.liveSport = only ? "" : "1"; if (!only) live.group = localStorage.liveGroup = ""; tvg.scroll = 0; gridPage(); }}, "Sports only") : null, groups.map(g => pick(g, g)), pick("*", "★ Favourites"), off ? h("button.pill", {onclick: () => { tvg.all = !tvg.all; gridPage(); }}, tvg.all ? "Hide channels without a guide" : `Show ${off} without a guide`) : null),
    h("div.when", {}, h("button", {disabled: d.start <= ago - 7200, onclick: () => go(d.start - 7200)}, "◀ Earlier"), h("button", {onclick: () => { tvg.scroll = 0; go(0); }}, "Now"), h("button", {onclick: () => go(Math.max(at(0, 19), Math.floor(now)))}, "Tonight"), h("button", {onclick: () => go(at(1))}, "Tomorrow"), h("button", {onclick: () => go(d.start + 7200)}, "Later ▶"), h("b", {}, `${day(d.start)} ${hm(d.start)}`))), corner),
    live.error ? h("p.mut", {}, live.error) : null,
    grid, none,
    h("p.sub", {}, "Press a programme that's on now to watch it, or a later one to see more and record it. Go back and your channel carries on in the corner."));
  fitGuide(); grid.scrollTop = tvg.scroll; placeMini();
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
  show(h("div.bar", {}, h("h1", {}, `${d.channel.num}  ${d.channel.name}`), h("button.main", {onclick: async () => { await liveLoad().catch(() => {}); const c = live.list.find(x => x.id === +id); if (c) openLive(c); }}, "Watch live")), out.length ? out : h("p.empty", {}, "There's no guide for this channel."));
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
  show(h("div.bar", {}, h("h1", {}, "Recordings"), LIB.record ? h("span.mut", {}, gb(d.free) + " free") : null), secs.length ? secs : h("p.empty", {}, "Nothing recorded yet. Press Record while watching a channel, or pick a later programme in Live TV."));
  recTimer = setTimeout(() => { if (location.hash === "#/recordings" && !P && LIB && !document.hidden && !document.querySelector("[data-sure]")) recordingsPage(); }, by("recording").length ? 10000 : 60000);
}

// ---------- accounts ----------
// two presses to do something that can't be undone
const sure = (label, again, go) => { const b = h("button.quiet", {type: "button", onclick: () => { if (b.dataset.sure) return go(); b.dataset.sure = 1; b.textContent = again; b.classList.add("warn"); setTimeout(() => { delete b.dataset.sure; b.textContent = label; b.classList.remove("warn"); }, 4000); }}, label); return b; };
let installer = null;
addEventListener("beforeinstallprompt", e => { e.preventDefault(); installer = e; });
if (isSecureContext && navigator.serviceWorker) navigator.serviceWorker.register("/sw.js").catch(() => {});
function phoneHelp() {
  if (matchMedia("(display-mode: standalone)").matches || navigator.standalone) return null;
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
const steps = n => h("ol.steps", {"aria-label": "Setup steps"}, ["Your account", "Media folders", "Your apps", "Done"].map((t, i) => h("li", {class: i === n ? "on" : i < n ? "done" : "", "aria-current": i === n ? "step" : null}, t)));
function setupPage() {
  closePlayer(); $("#top").hidden = true;
  const code = h("input", {autocomplete: "off", autocapitalize: "characters", spellcheck: "false", maxlength: 12, placeholder: "ABCD-EFGH", required: true});
  const u = h("input", {autocomplete: "username", autocapitalize: "none", required: true}), p = secret("new-password"), p2 = secret("new-password");
  const f = form([h("img", {src: "/static/icon.svg", width: 56, height: 56, alt: ""}), h("h1", {}, "Welcome to Tellynest"), steps(0),
    h("p.mut", {}, "First, your own account. You'll be the admin."),
    field("Setup code", code), h("p.sub", {}, "It's in the server's log, on the line that says \"setup code\". With Docker: docker logs tellynest"),
    field("Username", u), field("Password (10 or more characters)", p), field("Password again", p2)], "Next", async () => {
    if (p.value !== p2.value) throw new Error("The two passwords don't match.");
    await api("setup/admin", {code: code.value.trim(), username: u.value.trim(), password: p.value}); await load(); $("#top").hidden = true; setupFolders();
  });
  f.className = "login setup"; show(f); code.focus();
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
  const f = form(kids, "Next", async () => { await api("setup/folders", {pick: Object.fromEntries(sel.map(([k, s]) => [k, s.value]))}); setupArrs(); });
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
    form([field("Key", key), h("label.tick", {}, photos, "Show its photos on the Sports page"), h("p.sub", {}, "TheSportsDB doesn't say what licence its league and event photos have. Leave this off if anyone outside your home can see your server.")], "Save",
      async () => { await api("settings/sportsdb", {key: key.value.trim(), photos: photos.checked}); toast("Saved."); after(); }),
    d.key ? sure("Forget the key", "Press again to forget it", async () => { try { await api("settings/sportsdb", {forget: true}); toast("Forgotten."); } catch (e) { toast(e.message); } after(); }) : null].filter(Boolean);
}
async function setupSportarr() {
  show(h("div.login.setup", {}, h("h1", {}, "Sportarr"), steps(2), await sportarrPart(setupSportarr, true), h("button", {onclick: setupDone}, "Skip this")));
}
async function setupArrs() {
  const done = () => setupSportarr();
  const part = await arrsPart(done, true);
  show(h("div.login.setup", {}, h("h1", {}, "Radarr and Sonarr"), steps(2), part, h("button", {onclick: done}, "Skip this")));
}
function setupDone() {
  show(h("div.login.setup", {}, h("h1", {}, "All set"), steps(3), h("p", {}, "Tellynest is looking through your folders now. Films and shows appear as it finds them."),
    h("ul.lines", {}, h("li", {}, "Invite the family: Settings > Users & sharing"), h("li", {}, "Live TV: Settings > Live TV & DVR"), h("li", {}, "Watching away from home: see the README")),
    h("button.main", {onclick: async () => { history.replaceState(null, "", "#/"); await load(); route(); }}, "Start watching")));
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
  return [h("h2", {}, "Radarr & Sonarr"), h("p.mut", {}, "Optional. With these, posters show what's downloading, \"Something's wrong\" can fetch a new copy, and films and shows get their descriptions and posters. The API key is in each one under Settings > General. Leave the 4K ones empty if you don't have them."), f];
}
// sign a TV in with the code it shows
function tvPart(code) {
  const list = h("div"), ask = h("div", {"aria-live": "polite"}), i = h("input", {value: code || "", autocomplete: "off", autocapitalize: "characters", spellcheck: "false", maxlength: 12, placeholder: "ABC-DEF", required: true});
  const day = t => new Date(t * 1000).toLocaleDateString([], {day: "numeric", month: "long"});
  const fill = async () => { const l = await api("tvs").catch(() => []); list.replaceChildren(...(l.length ? [h("ul.lines", {}, l.map(t => h("li", {}, h("div", {}, h("b", {}, t.name), h("div.sub", {}, `Added ${day(t.created)}, last used ${day(t.used)}`)),
    sure("Remove", "Press again to sign it out", async () => { try { await api(`tvs/${t.id}/remove`, {}); toast(t.name + " was signed out."); } catch (e) { toast(e.message); } fill(); }))))] : [])); };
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
  const l = LIB.languages, pick = (list, v) => h("select", {}, list.map(([k, n]) => h("option", {value: k, selected: k === v}, n)));
  const audio = pick([...LIB.language_choices, ["file", "Whatever the film starts with"]], l.audio), subs = pick([["off", "Off"], ["foreign", "Only when it's in another language"], ["always", "Always on"]], l.subs), lang = pick(LIB.language_choices, l.sublang), langF = field("Subtitle language", lang);
  const sync = () => langF.hidden = subs.value === "off"; subs.onchange = sync; sync();
  return [h("h2", {}, "Languages"), h("p.mut", {}, "What films and shows start with, for you, on all your devices. You can still change it while you watch."),
    form([field("Sound", audio), field("Subtitles", subs), langF], "Save", async () => { await api("languages", {audio: audio.value, subs: subs.value, sublang: lang.value}); LIB.languages = {audio: audio.value, subs: subs.value, sublang: lang.value}; toast("Saved."); }),
    h("p.sub", {}, "If a film doesn't have your language, it plays with the sound it comes with. Subtitles that are pictures, as on some discs, can't be shown.")];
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
  const box = h("div.profiles");
  const ageSel = v => h("select", {"aria-label": "Age limit"}, [["", "No limit"], ["0", "U"], ["8", "PG"], ["12", "12"], ["15", "15"], ["18", "18"]].map(([a, b]) => h("option", {value: a, selected: String(v ?? "") === a}, b)));
  const pinIn = label => h("input", {type: "password", inputmode: "numeric", pattern: "[0-9]*", maxlength: 4, autocomplete: "new-password", placeholder: "4 numbers", "aria-label": label});
  async function draw() {
    let d; try { d = await api("profiles"); } catch (e) { return box.replaceChildren(h("p.err", {}, e.message)); }
    const act = async (p, body, said) => { try { await api(`profiles/${encodeURIComponent(p.name)}`, body); toast(said); draw(); } catch (e) { toast(e.message); } };
    const pinCtl = p => { const i = pinIn(`New PIN for ${p.display}`);
      return h("div.pinctl", {}, i, h("button", {type: "button", onclick: () => act(p, {pin: i.value}, p.pin ? "PIN changed." : "PIN set.")}, p.pin ? "Change PIN" : "Set PIN"),
        p.pin ? sure("Remove PIN", "Press again to remove it", () => act(p, {pin: ""}, "PIN removed.")) : null); };
    const [me, ...rest] = d.profiles;
    const n = h("input", {maxlength: 24, required: true}), a = ageSel(8), pin = pinIn("PIN, if you want one"), lv = h("input", {type: "checkbox"});
    box.replaceChildren(
      h("div.prow", {}, h("b", {}, me.display + " (the account)"), h("p.sub", {}, me.pin ? "Has a PIN, so nobody on another profile can switch to it without it." : rest.length ? "No PIN yet: anyone on another profile can switch to this one. Set a PIN to stop that." : "A PIN stops other profiles switching to this one."), pinCtl(me)),
      ...rest.map(p => {
        const age = ageSel(p.maxage), un = h("input", {type: "checkbox"}), live = h("input", {type: "checkbox"}); un.checked = p.unrated; live.checked = p.live;
        age.onchange = () => act(p, age.value === "" ? {nolimit: true} : {maxage: +age.value}, "Saved.");
        un.onchange = () => act(p, {unrated: un.checked}, "Saved."); live.onchange = () => act(p, {live: live.checked}, "Saved.");
        return h("div.prow", {}, h("b", {}, p.display), h("label.inline", {}, "Age limit ", age), h("label.inline", {}, un, " Also films and shows with no age rating"),
          h("label.inline", {}, live, " Live TV (channels have no age ratings)"), pinCtl(p), screenCtl(p, me, draw),
          sure("Remove profile", `Press again to remove ${p.display} and its history`, async () => { try { await api(`profiles/${encodeURIComponent(p.name)}/delete`, {}); toast(p.display + " removed."); await load(); draw(); } catch (e) { toast(e.message); } }));
      }),
      h("h3", {}, "Add a profile"),
      form([field("Name", n), field("Age limit", a), field("PIN (optional)", pin), h("label.inline", {}, lv, " Live TV")], "Add profile", async () => {
        await api("profiles", {display: n.value, maxage: a.value === "" ? null : +a.value, pin: pin.value, live: lv.checked}); toast(n.value + " added."); await load(); draw();
      }));
  }
  draw();
  return [h("h2", {}, "Profiles"), h("p.mut", {}, "Each profile has its own Continue watching, watchlist and languages. One with an age limit only sees films and shows rated up to that age, and has no Discover, Calendar or recording."), box];
}
// the side menu in this person's own order, without what they've hidden
const MENUNAMES = {night: "Movie night", home: "Home", discover: "Discover", calendar: "Calendar", watchlist: "Watchlist", films: "Films", shows: "TV Shows", sports: "Sports", live: "Live TV", recordings: "Recordings"};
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
    return slider("Your sports", l.map(e => { const o = on(e), ch = e.channels.length ? evCh(e) : null, when = !e.start ? "Nothing in the TV guide yet" : o ? (e.live ? "Live now" : "On now") + ", until " + hm(e.stop) : day(e.start) + (e.timed ? ", " + hm(e.start) : "");
      return wideCard(`${e.title}, ${when}${ch ? " on " + ch.name : ""}`, e.pic ? h("img", {src: e.pic, alt: "", loading: "lazy"}) : e.badge ? h("img.logo", {src: e.badge, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}) : null, e.pic || e.badge ? "" : e.league,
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
  const box = h("section.feat.sfeat", {"aria-label": "Your sports"}), dots = h("div.dots");
  const open = n => {
    const e = l[sportAt = n], t = Date.now() / 1000, on = e.stop > t && e.start <= t, ch = e.channels.length ? evCh(e) : null;
    const blank = () => h("div.back.plain", {"aria-hidden": "true"}, badge({name: e.league, badge: e.badge})); let img = blank();
    if (e.pic) { img = h("img.back" + (e.poster ? ".poster" : ""), {src: e.pic, alt: ""}); img.addEventListener("error", () => img.replaceWith(blank())); }
    const when = !e.start ? "Nothing in the TV guide yet" : on ? "On now, until " + hm(e.stop) : e.timed ? `${day(e.start)}, ${hm(e.start)}` : day(e.start);
    dots.replaceChildren(...l.map((x, i) => h("button", {"aria-label": x.title, "aria-current": i === n ? "true" : null, onclick: () => { open(i); dots.children[i]?.focus(); }})));
    box.replaceChildren(img, h("div.feattext", {}, h("div.kick", {}, [on ? e.live ? "Live now" : "On now" : e.start ? "Coming up" : "Following", e.league === e.title ? null : e.league].filter(Boolean).join("  ·  ")), h("h1", {}, e.title),
      h("div.facts", {}, [when, ch ? e.channels.slice(0, 3).map(c => c.name).join(", ") : e.start ? "Not in the TV guide yet" : null].filter(Boolean).join("  ·  ")), e.sub ? h("p", {}, e.sub) : null,
      ch ? h("div.acts", {}, on ? h("button.main", {onclick: () => watchEv(e, ch)}, e.live ? "Watch live" : "Watch") : null, LIB.record ? e.channels.some(c => c.rec) ? h("span.rec", {}, "● Booked") : h("button", {onclick: () => book({...e, name: e.title})}, "Record") : null) : null), ...(l.length > 1 ? [dots] : []));
  };
  open(sportAt % l.length);
  turns(box, l.length, () => open((sportAt + 1) % l.length));
  return box;
}
function sportFolder(f, play, after) {
  const act = async (id, msg) => { try { goneToast(await api(`recordings/${id}/remove`, {}), msg); setTimeout(after, 400); } catch (e) { toast(e.message); } };
  const room = !f.limit ? "" : f.hours >= 1 ? `Room for about ${plural(Math.floor(f.hours), "hour")} more` : "Full. Delete something to record more";
  const list = h("details.flist", {open: folderOpen}, h("summary", {}, f.items.length ? `Show what's in it (${f.items.length})` : "Nothing in it yet"), f.items.length ? h("ul.lines", {}, f.items.map(r => h("li", {}, h("div", {}, h("b", {}, r.title), goesTag(r), r.sub ? h("span.sub", {}, "  " + r.sub) : null,
      h("div.sub", {}, [day(r.start), r.chname, r.status === "done" ? gb(r.size) : r.status === "recording" ? "recording now" : `booked, about ${gb(r.size)}`, sharedWith(r)].filter(Boolean).join("  ·  "))),
    h("div.acts", {}, [r.status === "done" ? [h("button.main", {onclick: () => play({...r, name: r.title})}, "Play")] : null, keepBtn(r, after),
      r.status === "scheduled" ? h("button.quiet", {onclick: () => act(r.id, "Cancelled.")}, "Cancel") : r.status === "recording" ? sure(sharedWith(r) ? "Leave" : "Stop", sharedWith(r) ? "Press again to leave it" : "Press again to stop", () => act(r.id, "Stopped. What was recorded is being saved.")) : sure("Delete", "Press again to delete", () => act(r.id, "Deleted."))].flat())))) : h("p.mut", {}, "Press Record next to a game and it's saved here."));
  list.addEventListener("toggle", () => folderOpen = list.open);
  return h("section.sfolder", {"aria-label": "My sports folder"}, h("div.fhead", {}, h("span.fico", {"aria-hidden": "true"}, "📁"), h("div", {}, h("h2", {}, "My sports folder"), h("div.sub", {}, f.name)), h("b.fnum", {}, folderText(f))),
    folderBar(f), h("p.sub", {}, [room, f.booked ? `${gb(f.booked)} booked` : ""].filter(Boolean).join("  ·  ")), list);
}
// 0.57: My sports. Pick a league, then all of it or only some teams; what's in the TV guide for them comes first
const initials = n => (w => (w.length > 1 ? w[0][0] + w[w.length - 1][0] : n.slice(0, 2)).toUpperCase())(n.split(/[^\p{L}\p{N}]+/u).filter(Boolean));
const badge = (x, cls = "") => { const el = h("span.lgbadge" + cls, {"aria-hidden": "true"});
  const plain = () => { el.style.background = `hsl(${[...x.name].reduce((a, c) => (a * 31 + c.codePointAt(0)) % 360, 7)} 45% 32%)`; el.style.color = "#fff"; el.replaceChildren(initials(x.name)); }; if (!x.badge) { plain(); return el; }
  const i = h("img", {src: x.badge, alt: "", loading: "lazy", referrerpolicy: "no-referrer"}); i.addEventListener("error", plain); el.append(i); return el; };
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
  const send = async (x, teams, remove) => { try { following = (await api("sports/mine", {id: x.id, teams, remove: !!remove})).following; changed = true;
    toast(remove ? `You've stopped following ${x.name}.` : teams.length ? `Following ${plural(teams.length, "team")} in ${x.name}.` : `Following ${x.name}.`); return true; } catch (e) { toast(e.message); return false; } };
  const one = async x => {            // a league: all of it, or some teams
    const had = following.find(f => f.id === x.id), picked = new Set(had?.teams || []), foot = h("div.acts.lgfoot"), list = h("div.lgteams"), find = h("input", {type: "search", placeholder: "Find a team", "aria-label": "Find a team", hidden: true});
    const drawFoot = () => foot.replaceChildren(...[h("button.main", {type: "button", onclick: async () => { if (await send(x, [...picked])) shut(); }}, picked.size ? `Follow ${plural(picked.size, "team")}` : "Follow the whole league"),
      had ? h("button.quiet", {type: "button", onclick: async () => { if (await send(x, [], true)) shut(); }}, "Stop following") : null].filter(Boolean));
    body.replaceChildren(head(x.name, start ? null : all), h("div.lgone", {}, badge(x, ".big"), h("p.mut", {}, x.teams === false ? "Its events show in My sports when they're in your TV guide." : "Follow all of it, or tick the teams you want. A team's games show in every competition it plays in.")), find, list, foot);
    drawFoot();
    if (x.teams === false) return;
    const tick = t => { const i = h("input", {type: "checkbox"}); i.checked = picked.has(t.name); i.onchange = () => { i.checked ? picked.add(t.name) : picked.delete(t.name); drawFoot(); }; return h("label.lgteam", {}, i, badge(t), h("span", {}, t.name)); };
    const load = async n => { if (gone || !list.isConnected) return; let d; try { d = await api(`sports/leagues/${x.id}/teams`); } catch (e) { return list.replaceChildren(h("p.mut", {}, e.message)); } if (gone || !list.isConnected) return;
      if (!d.ready) { list.replaceChildren(h("p.mut", {}, n > 24 ? "The teams didn't arrive. You can still follow the whole league, and pick teams another time." : "Getting the teams. This can take a minute…")); if (n <= 24) tm = setTimeout(() => load(n + 1), 5000); return; }
      for (const t of picked) if (!d.teams.some(k => k.name === t)) d.teams.unshift({name: t, badge: ""});
      if (!d.teams.length) return list.replaceChildren(h("p.mut", {}, "There's no list of teams for this one."));
      find.hidden = d.teams.length < 12;
      const draw = () => { const q = find.value.trim().toLowerCase(), l = d.teams.filter(t => t.name.toLowerCase().includes(q)); list.replaceChildren(...l.length ? l.map(tick) : [h("p.mut", {}, "No team with that name.")]); };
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
// ---------- 0.56: search every IPTV channel from the Sports page ----------
let sportFind = {q: "", d: null, busy: false};
function searchCh(e, c, rest) {
  // a channel from a search result, in the shape the live player uses; "Try another channel" opens the next one in the list
  const t = Date.now() / 1000, prog = c.guide && c.start ? {title: e.name, start: c.start, stop: c.stop, rec: c.rec} : null;
  const x = {id: c.id, num: "", name: c.name, logo: c.logo, now: prog && prog.start <= t ? prog : null, next: null};
  if (rest.length) x.alt = () => searchCh(e, rest[0], rest.slice(1));
  return x;
}
function sportSearch() {
  const box = h("input", {type: "search", placeholder: "Search every channel: a team, a fighter, a league…", value: sportFind.q, "aria-label": "Search every channel"});
  const out = h("div.findout", {"aria-live": "polite"});
  const draw = () => {
    const d = sportFind.d;
    if (sportFind.busy) return out.replaceChildren(h("p.mut", {}, "Searching…"));
    if (!d) return out.replaceChildren();
    if (d.error) return out.replaceChildren(h("p.warn", {}, d.error));
    if (!d.events.length) return out.replaceChildren(h("p.mut", {}, `Nothing found for “${sportFind.q}” in the guide or the channel names.`));
    const t = Date.now() / 1000;
    out.replaceChildren(h("p.mut", {}, `${plural(d.events.length, "result")}${d.more ? " (the first 100)" : ""}. ${d.all ? "Every channel, switched-off ones too." : "Channels in your list."} Channels in your list first, then UK ones, then the best picture.`),
      h("ul.lines.gap.finds", {}, d.events.map(e => {
        const on = e.start && e.start <= t;
        const open = h("details", {}, h("summary", {}, plural(e.channels.length, "channel")),
          h("ul.fchans", {}, e.channels.map((c, i) => h("li", {}, h("span.cn", {}, c.name),
            h("span.chips", {}, [c.country, c.quality, c.guide ? "" : "event channel", c.mine ? "" : "switched off"].filter(Boolean).map(x => h("span.tag", {}, x))),
            h("span.acts", {}, h("button" + (i ? "" : ".main"), {onclick: () => openLive(searchCh(e, c, e.channels.slice(i + 1).concat(e.channels.slice(0, i))))}, "Watch"),
              LIB.record && c.guide && c.stop > t ? c.rec ? h("span.rec", {}, "● Booked")
                : h("button", {onclick: async () => { try { const r = await api("recordings", {channel: c.id, start: c.start}); c.rec = true; bookedToast(r, `${e.name} will be recorded from ${c.name}.`); draw(); } catch (x) { toast(x.message); } }}, "Record") : null)))));
        if (e.channels.length <= 3) open.open = true;
        return h("li.find", {}, h("div", {}, h("b", {}, e.name), e.sub ? h("span.sub", {}, "  " + e.sub) : null,
          h("div.sub", {}, [e.start ? (on ? "on now" + (e.stop ? ", until " + hm(e.stop) : "") : `${day(e.start)} ${hm(e.start)}`) : "time not given", e.from === "channel" ? "from the channel name" : "from the TV guide"].join("  ·  ")), open));
      })));
  };
  let tm;
  const go = async () => {
    const q = box.value.trim();
    if (q.length < 3) { sportFind = {q, d: q ? {error: "Type 3 letters or more."} : null, busy: false}; draw(); return; }
    sportFind = {q, d: null, busy: true}; draw();
    try { const d = await api("live/search?q=" + encodeURIComponent(q)); if (sportFind.q === q) sportFind = {q, d, busy: false}; }
    catch (e) { if (sportFind.q === q) sportFind = {q, d: {error: e.message}, busy: false}; }
    if (sportFind.q === q) draw();
  };
  box.addEventListener("input", () => { clearTimeout(tm); tm = setTimeout(go, 1100); });
  box.addEventListener("keydown", e => { if (e.key === "Enter") { clearTimeout(tm); go(); } });
  draw();
  return h("div.sportfind", {}, h("form", {role: "search", onsubmit: e => e.preventDefault()}, box), out);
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
    return h("div.evpic", {"aria-hidden": "true"}, i || h("span", {}, (ch?.name || e.name).slice(0, 3))); };
  const line = (e, more) => { const on = e.start <= t;
    return h("li.evline", {}, evPic(e), h("div", {}, h("b", {}, e.name), e.fight ? h("span.tag" + (e.live ? ".acc" : ""), {}, e.live ? "Live" : "Replay") : null, e.sub ? h("span.sub", {}, "  " + e.sub) : null,
      h("div.sub", {}, [e.kind, on ? "on now, until " + hm(e.stop) : `${hm(e.start)}–${hm(e.stop)}`, e.channels.map(c => c.name).join(", "), more ? `${more} more showing${more > 1 ? "s" : ""} that day` : ""].filter(Boolean).join("  ·  "))),
      h("div.acts", {}, on ? h("button.main", {onclick: () => watchEv(e, evCh(e))}, e.live ? "Watch live" : "Watch") : null,
        LIB.record ? e.channels.some(c => c.rec) ? h("span.rec", {}, "● Booked") : h("button", {onclick: () => book(e)}, "Record") : null,
        h("button.quiet", {onclick: () => whereDlg({name: PAIRED.test(e.name) || !e.sub ? e.name : e.sub, start: e.start, stop: e.stop, timed: true, league: e.mine?.[0] || "", fight: e.fight, own: e.channels}, sportsPage)}, "Channels"))); };
  const add = () => leaguePicker(follows, null, sportsPage);
  const mineH = d?.leagues || follows.length ? [h("div.lgtitle", {}, h("h2", {}, "My sports"), h("div.acts", {}, d?.leagues || follows.length ? h("a.btn.calbtn", {href: "#/calendar", onclick: () => { CAL.want = "sport"; CAL.month = CAL.day = null; }}, "📅 Calendar") : null, d?.leagues ? h("button" + (follows.length ? ".quiet" : ".main"), {type: "button", onclick: add}, "+ Add league") : null)),
    follows.length ? h("div.lgmine", {}, follows.map(f => h("button.lgchip", {type: "button", "aria-label": `${f.name}: change or stop following`, onclick: () => leaguePicker(follows, {...f, teams: f.sides}, sportsPage)}, badge(f), h("span", {}, f.name, f.teams.length ? h("span.sub", {}, f.teams.length > 2 ? plural(f.teams.length, "team") : f.teams.join(", ")) : null))))
      : h("p.mut", {}, "Follow a league, or just your teams. Then only those show here, on now and coming up.")].flat(3) : null;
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
  show(top || h("div.bar", {}, h("h1", {}, "Sports")), h("div.sportpage", {}, mineH, d?.folder ? sportFolder(d.folder, play, sportsPage) : null, LIB.live ? sportSearch() : null, tv,
    all.length ? [LIB.live ? h("h2", {}, "Your sport library") : null, h("div.grid", {}, all.map(x => tile(x)))] : LIB.live ? null : h("p.empty", {}, "No sport here yet. Sportarr puts what it gets in the sports folder.")));
}
function sideMenu() {
  const nav = $("#top nav"), m = LIB.menu; if (!nav || !m) return;
  for (const k of m.order) { const a = nav.querySelector(`[data-m="${k}"]`); if (a) { nav.append(a); a.classList.toggle("off", m.hidden.includes(k)); } }
}
// the home page's rows, in this person's order, without the ones they've hidden
const ROWNAMES = {banner: "Big banner at the top", continue: "Continue watching", season: "Seasonal: Christmas, Halloween, Easter, summer", because: "Because you watched…", watchlist: "Watchlist", night: "Movie night button", onnow: "On now (Live TV)", sport: "Your sports", newfilms: "Newest films", newtv: "Newest TV", soon: "Coming soon", rated: "Highly rated films", genres: "A genre to try"};
const homeRowsOn = () => { const r = LIB.menu?.rows || {order: Object.keys(ROWNAMES), hidden: []}; return r.order.filter(k => !r.hidden.includes(k)); };
function homePart() {
  const list = h("ol.menuorder"), save = async (order, hidden) => { try { LIB.menu = await api("account/home", {order, hidden}); draw(); } catch (e) { toast(e.message); } };
  const draw = () => { const {order, hidden} = LIB.menu.rows;
    list.replaceChildren(...order.map((k, i) => { const box = h("input", {type: "checkbox", "aria-label": "Show " + ROWNAMES[k]}); box.checked = !hidden.includes(k);
      box.onchange = () => save(order, box.checked ? hidden.filter(x => x !== k) : [...hidden, k]);
      const move = d => { const o = [...order]; [o[i], o[i + d]] = [o[i + d], o[i]]; save(o, hidden); };
      return h("li", {}, h("label.tick", {}, box, ROWNAMES[k]), h("span.moves", {}, h("button.quiet", {type: "button", disabled: i === 0, "aria-label": "Move " + ROWNAMES[k] + " up", onclick: () => move(-1)}, "↑"),
        h("button.quiet", {type: "button", disabled: i === order.length - 1, "aria-label": "Move " + ROWNAMES[k] + " down", onclick: () => move(1)}, "↓"))); })); };
  draw();
  return [h("h2", {}, "Home page"), h("p.mut", {}, "Choose what's on your home page, and in what order. \"Because you watched…\" suggests things like what you finished last."), list,
    h("div.acts", {}, h("button.quiet", {type: "button", onclick: () => save([], [])}, "Back to the usual order"), h("a.quietlink", {href: "#/"}, "See your home page"))];
}
function menuPart() {
  const list = h("ol.menuorder"), save = async (order, hidden) => { try { LIB.menu = await api("account/menu", {order, hidden}); sideMenu(); draw(); } catch (e) { toast(e.message); } };
  const draw = () => { const {order, hidden} = LIB.menu;
    list.replaceChildren(...order.map((k, i) => { const box = h("input", {type: "checkbox", disabled: k === "home", "aria-label": "Show " + MENUNAMES[k]}); box.checked = !hidden.includes(k);
      box.onchange = () => save(order, box.checked ? hidden.filter(x => x !== k) : [...hidden, k]);
      const move = d => { const o = [...order]; [o[i], o[i + d]] = [o[i + d], o[i]]; save(o, hidden); };
      return h("li", {}, h("label.tick", {}, box, MENUNAMES[k]), h("span.moves", {}, h("button.quiet", {type: "button", disabled: i === 0, "aria-label": "Move " + MENUNAMES[k] + " up", onclick: () => move(-1)}, "↑"),
        h("button.quiet", {type: "button", disabled: i === order.length - 1, "aria-label": "Move " + MENUNAMES[k] + " down", onclick: () => move(1)}, "↓"))); })); };
  draw();
  return [h("h2", {}, "Side menu"), h("p.mut", {}, "Move things up or down, and untick what you don't use. Your Apple TV follows the same order."), list,
    h("button.quiet", {type: "button", onclick: () => save([], [])}, "Back to the usual order")];
}
function accessFields(x) {       // the choices shared by "invite" and "edit": returns [elements, read()]
  const tick = (label, on) => { const i = h("input", {type: "checkbox"}); i.checked = on; return [h("label.tick", {}, i, label), i]; };
  const libs = Object.entries(LIBNAMES).map(([k, n]) => [k, ...tick(n, x.libs.includes(k))]), [liveL, liveI] = tick("Live TV", x.live), [recL, recI] = tick("Record Live TV", x.record);
  const sync = () => { recI.disabled = !liveI.checked; if (!liveI.checked) recI.checked = false; }; liveI.addEventListener("change", sync); sync();
  const n = h("select", {}, [1, 2, 3, 4, 5, 6].map(i => h("option", {value: i, selected: i === x.streams}, i)));
  return [[h("fieldset", {}, h("legend", {}, "Can watch"), libs.map(l => l[1]), liveL, recL), field("Screens at the same time", n)],
    () => ({libs: libs.filter(l => l[2].checked).map(l => l[0]), live: liveI.checked, record: recI.checked, streams: +n.value})];
}
const access = x => [...(x.libs.length === 4 ? ["All films and TV"] : x.libs.map(l => LIBNAMES[l])), x.live ? "Live TV" : null, x.record ? "recording" : null].filter(Boolean).join(", ") || "Nothing yet";
// ---------- settings (admin) ----------
// ---------- Settings (admin: the server) and Account (you): a list of sections down the side, each made of cards ----------
const ICONS = {dash: '<rect x="3" y="3" width="8" height="8" rx="1.5"/><rect x="13" y="3" width="8" height="5" rx="1.5"/><rect x="13" y="10" width="8" height="11" rx="1.5"/><rect x="3" y="13" width="8" height="8" rx="1.5"/>',
  libs: '<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="m16 5 4 1-3.5 14-4-1z"/>', video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="m16 10 5-3v10l-5-3"/>',
  audio: '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>', conv: '<path d="M4 8h14l-3-3M20 16H6l3 3"/>',
  live: '<circle cx="12" cy="12" r="2"/><path d="M8 16a5.7 5.7 0 0 1 0-8M16 8a5.7 5.7 0 0 1 0 8M5 19a10 10 0 0 1 0-14M19 5a10 10 0 0 1 0 14"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14a5 5 0 0 1 5.5 5"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>', plex: '<path d="M7 4h4.5l6 8-6 8H7l6-8z"/>',
  backup: '<path d="M12 4v11M7 10l5 5 5-5"/><path d="M4 17v3h16v-3"/>', me: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  play: '<circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4z"/>', menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  devices: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>', lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  about: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>', link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>', health: '<path d="M3 12h4l2-5 4 10 2-5h6"/>', flag: '<path d="M5 21V4M5 4h12l-2.5 4.5L17 13H5"/>',
  paint: '<path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.5-.8 1.5-1.5 0-1.2-1-1.5-1-2.5s.8-1.5 1.8-1.5H17a4 4 0 0 0 4-4c0-4.7-4-8.5-9-8.5z"/><path d="M7.5 11.5h.01M10 7.5h.01M15 7.5h.01"/>'};
// each menu square's colour
const TINT = {profile: "#ff8a7a", profiles: "#a594ff", appearance: "#f0a63a", playback: "#3fd0b6", home: "#6cb4ff", menu: "#ff8fc8", devices: "#7bd88f", security: "#ffd27a", about: "#a3adbb",
  dashboard: "#6cb4ff", libraries: "#f0a63a", video: "#ff8fc8", audio: "#3fd0b6", transcoding: "#a594ff", live: "#ff8a7a", users: "#a594ff", remote: "#6cb4ff", plex: "#ffd27a",
  activity: "#3fd0b6", health: "#7bd88f", reports: "#ff8a7a", arrs: "#7bd88f", sportarr: "#f0a63a", backups: "#3fd0b6"};
const icon = name => { const e = document.createElementNS("http://www.w3.org/2000/svg", "svg"); e.setAttribute("viewBox", "0 0 24 24"); e.setAttribute("aria-hidden", "true"); e.innerHTML = ICONS[name] || ""; return e; };
const isMain = () => !LIB.profile || LIB.profile.main;
const SETTINGS = {dashboard: {name: "Dashboard", icon: "dash", make: setDashboard}, libraries: {name: "Libraries", icon: "libs", make: setLibraries},
  video: {name: "Video", icon: "video", make: setVideo}, audio: {name: "Audio", icon: "audio", make: setAudio}, transcoding: {name: "Transcoding", icon: "conv", make: setConvert},
  live: {name: "Live TV & DVR", icon: "live", make: setLive}, users: {name: "Users & sharing", icon: "users", make: setPeople}, remote: {name: "Remote access", icon: "globe", make: setNetwork},
  plex: {name: "Import from Plex", icon: "plex", make: setPlex}, activity: {name: "Activity", icon: "play", make: setActivity}, health: {name: "Library health", icon: "health", make: setHealth}, reports: {name: "Reports", icon: "flag", make: setReports},
  arrs: {name: "Radarr & Sonarr", icon: "link", make: ({again}) => arrsPart(again)}, sportarr: {name: "Sportarr", icon: "link", make: ({again}) => sportarrPart(again)}, sportsdb: {name: "Sports data", icon: "link", make: ({again}) => sportsdbPart(again)}, backups: {name: "Backups", icon: "backup", make: setBackups}};
const ACCOUNT = {profile: {name: "Profile", icon: "me", make: accProfile}, profiles: {name: "Who's watching", icon: "users", make: () => profilesPart(), when: isMain},
  appearance: {name: "Appearance", icon: "paint", make: accLook}, playback: {name: "Playback", icon: "play", make: accPlayback}, home: {name: "Home page", icon: "dash", make: () => homePart()}, menu: {name: "Side menu", icon: "menu", make: () => menuPart()},
  devices: {name: "Devices", icon: "devices", make: accDevices}, security: {name: "Password", icon: "lock", make: accPassword, when: isMain}, about: {name: "About", icon: "about", make: accAbout}};
const PAGES = {settings: ["Settings", SETTINGS], account: ["Account", ACCOUNT]};
let setTimer;
const settingsPage = (tab, quiet, opened) => sectionPage("settings", tab, quiet, opened);
const accountPage = (tab, code) => sectionPage("account", tab, false, null, code);
// each h2 starts a card, so every section is laid out the same way without each one doing it
function cards(kids) {
  const out = []; let cur = null;
  for (const k of kids) { if (k.classList?.contains("free")) { out.push(k); cur = null; continue; } if (k.tagName === "H2" || !cur) { cur = h("section.card"); out.push(cur); } cur.append(k); }
  return out;
}
async function sectionPage(kind, tab, quiet, opened, code) {
  clearTimeout(setTimer);
  const [title, map] = PAGES[kind], list = Object.entries(map).filter(([, x]) => !x.when || x.when());
  if (!list.some(([k]) => k === tab)) tab = list[0][0];
  const at = location.hash, here = () => location.hash === at && LIB && !P;
  const again = name => here() && sectionPage(kind, tab, true, name);
  const act = async (path, body, msg) => { try { await api(path, body); if (msg) toast(msg); } catch (e) { toast(e.message); } again(); };
  let body;
  try { body = await map[tab].make({act, again, opened, code}); } catch (e) { if (!here()) return; body = [h("p.empty", {}, e.message)]; }
  if (!here()) return;
  const old = $(".setbody"), kids = cards([body].flat(5).filter(Boolean));
  if (quiet && old) old.replaceChildren(...kids);
  else {
    const link = (kd, k, x) => { const t = h("span.tile", {}, icon(x.icon)); t.style.setProperty("--c", TINT[k] || "#a3adbb");
      return h("a", {href: `#/${kd}/${k}`, "aria-current": kd === kind && k === tab ? "page" : null}, t, h("span", {}, x.name)); };
    const groups = [["account", "You"], ...LIB.role === "admin" ? [["settings", "Server · admins only"]] : []].map(([kd, name]) =>
      [h("span.grp", {"aria-hidden": "true"}, name), Object.entries(PAGES[kd][1]).filter(([, x]) => !x.when || x.when()).map(([k, x]) => link(kd, k, x))]);
    show(h("div.settings", {}, h("div.setside", {}, h("h1", {}, "Settings"), h("nav.setnav", {"aria-label": "Settings"}, groups.flat(2))), h("div.setbody", {}, kids)));
  }
  if (!quiet) { const n = $(".setnav"), a = n.querySelector("[aria-current]"); if (a) n.scrollLeft = a.offsetLeft - n.offsetLeft - (n.clientWidth - a.offsetWidth) / 2; }
  if (kind === "settings" && tab === "dashboard") { const next = () => { if (!here()) return; if (document.hidden || document.querySelector(".setbody [data-sure]") || $(".setbody")?.contains(document.activeElement)) setTimer = setTimeout(next, 5000); else again(); }; setTimer = setTimeout(next, 5000); }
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
  const can = [...LIB.titles.some(t => t.kind === "film") ? ["Films"] : [], ...LIB.titles.some(t => t.kind === "show") ? ["TV shows"] : [], ...LIB.live ? ["Live TV"] : [], ...LIB.record ? ["recording"] : []];
  return [...picturePart(), h("div.acts", {}, LIB.profile?.others || !isMain() ? h("button", {onclick: () => whoPage()}, "Switch profile") : null, h("button", {onclick: signOut}, "Sign out")),
    h("h2", {}, "What you can watch"), h("p.mut", {}, can.join(", ") || "Nothing yet. Ask an admin."),
    kidsOnly() ? h("p.sub", {}, `This profile only shows films and shows rated up to ${AGE[LIB.profile.limit]}.`) : null];
}
async function accPlayback({again}) {
  const p = await api("account/plex").catch(() => ({linked: null}));
  const bring = p.linked ? h("button", {onclick: async () => { bring.disabled = true; bring.textContent = "Working…"; try { const r = await api("account/plex", {}); toast(r.added ? `${plural(r.added, "change")} brought over.` : "Already up to date."); await load(); } catch (e) { toast(e.message); } again(); }}, "Bring over now") : null;
  return [...languagesPart(), p.linked ? [h("h2", {}, "Watch history from Plex"), h("p.mut", {}, `Follows ${p.linked} in Plex: what you watch there is marked as watched here too, every night.` + (p.at ? ` Last caught up ${ago(p.at)}.` : "")), bring] : null];
}
async function accDevices({act, code}) {
  const mine = isMain() ? await api("account/devices").catch(() => []) : [];
  return [...tvPart(code), isMain() ? [h("h2", {}, "Phones and browsers"), h("p.mut", {}, "Signed in to your account, on any of your profiles. Sign out anything you don't recognise."),
    h("ul.lines", {}, mine.filter(x => !x.tv).map(x => h("li", {}, h("div", {}, h("b", {}, x.name), h("div.sub", {}, `${x.profile}, last used ${ago(x.used)}`)), x.this ? h("span.mut", {}, "This one") : sure("Sign out", "Press again to sign it out", () => act(`account/devices/${x.id}/remove`, {}, x.name + " was signed out.")))))] : null,
    ...phoneHelp()];
}
async function accPassword({again}) {
  const cur = secret("current-password"), p = secret("new-password"), p2 = secret("new-password");
  return [h("h2", {}, "Change password"), h("p.mut", {}, "Changing it signs out your other devices and TVs, on every profile."), form([h("input", {type: "text", autocomplete: "username", value: LIB.user, hidden: true}), field("Current password", cur), field("New password (10 or more characters)", p), field("New password again", p2)], "Change password", async () => {
    if (p.value !== p2.value) throw new Error("The two new passwords don't match.");
    await api("account/password", {current: cur.value, new: p.value}); cur.value = p.value = p2.value = ""; toast("Password changed. Your other devices and TVs have been signed out."); again();
  }), await twoStepPart(again)];
}
// two-step sign-in: a code from an authenticator app as well as the password, only when signing in away from home
async function twoStepPart(again) {
  const d = await api("account/twostep"), cur = secret("current-password"), hideUser = h("input", {type: "text", autocomplete: "username", value: LIB.user, hidden: true});
  const head = [h("h2", {}, "Two-step sign-in"), h("p.mut", {}, `When you sign in away from home${d.away ? " (" + d.away.replace(/^https?:\/\//, "") + ")" : ""}, Tellynest also asks for a code from an authenticator app on your phone, like Google Authenticator, Microsoft Authenticator or the iPhone's Passwords app. It's never asked for at home, and devices already signed in stay signed in.`)];
  if (d.on) return [...head, h("p", {}, h("b", {}, "On. "), `${d.codes_left} backup ${d.codes_left === 1 ? "code" : "codes"} left.`),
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
function accAbout() {
  return [h("h2", {}, "Tellynest"), h("p.mut", {}, `Version ${LIB.version}`),
    h("h2", {}, "Film and TV information"), h("a.credit", {href: "https://www.themoviedb.org/", target: "_blank", rel: "noopener noreferrer"}, h("img", {src: "/static/tmdb.svg", alt: "TMDB", height: 20})), h("p.mut", {}, "This product uses the TMDB API but is not endorsed or certified by TMDB.")];
}
const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${day(t)} ${hm(t)}`; };
const stat = (name, big, sub, part) => h("div.stat", {}, h("div.sub", {}, name), h("b", {}, big), part == null ? null : h("div.meter", {}, h("i", {"width%": Math.max(0, Math.min(100, part))})), sub ? h("div.sub", {}, sub) : null);
const plural = (n, w) => `${n.toLocaleString()} ${w}${n === 1 ? "" : "s"}`;
const small = n => n < 1e6 ? Math.max(1, Math.round(n / 1000)) + " KB" : gb(n);
const HOW = {gpu: "by the graphics card", nvenc: "partly by the graphics card", cpu: "by the processor"};

async function setDashboard({act}) {
  const d = await api("dashboard"), g = d.gpu, on = d.libs.filter(l => l.on), sum = (k, f) => on.filter(l => l.kind === k).reduce((n, l) => n + l[f], 0);
  return [h("h2", {}, "Watching now"), d.watching.length ? h("ul.lines", {}, d.watching.map(w => h("li", {}, h("div", {}, h("b", {}, w.what || "Starting…"),
      h("div.sub", {}, [w.user, "since " + hm(w.began), w.mode === "copy" ? "original picture" : `${w.height}p, converted ${HOW[w.engine] || ""}`].join(", "))), sure("Stop", "Press again to stop it", () => act(`watching/${w.sid}/stop`, {}, "Stopped."))))) : h("p.mut", {}, "Nobody is watching."),
    d.errors.length ? h("ul.lines", {}, d.errors.map(e => h("li.warn", {}, e))) : null,
    h("div.stats", {},
      stat("Films", sum("film", "titles").toLocaleString(), gb(sum("film", "size"))), stat("TV shows", sum("show", "titles").toLocaleString(), `${plural(sum("show", "files"), "episode")}, ${gb(sum("show", "size"))}`),
      stat("Free space", gb(d.free)), g ? stat("Graphics card", `${g.use ?? 0}%`, [g.name.replace("NVIDIA GeForce ", ""), g.temp != null ? g.temp + "°C" : null].filter(Boolean).join(", "), g.use ?? 0) : stat("Graphics card", "None", "Videos are converted by the processor"),
      stat("Server processor", `${d.load}%`, "Everything on the server", d.load), d.live ? stat("Live TV", plural(d.live.channels, "channel"), d.live.last ? "Guide updated " + ago(d.live.last) : "Getting the guide…") : null,
      stat("Recordings", (d.recordings.done || 0).toLocaleString(), d.next ? `Next: ${d.next.title}, ${day(d.next.start)} ${hm(d.next.start)}` : "Nothing booked"),
      stat("Last backup", d.backup ? ago(d.backup.made) : "None yet", d.backup ? small(d.backup.size) : null),
      d.ldoctor && d.ldoctor.ok ? stat("Library Doctor", d.ldoctor.score != null ? `${d.ldoctor.score}` : "–", d.ldoctor.running ? `Checking now${d.ldoctor.progress ? ", " + Math.round(d.ldoctor.progress) + "%" : ""}…` : `${plural(d.ldoctor.open, "thing")} to look at`) : null),
    ldoctorPart(d.ldoctor),
    h("h2", {}, "Recent problems"), d.problems.length ? h("ul.lines", {}, d.problems.map(p => h("li", {}, h("div", {}, h("span", {class: p.bad ? "warn" : ""}, p.what), h("div.sub", {}, ago(p.at)))))) : h("p.mut", {}, "None since Tellynest started " + ago(d.started) + "."),
    await alertsPart(), h("p.sub", {}, "Tellynest " + d.version)];
}
async function alertsPart() {
  const a = await api("settings/alerts"), url = h("input", {type: "url", required: true, value: a.url || "", placeholder: "https://gotify.example.com", "aria-label": "Gotify's address"}),
    tok = h("input", {type: "password", autocomplete: "off", required: !a.on, placeholder: a.on ? "Saved: leave empty to keep" : "App token", "aria-label": "Gotify app token"});
  const test = h("button.quiet", {type: "button", onclick: async () => { try { await api("settings/alerts", {test: true}); toast("Sent. Check Gotify."); } catch (e) { toast(e.message); } }}, "Send a test");
  const f = form([field("Gotify's address", url), field("App token", tok)], a.on ? "Save" : "Turn on", async () => { await api("settings/alerts", {url: url.value, token: tok.value, test: true}); toast("Saved, and a test was sent."); route(); });
  return h("details.person", {}, h("summary", {}, h("b", {}, a.on ? "Problems are sent to Gotify" : "Send problems to Gotify")),
    h("p.mut", {}, "Failed recordings and backups, scan problems and live TV errors go to your phone. The same problem is sent at most every 6 hours."), f,
    a.on ? h("div.acts", {}, test, sure("Stop sending", "Press again to stop", async () => { await api("settings/alerts", {off: true}); toast("Stopped."); route(); })) : null);
}
function ldoctorPart(L) {
  if (!L) {
    const url = h("input", {type: "url", required: true, placeholder: "https://librarydoctor.example.com", "aria-label": "Library Doctor's address"}), code = h("input", {required: true, maxlength: 20, autocomplete: "off", placeholder: "ABCDE-12345"});
    return h("details.person", {}, h("summary", {}, h("b", {}, "Show Library Doctor here")),
      h("p.mut", {}, "In Library Doctor, open Settings → Phone app and make a pairing code, then type it here. Tellynest gets its own key that can only read."),
      form([field("Library Doctor's address", url), field("Pairing code", code)], "Pair", async () => { const r = await api("settings/ldoctor", {url: url.value, code: code.value}); toast("Paired with Library Doctor" + (r.server ? " on " + r.server : "") + "."); route(); }));
  }
  const done = L.last && L.last.finished ? Date.parse(L.last.finished) / 1000 : 0;
  return [h("h2", {}, "Library Doctor"), L.ok ? [
      h("p.mut", {}, [L.server, done ? `last check ${ago(done)}` + (L.last.files ? ` (${L.last.files.toLocaleString()} files)` : "") : "not checked yet", L.trash.count ? `${plural(L.trash.count, "file")} in its bin, ${gb(L.trash.size)}` : null].filter(Boolean).join(" · ")),
      L.top.length ? h("ul.lines", {}, L.top.map(([what, n]) => h("li", {}, h("div", {}, h("b", {}, what)), h("span.sub", {}, n.toLocaleString())))) : h("p.mut", {}, "Nothing to look at. Your library is in good shape."),
      h("a.btn", {href: L.url, target: "_blank", rel: "noopener"}, "Open Library Doctor")]
    : h("p.warn", {}, L.error),
    sure("Unpair", "Press again: the card goes from here", async () => { await api("settings/ldoctor/unlink", {}); toast("Unpaired. Remove Tellynest under Library Doctor's Settings → Phone app too."); route(); })];
}
async function setLibraries({act}) {
  const d = await api("settings"), rows = d.libs.map(l => {
    const on = h("input", {type: "checkbox", "aria-label": "Show " + l.name}), name = h("input", {value: l.name, maxlength: 40, required: true, "aria-label": "Name"}); on.checked = l.on;
    return {id: l.id, on, name, row: h("div.librow", {}, on, name, h("div.sub", {}, `${l.kind === "film" ? plural(l.titles, "film") : plural(l.titles, "show") + ", " + plural(l.files, "episode")}, ${gb(l.size)}`))}; });
  const often = h("select", {}, [[1, "Every hour"], [3, "Every 3 hours"], [6, "Every 6 hours"], [12, "Every 12 hours"], [24, "Once a day"], [0, "Only when I press Scan now"]].map(([v, n]) => h("option", {value: v, selected: v === d.scan_hours}, n)));
  const f = form([rows.map(r => r.row), field("Look for new films and shows", often)].flat(), "Save", async () => {
    await api("settings", {libs: Object.fromEntries(rows.map(r => [r.id, {on: r.on.checked, name: r.name.value}])), scan_hours: +often.value}); await load(); toast("Saved."); route(); }); f.classList.add("widepanel");
  const pics = h("input", {type: "checkbox"}), w = d.previews; pics.checked = w.on;
  pics.onchange = () => act("settings", {previews: pics.checked}, "Saved.");
  return [h("h2", {}, "Libraries"), h("p.mut", {}, "Untick a library to hide it from everyone. Nothing is deleted, and your files are never changed."), f,
    h("h2", {}, "Scan"), h("p.mut", {}, d.scan.running ? "Scanning now…" : d.scan.last ? `Last scanned ${ago(d.scan.last)}.` : "Not scanned yet."), d.scan.error ? h("p.warn", {}, d.scan.error) : null, h("button", {disabled: d.scan.running, onclick: rescan}, "Scan now"),
    h("h2", {}, "Preview pictures and Skip Intro"), h("p.mut", {}, "Small pictures to see where you're skipping to, a button to skip a show's opening, and the next episode offered when the credits start. They're made between midnight and 6 am, when nobody is watching. What you're in the middle of and the newest titles are done first, at any time of day."),
    h("label.tick", {}, pics, "Make them"), h("p.mut", {}, `${w.done.toLocaleString()} of ${w.all.toLocaleString()} videos done.` + (w.doing ? ` Working on ${w.doing}.` : ""))];
}
const choose = (list, v) => h("select", {}, list.map(([k, n]) => h("option", {value: k, selected: k === v}, n)));
async function setLive({again}) {
  const d = await api("settings/live"), addr = h("input", {type: "password", autocomplete: "off", required: true, placeholder: "http://…/o/…/playlist.m3u"});
  const tuner = form([field(d.address ? "New Tunerkit address" : "Tunerkit address", addr)], d.address ? "Change address" : "Connect", async () => { await api("settings/tunerkit", {address: addr.value}); await load(); toast("Connected."); again(); });
  const intro = h("p.mut", {}, "In Tunerkit, copy your output's M3U link and paste it here. It's private, so it's never shown again.");
  const addon = d.addon ? await tunerPart(again, d) : [];
  if (!d.address) return [...addon, h("h2", {}, "Connect Tunerkit"), intro, tuner];
  const update = h("button", {onclick: async () => { update.disabled = true; update.textContent = "Updating…"; try { await api("settings/guide", {}); toast("Channels and guide updated."); } catch (e) { toast(e.message); } again(); }}, "Update now");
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
  // recording
  const r = d.dvr, mins = l => l.map(m => [m, m ? plural(m, "minute") : "On time"]), early = choose(mins([0, 1, 2, 5, 10]), r.early), late = choose(mins([0, 3, 5, 10, 15, 30]), r.late), keep = choose([[0, "Until I delete them"], [7, "7 days"], [30, "30 days"], [90, "90 days"], [365, "A year"]], r.keep), streams = choose([1, 2, 3, 4].map(n => [n, n]), d.streams);
  const sportKeep = choose([[0, "Never (keep them)"], [7, "7 days"], [14, "14 days"], [30, "30 days"], [60, "60 days"]], d.sport_keep ?? 30);       // 0.55
  const warn = h("p.warn", {"aria-live": "polite"}); let agreed = r.keep; keep.onchange = () => { agreed = r.keep; warn.textContent = ""; };
  const dvr = form([field("Start recording early by", early), field("Keep recording late by", late), field("Keep recordings for", keep), field("Delete sport recordings after", sportKeep), h("p.sub", {}, "Only live sport and boxing or UFC recorded from TV. Films and shows aren't touched, and nor is Sportarr's sports folder. Press Keep on a recording to hold on to it."), field("IPTV streams you can use at once", streams), h("p.sub", {}, "Set this to what your IPTV subscription allows. Watching and recording both count."), warn], "Save", async () => {
    const k = +keep.value;
    if (k && k !== agreed) { const old = (await api("recordings")).items.filter(i => i.status === "done" && i.stop < Date.now() / 1000 - k * 86400).length; agreed = k;
      warn.textContent = `Recordings will be deleted for good after ${keep.selectedOptions[0].text.toLowerCase()}, watched or not.${old ? ` That's ${plural(old, "recording")} right away.` : ""} Press Save again to agree.`; return; }
    await api("settings", {dvr: {early: +early.value, late: +late.value, keep: k}, sport_keep: +sportKeep.value, streams: +streams.value}); toast("Saved."); again(); });
  return [h("h2", {}, "Channels and guide"), h("p.mut", {}, d.last ? `Updated ${ago(d.last)}. It updates by itself every hour.` : "Not updated yet."), d.error ? h("p.warn", {}, d.error) : null, update,
    ...addon, d.builtin ? null : [h("h2", {}, "Choose channels"), h("p.mut", {}, "Untick the ones you don't want. They disappear for everyone, on every device. Anything already set to record on them still records."), find, total, chans],
    d.records ? [h("h2", {}, "Recording"), dvr] : null, d.builtin ? null : [h("h2", {}, "Tunerkit"), h("p.mut", {}, "Connected to " + d.address), intro, tuner, h("p.sub", {}, "If you switch to a different Tunerkit, check your booked recordings afterwards.")]];
}
// ---------- the Live TV add-on: the built-in tuner (sources, guides, channels) ----------
async function tunerPart(again, live) {
  const t = await api("tuner"), when = s => s ? ago(s) : "not yet";
  if (!t.running) return [h("h2", {}, "Built-in tuner"), h("p.warn", {}, t.why || "It isn't running. The server's log says why.")];
  const out = [];
  // where Tellynest's live TV comes from
  const flip = on => sure(on ? "Use the built-in tuner" : "Go back to Tunerkit", on ? "Press again: channels and guide come from here" : "Press again to use Tunerkit",
    async () => { try { await api("tuner/use", {builtin: on}); await load(); toast(on ? "Live TV now comes from the built-in tuner." : "Live TV now comes from Tunerkit."); } catch (e) { toast(e.message); } again(); });
  out.push(h("h2", {}, "Built-in tuner"), h("p.mut", {}, (t.builtin ? "Live TV comes from the built-in tuner." : live.address ? "Live TV still comes from Tunerkit. Switch when the channels below look right." : "Add your IPTV under Sources. Live TV appears once it's there.")),
    t.builtin ? (live.address && !live.address.includes("127.0.0.1") ? flip(false) : null) : t.sources.length ? flip(true) : null,
    h("p.sub", {}, `${t.channels.on} channels switched on, ${t.channels.guided} matched to a guide.` + (t.busy ? " Updating now…" : "")));
  // sources
  const conn = s => s.max ? `${s.in_use} of ${s.max} connections in use` : `${s.in_use} in use`;
  out.push(h("h2", {}, "Sources"), h("p.mut", {}, "Your IPTV playlists. Logins are kept on the server and never shown again."),
    t.sources.length ? h("ul.lines", {}, t.sources.map(s => h("li", {}, h("div", {}, h("b", {}, s.name, s.enabled ? "" : " (off)"),
      h("div.sub", {}, [s.kind === "xtream" ? "Xtream" : "M3U", s.server, plural(s.streams, "stream"), conn(s), `updated ${when(s.last)}`, s.expires ? `account runs out ${new Date(s.expires * 1000).toLocaleDateString()}` : null].filter(Boolean).join(" · ")),
      s.error ? h("div.warn", {}, s.error) : null),
      h("div.acts", {}, h("button.quiet", {onclick: async () => { await api(`tuner/sources/${s.id}/refresh`, {}); toast("Updating " + s.name + "…"); }}, "Update"),
        h("button.quiet", {onclick: e => e.currentTarget.closest("li").after(sourceForm(s, again))}, "Change"),
        sure("Delete", "Press again: its channels go too", async () => { await api(`tuner/sources/${s.id}/delete`, {}); toast(s.name + " deleted."); again(); }))))) : h("p.mut", {}, "No sources yet."),
    h("details.person", {}, h("summary", {}, h("b", {}, "Add a source")), sourceForm(null, again)));
  // guides
  out.push(h("h2", {}, "Guides"), h("p.mut", {}, "XMLTV guide files. Channels are matched to them by themselves; fix any that are wrong under Channels."),
    t.guides.length ? h("ul.lines", {}, t.guides.map(g => h("li", {}, h("div", {}, h("b", {}, g.name, g.enabled ? "" : " (off)"),
      h("div.sub", {}, [g.server, `${g.channels.toLocaleString()} channels`, `${g.programmes.toLocaleString()} programmes`, `updated ${when(g.last)}`].join(" · ")), g.error ? h("div.warn", {}, g.error) : null),
      h("div.acts", {}, h("button.quiet", {onclick: async () => { await api(`tuner/guides/${g.id}/refresh`, {}); toast("Updating " + g.name + "…"); }}, "Update"),
        sure("Delete", "Press again to delete", async () => { await api(`tuner/guides/${g.id}/delete`, {}); toast(g.name + " deleted."); again(); }))))) : h("p.mut", {}, "No guides yet."),
    h("details.person", {}, h("summary", {}, h("b", {}, "Add a guide")), guideForm(again)));
  out.push(h("h2", {}, "Channels"), tunerChannels(t));
  return out;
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
async function setVideo({again}) {
  const d = await api("settings"), c = d.convert, quality = choose([[0, "Original, up to 4K"], [1080, "1080p"], [720, "720p"], [480, "480p"]], c.quality);
  return [h("h2", {}, "Picture quality"), h("p.mut", {}, "The best picture anyone gets. Anything bigger is converted down to this, which is more work for the server."),
    form([field("Highest quality", quality)], "Save", async () => { await api("settings", {convert: {...c, quality: +quality.value}}); await load(); toast("Saved. It's used from the next thing you play."); again(); }),
    h("h2", {}, "What each device gets"), info([["Apple TV app and AirPlay", "The original picture, 4K and HDR included, when the TV can show it."], ["Browsers and phones", "The original when the browser can play it. Otherwise converted, up to 1080p."],
      ["Away from home", "Up to 1080p, so 4K doesn't fill your home broadband."], ["Chromecast", "Up to 1080p, without HDR, which every Chromecast can show."]])];
}
async function setAudio({again}) {
  const d = await api("settings"), a = d.audio, L = d.language_choices, sur = h("input", {type: "checkbox"}); sur.checked = a.surround;
  sur.onchange = async () => { try { await api("settings", {audio: {...a, surround: sur.checked}}); a.surround = sur.checked; toast("Saved. It's used from the next thing you play."); } catch (e) { sur.checked = !sur.checked; toast(e.message); } };
  const lang = choose([...L, ["file", "Whatever the film starts with"]], a.lang), subs = choose([["off", "Off"], ["foreign", "Only when it's in another language"], ["always", "Always on"]], a.subs), sl = choose(L, a.sublang), slF = field("Subtitle language", sl);
  const sync = () => slF.hidden = subs.value === "off"; subs.onchange = sync; sync();
  return [h("h2", {}, "Surround sound"), h("p.mut", {}, "TVs that can play 5.1 get it. Turn it off if your TV or soundbar has trouble with it, and everything plays in stereo."),
    h("label.tick", {}, sur, "Surround sound on TVs"), info([["Apple TV", "Dolby Digital as it is. Other surround is turned into 5.1."], ["Browsers, phones and Chromecast", "Always stereo."]]),
    h("h2", {}, "Languages for new people"), h("p.mut", {}, "What someone starts with when they use an invite. They can change it on their Account page. Profiles start with their account's."),
    form([field("Sound", lang), field("Subtitles", subs), slF], "Save", async () => { await api("settings", {audio: {...a, lang: lang.value, subs: subs.value, sublang: sl.value}}); toast("Saved."); again(); })];
}
async function setConvert({again}) {
  const d = await api("settings"), c = d.convert, most = choose([1, 2, 3, 4].map(n => [n, n]), c.most), engine = choose([["auto", d.gpu ? `Graphics card (${d.gpu.replace("NVIDIA GeForce ", "")})` : "Graphics card, if there is one"], ["cpu", "Processor only"]], c.engine);
  return [h("h2", {}, "Converting"), h("p.mut", {}, "Films and shows play as they are when a device can show them. When it can't, Tellynest converts them as you watch. Live TV is always converted."),
    form([field("Films and shows converted at once", most), field("Convert with", engine), h("p.sub", {}, "If the graphics card can't manage a file, the processor does it. Processor only is much slower, and 4K films may stutter.")], "Save", async () => {
      await api("settings", {convert: {...c, most: +most.value, engine: engine.value}}); toast("Saved. It's used from the next thing you play."); again(); })];
}
async function setNetwork({again}) {
  const d = await api("settings/network"), url = h("input", {value: d.url, placeholder: d.usual || location.origin, autocapitalize: "none", spellcheck: "false", inputmode: "url"}), out = h("ul.lines", {"aria-live": "polite"}), use = d.url || d.usual;
  const row = (name, ok, why) => h("li", {}, h("div", {}, h("b", {}, name), why ? h("div.sub", {}, why) : null), h("span", {class: ok ? "good" : "warn"}, ok ? "Working" : "Not working"));
  // a picture may come from another address, so it shows whether this device can really open it
  const opens = u => new Promise(done => { const i = new Image(), t = setTimeout(() => done(false), 8000); i.onload = () => { clearTimeout(t); done(true); }; i.onerror = () => { clearTimeout(t); done(false); }; i.src = `${u}/static/icon-180.png?test=${Date.now()}`; });
  const test = h("button", {onclick: async () => { test.disabled = true; test.textContent = "Testing…"; out.replaceChildren();
    try { const [a, l] = await Promise.all([use ? opens(use) : null, api("settings/test", {})]); out.replaceChildren(...(use ? [row(use.replace(/^https?:\/\//, ""), a, a ? "This device can open it" : "This device can't open it")] : []), ...l.map(x => row(x.name, x.ok))); } catch (e) { toast(e.message); }
    test.disabled = false; test.textContent = "Test connections"; }}, "Test connections");
  return [h("h2", {}, "How people connect"), info([["At home", (d.url || d.usual || location.origin).replace(/^https?:\/\//, "")], ...(d.away ? [["Away from home", d.away.replace(/^https?:\/\//, "") + ", from UK addresses only. Settings and admin pages only work at home. Chromecast and AirPlay use this address too."]] : []),
      ["This device", `${d.you}, using ${location.origin}`]]), h("p.sub", {}, "Opening or closing the way in from outside is done on the server, so it can't be changed here."),
    h("h2", {}, "Address"), h("p.mut", {}, "Used in invite links and in the steps for phones. Changing it here doesn't set the address up, so test it afterwards."),
    form([field("Address", url), d.usual ? h("p.sub", {}, `Leave it empty to use ${d.usual}`) : null].filter(Boolean), "Save", async () => { await api("settings", {network: {url: url.value}}); await load(); toast("Saved."); again(); }),
    h("h2", {}, "Connection test"), test, out];
}
async function setPeople({act, again, opened}) {
  const [d, dev, px] = await Promise.all([api("people"), api("devices"), api("settings/plex").catch(() => null)]);
  const links = px?.links || [], who = px?.people;
  const plexPick = (username, label) => { if (!who) return null; const cur = links.find(l => l.username === username)?.plex ?? null;
    const s = h("select", {"aria-label": "Plex user for " + label}, h("option", {value: ""}, "Not linked"), who.map(p => h("option", {value: p.id, selected: p.id === cur}, p.name)));
    s.onchange = async () => { try { const r = await api("settings/plex/link", {username, plex_user: s.value === "" ? null : +s.value}); toast(s.value === "" ? "No longer follows Plex." : r.added ? `Linked: ${plural(r.added, "change")} brought over.` : "Linked."); } catch (e) { toast(e.message); } };
    return field(label, s); };
  const person = p => {
    const self = p.username === LIB.user, where = "people/" + encodeURIComponent(p.username), pw = h("input", {type: "text", autocomplete: "off", minlength: 10, required: true, placeholder: "10 or more characters"});
    const role = h("select", {}, [["viewer", "Viewer"], ["admin", "Admin: everything, and these settings"]].map(([v, n]) => h("option", {value: v, selected: v === p.role}, n)));
    const many = h("select", {}, [1, 2, 3, 4, 5, 6].map(i => h("option", {value: i, selected: i === p.streams}, i)));
    const [els, read] = accessFields(p);
    const kinds = form([field("Type of account", role), ...(p.role === "admin" ? [field("Screens at once", many)] : els)], "Save", async () => {
      await api(where, p.role === "admin" ? {role: role.value, libs: p.libs, live: p.live, record: p.record, streams: +many.value} : {role: role.value, ...read()}); toast("Saved."); again(p.username); });
    const lim = h("select", {"aria-label": "Sports folder size for " + p.username}, [...new Set([20, 50, 100, 200, 500, p.sport.limit / 1e9, 0])].map(n => h("option", {value: n, selected: n * 1e9 === p.sport.limit}, n ? n + " GB" : "No limit")));
    lim.onchange = async () => { try { await api(where + "/sport-folder", {gb: +lim.value}); toast("Saved."); again(p.username); } catch (e) { toast(e.message); } };
    const sf = h("div.panel", {}, h("b", {}, "Sports folder"), h("p.sub", {}, folderText(p.sport) + (p.sport.booked ? `, ${gb(p.sport.booked)} booked` : "")), folderBar(p.sport), field("Size", lim), p.role === "admin" || p.record ? null : h("p.sub", {}, "They can't record yet: tick Record Live TV."));
    const profs = links.filter(l => l.username.toLowerCase().startsWith(p.username.toLowerCase() + "~"));
    return h("details.person", {open: p.username === opened}, h("summary", {}, h("b", {}, p.username), h("span.sub", {}, [p.role === "admin" ? "Admin" : "Viewer", self ? "you" : null, p.role === "admin" ? "everything" : access(p), p.profiles.length ? plural(p.profiles.length, "profile") : null, p.twostep ? "two-step sign-in" : null].filter(Boolean).join(" · "))),
      h("div.cols", {}, h("div", {}, kinds),
        h("div", {}, sf, who ? h("div.panel", {}, h("b", {}, "Watch history from Plex"), h("p.sub", {}, "Linked people catch up with Plex every night. Linking brings it over straight away."), plexPick(p.username, p.username), profs.map(l => plexPick(l.username, "Profile: " + l.label.split(" › ")[1]))) :
            p.profiles.length ? h("p.sub", {}, "Profiles: " + p.profiles.join(", ")) : null,
          self ? h("p.mut", {}, "To change your own password, use the Account page.") : [form([field("New password for " + p.username, pw)], "Set password", async () => { await api(where + "/password", {password: pw.value}); toast("Password set. They need to sign in again."); again(p.username); }),
            p.twostep ? sure("Turn off two-step sign-in", "Press again: for a lost phone and lost backup codes", () => act(where + "/twostep-off", {}, "Two-step sign-in is off for " + p.username + ".")) : null,
            sure("Delete account", "Press again to delete " + p.username + " and its profiles", () => act(where + "/delete", {}, p.username + " was deleted."))])));
  };
  const waiting = h("div"), pending = l => waiting.replaceChildren(...(l.length ? [h("h3", {}, "Invites not used yet"), h("ul.lines", {}, l.map(i => h("li", {}, h("div", {}, h("b", {}, i.note || "No name"), h("div.sub", {}, `${access(i)}. Ends ${new Date(i.expires * 1000).toLocaleDateString([], {day: "numeric", month: "long"})}`)), h("button.quiet", {onclick: () => act(`invites/${i.id}/delete`, {}, "Invite cancelled.")}, "Cancel"))))] : []));
  pending(d.invites);
  return [h("h2", {}, "Accounts"), h("p.mut", {}, "Open someone to choose what they can watch, which Plex user's history they follow, or to set a new password."), d.people.map(person),
    h("h2", {}, "Invite someone"), h("p.mut", {}, "Makes a link that works once. They choose their own username and password."), inviteBox({}, async () => pending((await api("people")).invites)), waiting,
    h("h2", {}, "Signed-in devices"), h("p.mut", {}, "Everyone's phones, browsers and TVs."), h("ul.lines", {}, dev.map(x => h("li", {}, h("div", {}, h("b", {}, x.name), h("div.sub", {}, `${x.who || x.user}, last used ${ago(x.used)}`)), x.this ? h("span.mut", {}, "This one") : sure("Sign out", "Press again to sign it out", () => act(`devices/${x.id}/remove`, {}, x.name + " was signed out.")))))];
}
function inviteBox({name, plex}, done) {       // a form that makes an invite link, and shows it once
  const note = h("input", {maxlength: 60, placeholder: "For example, Mum", value: name || ""}), [els, read] = accessFields({libs: ["movies", "tv"], live: false, record: false, streams: 1}), result = h("div", {"aria-live": "polite"});
  return [form([field("Who is it for?", note), ...els], "Create invite link", async () => {
    const r = await api("invites", {note: note.value, plex_user: plex ?? null, ...read()}), link = (LIB.url || location.origin) + "/#/invite/" + r.token, box = h("input", {value: link, readonly: true, "aria-label": "Invite link", onfocus: e => e.target.select()});
    result.replaceChildren(h("p", {}, `Send this link. It works once, for ${r.days} days. It won't be shown again.`), h("div.copy", {}, box, h("button", {type: "button", onclick: async () => {
      try { await navigator.clipboard.writeText(link); } catch { box.focus(); box.select(); document.execCommand("copy"); } toast("Link copied."); }}, "Copy")));
    note.value = name || ""; await done?.();
  }), result];
}
async function setPlex({again}) {
  const d = await api("settings/plex"), intro = "Plex isn't changed. For each film or episode the newer of the two wins, so nothing watched here is undone.";
  if (!d.people) return [h("h2", {}, "Import from Plex"), h("p.mut", {}, intro), h("p.empty", {}, "Plex's data isn't connected to Tellynest.")];
  const on = h("input", {type: "checkbox"}); on.checked = d.sync;
  on.onchange = async () => { try { await api("settings", {plex_sync: on.checked}); toast(on.checked ? "It'll catch up every night at 4 am." : "Nightly catching up is off."); } catch (e) { on.checked = !on.checked; toast(e.message); } };
  const now = h("button", {onclick: async () => { now.disabled = true; now.textContent = "Working…"; try { const r = await api("settings/plex/sync", {}); toast(r.people ? `${plural(r.people, "account")} caught up, ${plural(r.changed, "change")}.` : "Nobody is linked to Plex yet."); } catch (e) { toast(e.message); } again(); }}, "Catch up now");
  const linked = id => d.links.filter(l => l.plex === id);
  return [h("h2", {}, "Every night"), h("p.mut", {}, "Each account or profile can follow one Plex user. What they watch in Plex is marked as watched here too. " + intro),
    h("label.tick", {}, on, "Catch up every night at 4 am"), h("div.acts", {}, now, h("a.quietlink", {href: "#/settings/users"}, "Choose who follows whom in Users & sharing")),
    h("h2", {}, "People in Plex"), d.people.length ? null : h("p.empty", {}, "Nobody in Plex has watched anything that's in your library."), d.people.map(p => {
      const l = linked(p.id);
      return h("details.person", {}, h("summary", {}, h("b", {}, p.name), h("span.sub", {}, [`${p.watched.toLocaleString()} watched, ${p.part.toLocaleString()} part way`, l.length ? "followed by " + l.map(x => x.label).join(", ") : "not followed", d.invited.includes(p.id) ? "invite waiting" : null].filter(Boolean).join(" · "))),
        h("h3", {}, "They have an account here"), h("p.mut", {}, "Link them in ", h("a.link", {href: "#/settings/users"}, "Users & sharing"), ". Their history comes over straight away, then every night."),
        h("h3", {}, "They're new"), h("p.mut", {}, "Their history comes over when they use the link, then every night."), inviteBox({name: p.name, plex: p.id}));
    }), h("p.sub", {}, `From Plex, ${day(d.made)} ${hm(d.made)}.`)];
}
// who watched what, on which device, and whether it had to be converted
async function setActivity() {
  const d = await api("settings/activity"), groups = new Map();
  for (const r of d.plays) { const k = day(r.last); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
  const how = r => r.live ? "Live TV" : r.mode === "copy" ? "Direct play" : r.mode ? `Converted${r.height ? ", " + r.height + "p" : ""}` : "";
  const mins = s => s < 3600 ? Math.max(1, Math.round(s / 60)) + " min" : (s / 3600).toFixed(1).replace(/\.0$/, "") + " h";
  return [h("h2", {}, "Watching now"),
    d.now.length ? h("ul.lines", {}, d.now.map(x => h("li", {}, h("div", {}, h("b", {}, x.what), h("div.sub", {}, `${x.user} · ${x.live ? "Live TV" : x.mode === "copy" ? "Direct play" : "Converted " + x.height + "p"} · since ${hm(x.began)}`))))) : h("p.mut", {}, "Nobody is watching right now."),
    h("h2", {}, "The last 30 days"),
    d.people.length ? h("ul.lines", {}, d.people.map(x => h("li", {}, h("div", {}, h("b", {}, x.who), h("div.sub", {}, `${x.plays} ${x.plays === 1 ? "thing" : "things"} played · about ${mins(x.secs || 0)}${x.live ? ` · ${x.live} live TV` : ""} · ${Math.round(100 * (x.direct || 0) / Math.max(1, x.plays - (x.live || 0)))}% direct play`))))) : h("p.mut", {}, "Nothing played yet. New plays show here from now on."),
    ...(d.deleted?.length ? [h("h2", {}, "Deleted recordings"), h("p.mut", {}, "Recordings the clean-up removed (Settings > Live TV & DVR), kept on this list for 90 days."),
      h("ul.lines", {}, d.deleted.map(r => h("li", {}, h("div", {}, h("b", {}, r.title), h("div.sub", {}, [r.chname, "recorded " + day(r.recorded), gb(r.size), "booked by " + r.who, "deleted " + day(r.at) + " " + hm(r.at), r.why].join(" · "))))))] : []),
    h("h2", {}, "History"), h("p.mut", {}, "Each time something was played, kept for 90 days."),
    ...[...groups].map(([k, l]) => [h("h3.dayhead", {}, k), h("ul.lines", {}, l.map(r => h("li", {}, h("div", {}, h("b", {}, r.title_id ? h("a", {href: `#/title/${r.title_id}`}, r.what) : r.what),
      h("div.sub", {}, [r.who, r.device, how(r), `${hm(r.at)}${r.last - r.at > 120 ? "–" + hm(r.last) : ""}`].filter(Boolean).join(" · "))))))])];
}

// what's missing or doubled up, found from the files themselves
async function setHealth() {
  const d = await api("settings/health"), shows = new Map();
  for (const g of d.gaps) { if (!shows.has(g.id)) shows.set(g.id, {title: g.title, seasons: []}); shows.get(g.id).seasons.push(g); }
  const eps = l => l.length > 12 ? l.slice(0, 12).join(", ") + "…" : l.join(", ");
  return [h("h2", {}, "Missing episodes"), h("p.mut", {}, "Episodes missing between ones you have. New episodes still to come aren't counted."),
    shows.size ? h("ul.lines", {}, [...shows].map(([id, x]) => h("li", {}, h("div", {}, h("b", {}, h("a", {href: `#/title/${id}`}, x.title)),
      h("div.sub", {}, x.seasons.map(g => `Season ${g.season}: episode${g.count > 1 ? "s" : ""} ${eps(g.missing)}`).join(" · ")))))) : h("p.mut", {}, "No gaps found."),
    h("h2", {}, "More than one copy"), h("p.mut", {}, "The same film or episode twice in one library. A 4K copy in its own library isn't counted."),
    d.dupes.length ? h("ul.lines", {}, d.dupes.map(x => h("li", {}, h("div", {}, h("b", {}, h("a", {href: `#/title/${x.id}`}, x.title + (x.ep ? ` S${x.season} E${x.ep}` : ""))),
      ...x.files.map(f => h("div.sub", {}, `${f.path} · ${gb(f.size)}`)))))) : h("p.mut", {}, "No copies found."),
    h("h2", {}, "No poster"), d.nopic.length ? h("ul.lines", {}, d.nopic.map(t => h("li", {}, h("a", {href: `#/title/${t.id}`}, t.title + (t.year ? ` (${t.year})` : ""))))) : h("p.mut", {}, "Every title has a poster.")];
}

async function setReports({act, again}) {
  const d = await api("settings/reports");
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
  return [h("h2", {}, "Problems people reported"),
    h("p.mut", {}, "Find a new copy removes the file through Radarr or Sonarr (it stays in their recycle bin for 7 days), blocks the release it came from and searches for another. Search again keeps the file and only searches. Whoever reported it is told in their bell."),
    d.open.length ? h("ul.lines.gap", {}, d.open.map(item)) : h("p.mut", {}, "Nothing reported."),
    h("h2", {}, "Finished"), d.done.length ? h("ul.lines", {}, d.done.map(r => h("li", {}, h("div", {}, h("b", {}, r.title),
      h("div.sub", {}, `${r.who || r.username}: ${r.reason} · ${r.state === "fixed" ? "Fixed" : "Dismissed" + (r.reply ? ` ("${r.reply}")` : "")} · ${ago(r.updated)}`))))) : h("p.mut", {}, "None in the last 90 days.")];
}

async function setBackups({act, again}) {
  const d = await api("settings"), b = d.backup, pick = (l, v) => h("select", {}, l.map(([k, n]) => h("option", {value: k, selected: k === v}, n))), KIND = {auto: "Nightly", manual: "Made by you", "before-restore": "Made before a restore"};
  const on = h("input", {type: "checkbox"}), hour = pick([...Array(24).keys()].map(i => [i, String(i).padStart(2, "0") + ":00"]), b.hour), keep = pick([[7, "7 days"], [14, "14 days"], [30, "30 days"]], b.keep); on.checked = b.on;
  const done = async () => { toast("Backup restored."); await load(); route(); }, chosen = h("div"), file = h("input", {type: "file", accept: ".gz", "aria-label": "Choose a backup file", onchange: () => { const x = file.files[0]; chosen.replaceChildren(...(x ? [sure("Restore this file", "Press again to replace what's here", async () => {
    try { const r = await fetch("/api/backups/upload", {method: "POST", headers: {"Content-Type": "application/gzip"}, body: x}), j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "That didn't work."); await done(); } catch (e) { toast(e.message); } })] : [])); }});
  return [h("h2", {}, "Backups"), h("p.mut", {}, "Saves accounts, saved places, favourites, series to record and these settings. Films, shows and recordings aren't included."),
    h("button.main", {onclick: () => act("backups", {}, "Backed up.")}, "Back up now"),
    d.backups.length ? h("ul.lines.gap", {}, d.backups.map(x => h("li", {}, h("div", {}, h("b", {}, `${day(x.made)} ${hm(x.made)}`), h("div.sub", {}, `${KIND[x.kind]}, ${small(x.size)}`)), h("div.acts", {}, h("a.quietlink", {href: "/api/backups/" + x.name, download: ""}, "Download"),
      sure("Restore", "Press again to replace what's here", async () => { try { await api(`backups/${x.name}/restore`, {}); await done(); } catch (e) { toast(e.message); } }), sure("Delete", "Press again to delete", () => act(`backups/${x.name}/delete`, {}, "Deleted.")))))) : h("p.mut", {}, "No backups yet."),
    h("h2", {}, "Every night"), form([h("label.tick", {}, on, "Back up every night"), field("At", hour), field("Keep them for", keep)], "Save", async () => { await api("settings", {backup: {on: on.checked, hour: +hour.value, keep: +keep.value}}); toast("Saved."); again(); }),
    h("h2", {}, "Restore from a file"), h("p.mut", {}, "Use a backup you downloaded earlier. Your own account stays as it is now, and a backup is made first."), h("div.copy", {}, file), chosen];
}

// ---------- pages ----------
function route() {
  if (LIB) tourBtn();
  closePlayer(); meMenu(false); noCardMenu();
  if (!LIB) return;
  const [, a, b, c, d] = location.hash.split("/");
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
  else if (a === "night") nightPage(b);
  else if (a === "soon") soonPage(b); else if (a === "person" && b) personPage(b);
  else if (a === "search" && b) search(decodeURIComponent(b)); else home();
}
addEventListener("hashchange", () => { if (location.hash.startsWith("#/invite/")) return invitePage(location.hash.slice(9)); route(); scrollTo(0, 0); });
$("#search").oninput = e => { const q = e.target.value.trim(); history.replaceState(null, "", q ? "#/search/" + encodeURIComponent(q) : "#/"); route(); };
(async () => {
  if (location.hash.startsWith("#/invite/")) return invitePage(location.hash.slice(9));
  const s = await fetch("/api/setup").then(r => r.ok ? r.json() : {}).catch(() => ({}));       // 0.53: a brand-new install, with no accounts yet
  if (s.needed) return setupPage();
  load().then(route).catch(() => { if (!LIB) loginPage(); });
})();
