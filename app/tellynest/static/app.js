"use strict";
const $ = s => document.querySelector(s), page = $("#page"), box = $("#player");
let LIB = null, P = null, stopping = null;      // stopping: the last "stop" still on its way, so it counts before the next play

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
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Something went wrong (" + r.status + ").");
  return d;
}
const LIBNAMES = {movies: "Films", movie4k: "Films in 4K", tv: "TV shows", tv4k: "TV shows in 4K"};       // the admin can rename them
let toastT;
function toast(t) { const e = $("#toast"); e.textContent = t; e.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => e.hidden = true, 5000); }
const show = (...k) => { page.replaceChildren(...k.flat().filter(Boolean)); };
const clock = s => { s = Math.max(0, Math.floor(s || 0)); const p = n => String(n).padStart(2, "0"); return (s >= 3600 ? Math.floor(s / 3600) + ":" + p(Math.floor(s % 3600 / 60)) : Math.floor(s / 60)) + ":" + p(s % 60); };
const epName = e => `S${e.season} E${e.ep}${e.ep_end > e.ep ? "–" + e.ep_end : ""}`;

function picture(t, extra) {
  const img = h("img", {src: t.poster, alt: "", loading: "lazy"});
  img.addEventListener("error", () => img.remove());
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
    picture(t, [...badges(t, c), c && c.dur ? h("div.prog", {}, h("i", {"width%": 100 * c.pos / c.dur})) : null]),
    h("div.name", {}, t.title), h("div.sub", {}, c && c.season != null && t.kind === "show" ? epName(c) : t.year || ""));
}

function loginPage() {
  $("#top").hidden = true;
  const err = h("p.err", {role: "alert"});
  const u = h("input", {name: "username", autocomplete: "username", autocapitalize: "none", required: true});
  const p = h("input", {name: "password", type: "password", autocomplete: "current-password", required: true});
  show(h("form.login", {onsubmit: async e => {
    e.preventDefault(); err.textContent = "";
    try { await api("login", {username: u.value.trim(), password: p.value}); await load(); route(); }
    catch (x) { err.textContent = x.message; }
  }}, h("img", {src: "/static/icon.svg", width: 56, height: 56, alt: ""}), h("h1", {}, "Sign in to Tellynest"),
    h("label", {}, "Username", u), h("label", {}, "Password", p), err, h("button.main", {}, "Sign in")));
  u.focus();
}
async function load() { LIB = await api("library"); sideMenu(); Object.assign(LIBNAMES, LIB.names); $("#top").hidden = false; $("#livelink").hidden = !LIB.live;
  $("#filmlink").hidden = !LIB.titles.some(t => t.kind === "film"); $("#showlink").hidden = !LIB.titles.some(t => t.kind === "show" && !t.sport); $("#sportlink").hidden = !LIB.titles.some(t => t.sport); $("#setlink").hidden = LIB.role !== "admin"; $("#reclink").hidden = !LIB.record; topRight(); }
// your picture, or the first letter of your name
const avatar = () => LIB.picture ? h("img", {src: "/api/account/picture?v=" + LIB.picture, alt: ""}) : h("span", {"aria-hidden": "true"}, LIB.user[0].toUpperCase());
const meMenu = open => { const m = $("#memenu"); m.hidden = !open; $("#me").setAttribute("aria-expanded", open); };
function topRight() {
  const b = $("#me"); b.replaceChildren(avatar()); b.title = LIB.user; b.setAttribute("aria-label", `${LIB.user}: your account`);
  $("#memenu").replaceChildren(h("b", {}, LIB.user), h("a", {href: "#/account", onclick: () => meMenu(false)}, "Account"), h("a", {href: "#/watchlist", onclick: () => meMenu(false)}, "Watchlist"), h("button", {onclick: signOut}, "Sign out"));
  b.onclick = () => { meMenu($("#memenu").hidden); if (!$("#memenu").hidden) $("#memenu a").focus(); };
}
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
  return [h("div.who", {}, face, h("div", {}, h("h1", {}, LIB.user), h("p.mut", {}, LIB.role === "admin" ? "Admin account" : "Viewer account"), h("button", {onclick: () => pick.click()}, "Change picture"), " ", off, pick)), said];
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
  const open = async n => {
    const p = picks[n]; let t;
    try { t = cache[p.id] ||= await api("title/" + p.id); } catch { return; }
    const it = upNext(t), f = it.files[0], show_ = t.kind === "show", img = h("img.back", {src: t.fanart, alt: ""}); img.addEventListener("error", () => img.remove());
    dots.replaceChildren(...picks.map((x, i) => h("button", {"aria-label": x.title, "aria-current": i === n ? "true" : null, onclick: () => open(i).then(() => dots.children[i]?.focus())})));
    box.replaceChildren(img, h("div.feattext", {}, h("div.kick", {}, show_ ? "New on TV" : "New film"), h("h1", {}, t.title),
      h("div.facts", {}, [t.year, !show_ && t.runtime ? t.runtime + " min" : null, t.cert, t.rating ? "★ " + t.rating : null, t.genres.slice(0, 3).join(", ")].filter(Boolean).join("  ·  ")), h("p", {}, t.overview),
      h("div.acts", {}, h("button.main", {onclick: () => openPlayer(t, it, f, it.pos)}, (it.pos ? "Resume" : "Play") + (show_ ? " " + epName(it) : "")), h("a.btn", {href: "#/title/" + t.id}, "More info"))), dots);
  };
  if (picks.length) open(0);
  return picks.length ? box : null;
}
async function homeRows(recent) {
  const at = location.hash;
  if (LIB.live) { try { await liveLoad(); } catch { live.list = []; } if (location.hash !== at || P || !LIB) return; }
  const nf = recent("film").filter(t => !t.watched), ns = recent("show");
  let now = LIB.live ? onNow() : null;
  show(feature([nf[0], ns[0], nf[1], ns[1], nf[2]].filter(Boolean)), contShelf(), slider("Watchlist", saved().slice(0, 20), {all: "#/watchlist"}), now,
    newShelf("film"), newShelf("show"), soonShelf(), ratedShelf("film"), genreShelves("film", 1),
    LIB.role === "admin" ? h("p.sub", {}, `${LIB.scan.titles} titles, ${LIB.scan.files} files. `, h("button.quiet", {onclick: rescan}, "Rescan library")) : null);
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
  const at = location.hash; let d;
  try { d = await api("calendar"); } catch (e) { return show(h("p.empty", {}, e.message)); }
  if (location.hash !== at) return;
  const p2 = n => String(n).padStart(2, "0"), ymd = t => `${t.getFullYear()}-${p2(t.getMonth() + 1)}-${p2(t.getDate())}`;
  const local = x => ymd(new Date(x.when.length > 10 ? x.when : x.when + "T12:00"));
  const pick = x => want === "all" || (want === "eps" ? x.kind === "episode" : want === "films" ? x.kind === "film" : x.kind === "show");
  const days = new Map();
  for (const x of d.items.filter(pick)) { const k = local(x); days.has(k) || days.set(k, []); days.get(k).push(x); }
  const now = new Date(), first = new Date(now.getFullYear(), now.getMonth(), 1), last = [...days.keys()].sort().pop();
  const shown = month || first, lastMonth = last ? new Date(+last.slice(0, 4), +last.slice(5, 7) - 1, 1) : first;
  Object.assign(CAL, {want, month: shown, day});
  const go = (m, dd = null) => calendarPage(want, m, dd);
  const href = x => x.kind === "episode" || x.id ? "#/title/" + x.id : "#/discover/" + enc(x.pick.key);
  const time = x => x.when.length > 10 ? new Date(x.when).toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"}) : "";
  const card = x => h("a.tile", {href: href(x)},
    picture({title: x.title, poster: x.poster}, x.kind === "film" ? h("span.tag", {}, x.what === "home" ? "Stream / buy" : "Cinema") : x.first ? h("span.tag", {}, x.kind === "show" ? "New series" : "New season") : null),
    h("div.name", {}, x.title), h("div.sub", {}, [x.sub, time(x)].filter(Boolean).join("  ·  ")));
  // the month: Monday to Sunday, from the week the 1st is in to the week the last day is in
  const start = new Date(shown); start.setDate(1 - (shown.getDay() + 6) % 7);
  const end = new Date(shown.getFullYear(), shown.getMonth() + 1, 0), cells = [];
  for (const t = new Date(start); t <= end || (t.getDay() + 6) % 7; t.setDate(t.getDate() + 1)) {
    const k = ymd(t), l = days.get(k) || [], other = t.getMonth() !== shown.getMonth();
    const label = t.toLocaleDateString("en-GB", {weekday: "long", day: "numeric", month: "long"}) + (l.length ? ", " + plural(l.length, "thing") + " coming" : "");
    cells.push(h("button.calcell" + (other ? ".out" : "") + (k === ymd(now) ? ".today" : "") + (k === day ? ".sel" : "") + (l.length ? ".has" : ""),
      {type: "button", "aria-label": label, "aria-haspopup": l.length ? "dialog" : null, onclick: () => l.length && dayPopup(k, l)},
      h("span.num", {}, t.getDate()),
      l.slice(0, 3).map((x, i) => h("span.calent" + (i ? "" : ".lead"), {}, h("img", {src: x.poster, alt: "", loading: "lazy"}), h("span", {}, x.title))),
      l.length > 3 ? h("span.calmore", {}, `+${l.length - 3} more`) : null));
  }
  const tab = (k, name) => h("button" + (want === k ? ".on" : ""), {type: "button", "aria-pressed": String(want === k), onclick: () => calendarPage(k, shown, null)}, name);
  const prev = new Date(shown.getFullYear(), shown.getMonth() - 1, 1), next = new Date(shown.getFullYear(), shown.getMonth() + 1, 1);
  // a popup with everything on the day picked
  const dayPopup = (k, l) => {
    const box = h("dialog.ask.calpop", {"aria-label": niceWhen(k)}, h("div.calpophead", {}, h("h2", {}, niceWhen(k).replace(/^./, c => c.toUpperCase())),
      h("button.quiet", {type: "button", "aria-label": "Close", onclick: () => box.close()}, "✕")),
      h("p.sub", {}, plural(l.length, "release")), h("div.grid", {}, l.map(card)));
    box.addEventListener("close", () => box.remove()); box.addEventListener("click", e => { if (e.target === box || e.target.closest("a")) box.close(); });
    document.body.append(box); box.showModal();
  };
  show(h("div.bar", {}, h("h1", {}, "Calendar")), h("div.tabs.caltabs", {}, tab("all", "Everything"), tab("eps", "My shows"), tab("films", "Films"), tab("series", "New series")),
    h("div.calhead", {}, h("button.quiet", {type: "button", "aria-label": "Previous month", disabled: shown <= first, onclick: () => go(prev)}, "‹"),
      h("h2", {}, shown.toLocaleDateString("en-GB", {month: "long", year: "numeric"})),
      h("button.quiet", {type: "button", "aria-label": "Next month", disabled: next > lastMonth, onclick: () => go(next)}, "›")),
    h("div.calweek", {"aria-hidden": "true"}, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map(n => h("span", {}, n))),
    h("div.calgrid", {}, cells),
    h("p.mut.calhint", {}, days.size ? "Pick a day to see everything on it." : "Nothing coming up here in the next few weeks."));
}
// Discover: the latest films and series, whether they're here or not. Made every morning on the NAS.
const DISC = {at: 0, d: null};
async function discoverLoad(fresh) { if (fresh || !DISC.d || Date.now() - DISC.at > 300000) { DISC.d = await api("discover"); DISC.at = Date.now(); } return DISC.d; }
function dTile(t) {
  const tag = t.id ? h("span.tag.seen", {}, "In library") : t.request ? h("span.tag", {}, t.request.state === "available" ? "Downloaded" : "Requested") : null;
  const soon = t.kind === "film" ? t.cinema : t.started, ahead = soon && soon > new Date().toISOString().slice(0, 10);
  return h("a.tile", {href: "#/discover/" + enc(t.key)}, picture(t, tag), h("div.name", {}, t.title), h("div.sub", {}, ahead ? (t.kind === "film" ? "In cinemas " : "Starts ") + niceWhen(soon) : [t.year, t.kind === "show" ? "Series" : "Film"].filter(Boolean).join("  ·  ")));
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
    h("div.long", {}, h("p", {}, t.overview || "No description yet."), cast, h("div.acts", {}, play, ask, trailer, keep), said)));
  if (innerWidth > 700) { const hero = $("#page .hero"), l = hero.lastChild; hero.children[1].append(...l.childNodes); l.remove(); }
}
async function rescan() {
  try {
    await api("scan", {}); toast("Rescanning…");
    do { await new Promise(r => setTimeout(r, 1500)); await load(); } while (LIB.scan.running);
    toast(LIB.scan.error || "Library is up to date."); route();
  } catch (e) { toast(e.message); }
}
const prefs = {film: {sort: "title", genre: "", only: ""}, show: {sort: "title", genre: "", only: ""}};
function browse(kind) {
  const f = prefs[kind], all = LIB.titles.filter(t => t.kind === kind && !t.sport), grid = h("div.grid"), count = h("span.mut");
  const genres = [...new Set(all.flatMap(t => t.genres))].sort();
  const draw = () => {
    let l = all.filter(t => (!f.genre || t.genres.includes(f.genre)) && (!f.only || (f.only === "4k" ? t.uhd : !t.watched)));
    if (f.sort === "added") l.sort((a, b) => b.added - a.added);
    if (f.sort === "year") l.sort((a, b) => (b.year || 0) - (a.year || 0));
    if (f.sort === "rating") l.sort((a, b) => (b.rating || 0) - (a.rating || 0));
    count.textContent = l.length; grid.replaceChildren(...(l.length ? l.map(t => tile(t)) : [h("p.empty", {}, "Nothing matches these filters.")]));
  };
  const pick = (k, label, opts) => h("select", {"aria-label": label, onchange: e => { f[k] = e.target.value; draw(); }}, opts.map(([v, n]) => h("option", {value: v, selected: f[k] === v}, n)));
  show(tabs(kind, "library"), h("div.bar", {}, h("h2", {}, "All " + WORD[kind] + " ", count),
    pick("genre", "Genre", [["", "All genres"], ...genres.map(g => [g, g])]),
    pick("only", "Show", [["", "Everything"], ["4k", "4K only"], ...(kind === "film" ? [["new", "Not watched"]] : [])]),
    pick("sort", "Sort by", [["title", "A to Z"], ["added", "Newest added"], ["year", "Release year"], ["rating", "Highest rated"]])), grid);
  draw();
}
// ---------- Recommended, Library, Collections, Categories ----------
const WORD = {film: "films", show: "shows"}, some = (kind, n) => n + " " + (n === 1 ? kind : WORD[kind]), enc = encodeURIComponent;
const tabs = (kind, on) => h("div.tabbar", {}, h("h1", {}, kind === "film" ? "Films" : "TV Shows"), h("nav.tabs", {"aria-label": kind === "film" ? "Films" : "TV Shows"},
  ["recommended", "library", "collections", "categories"].map(t => h("a", {href: `#/${WORD[kind]}/${t}`, "aria-current": t === on ? "page" : null}, t[0].toUpperCase() + t.slice(1)))));
const ofKind = kind => LIB.titles.filter(t => t.kind === kind && !t.sport), best = l => [...l].sort((a, b) => (b.rating || 0) - (a.rating || 0)), poster = l => l.map(t => tile(t));
const mix = l => { const day = Math.floor(Date.now() / 864e5), k = t => (t.id * 9301 + day * 49297) % 233280; return [...l].sort((a, b) => k(a) - k(b)); };       // a different pick each day
const contShelf = kind => { const by = new Map(LIB.titles.map(t => [t.id, t])); return slider("Continue watching", LIB.continue.filter(c => !kind || by.get(c.id).kind === kind).map(c => contCard(by.get(c.id), c)), {wide: true}); };
const newShelf = kind => slider(kind === "film" ? "Newest films" : "Newest TV", poster(ofKind(kind).sort((a, b) => b.added - a.added).slice(0, 20)), {all: `#/${WORD[kind]}/library`, before: () => { prefs[kind] = {sort: "added", genre: "", only: ""}; }});
const soonShelf = kind => slider("Coming soon", LIB.soon.filter(t => !kind || t.kind === kind).map(soonTile));
function soonTile(t) { const d = soonWhen(t).length && (t.kind === "film" ? t.cinema || t.home : t.home), n = d ? Math.ceil((new Date(d + "T00:00") - new Date().setHours(0, 0, 0, 0)) / 864e5) : null;
  return h("a.tile", {href: "#/soon/" + t.id}, picture(t, [h("div.badges.l", {}, h("span.tag.acc", {}, n === 0 ? "Out today" : n === 1 ? "Tomorrow" : n > 1 && n <= 60 ? `In ${n} days` : "Coming soon")), h("div.badges.r", {}, h("span.tag", {}, "Trailer"))]), h("div.name", {}, t.title), h("div.sub", {}, soonWhen(t)[0] || "No date yet")); }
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
  // the version menu; with only one version it's just text
  const buttons = it => {
    let f = it.files[0];
    const sel = it.files.length > 1 ? h("select", {"aria-label": "Version", onchange: e => f = it.files[e.target.value]}, it.files.map((x, i) => h("option", {value: i}, (x.uhd ? "4K · " : "") + x.label))) : null;
    const go = pos => openPlayer(t, it, f, pos);
    return [it.pos ? h("button.main", {onclick: () => go(it.pos)}, "Resume " + clock(it.pos)) : h("button.main", {onclick: () => go(0)}, "Play"),
      it.pos && film ? h("button", {onclick: () => go(0)}, "Start again") : null, sel,
      h("button.watchbtn" + (it.done ? ".on" : ""), {type: "button", "aria-pressed": String(it.done), title: it.done ? "Watched. Press to mark it unwatched" : "Mark as watched",
        onclick: () => mark(it, !it.done)}, h("span.wtick", {"aria-hidden": "true"}, "✓"), it.done ? " Watched" : " Mark watched")];
  };
  const body = [];
  const extra = x => { const f = {id: x.id}, it = {season: 0, ep: 0, files: [f]}; openPlayer({title: t.title, year: x.name, kind: "film", items: [it]}, it, f, 0); };
  const trailer = t.extras.find(x => x.name === "Trailer"), tb = trailer ? h("button", {onclick: () => extra(trailer)}, "Trailer") : null;
  const again = () => titlePage(id, season, ep);
  if (film) { const b = buttons(t.items[0]).filter(Boolean); b.splice(1, 0, tb, listButton(t.id)); b.push(...posterButtons(t, again)); body.push(h("div.acts", {}, b)); } else {
    const all = async done => { try { await api("watched/" + t.id, {done, whole: true}); await load(); titlePage(id, season, ep); toast(`The whole show is marked as ${done ? "watched" : "unwatched"}.`); } catch (e) { toast(e.message); } };
    body.push(h("div.acts", {}, tb, listButton(t.id), t.items.some(i => !i.done) ? h("button.quiet", {onclick: () => all(true)}, "Mark whole show watched") : null,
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
  const nx = t.next, nextLine = nx ? h("div.next", {}, (nx.ep === 1 ? (nx.season === 1 ? "New series " : `Season ${nx.season} starts `) : `Next episode, S${nx.season} E${nx.ep}, `) + niceWhen(nx.at)) : null;
  const sc = t.scores || {}, chip = (cls, name, val) => val ? h("span.score." + cls, {title: name}, h("b", {}, name), " " + val) : null;
  const scoreRow = Object.keys(sc).length ? h("div.scores", {}, chip("imdb", "IMDb", sc.imdb && sc.imdb.toFixed(1)), chip("rt", "Rotten Tomatoes", sc.rt && sc.rt + "%"),
    chip("mc", "Metacritic", sc.mc), chip("tmdb", "TMDB", sc.tmdb && sc.tmdb + "%")) : null;
  const hero = h("section.hero", {}, picture(t), h("div", {}, h("h1", {}, t.title), h("div.mut", {}, facts), scoreRow, nextLine), h("div.long", {}, h("p", {}, t.overview || "No description yet."), t.directors.length ? h("p.mut", {}, "Directed by " + t.directors.join(", ")) : null, body));
  if (innerWidth > 700) { const l = hero.lastChild; hero.children[1].append(...l.childNodes); l.remove(); }
  if (film) return show(hero, more);
  const seasons = [...new Set(t.items.map(i => i.season))].sort((a, b) => (a || 999) - (b || 999));
  const next = t.items.find(i => i.pos) || t.items.find(i => i.season && !i.done) || t.items[0];
  const sport = LIB.titles.find(x => x.id === t.id)?.sport;              // sports open on the newest year
  const list = h("ol.eps"), want = season != null ? +season : sport && seasons.length ? Math.max(...seasons) : next.season;
  const draw = s => list.replaceChildren(...t.items.filter(i => i.season === s).map(i => h("li", {id: `e${i.season}-${i.ep}`}, h("span.n", {}, i.ep + (i.ep_end > i.ep ? "–" + i.ep_end : "")),
    h("img.still", {src: i.still || `/api/art/${t.id}/wide`, alt: "", loading: "lazy", onerror: e => { e.target.onerror = null; e.target.src = t.poster; }}),
    h("div.about", {}, h("b", {}, i.title || "Episode " + i.ep, i.done ? h("span.sub", {}, "  Watched") : null), i.overview ? h("p", {}, i.overview) : null,
      i.pos && i.dur ? h("div.prog", {}, h("i", {"width%": 100 * i.pos / i.dur})) : null), h("div.acts", {}, buttons(i)))));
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
  const thumb = h("div.thumb", {hidden: true, "aria-hidden": "true"}, h("i"), h("span")), skipB = h("button.main.skipin", {hidden: true, onclick: () => { skipB.hidden = true; go(me.intro[1]); }}, "Skip Intro");
  const ui = h("div.ui", {}, h("div.head", {}, h("button", {onclick: () => leave()}, "‹ Back"), h("div", {}, h("b", {}, title.title), h("div.sub", {}, title.kind === "show" ? epName(item) + "  " + (item.title || "") : title.year || ""))),
    h("div.foot", {}, h("div.seek", {}, now, h("div.track", {}, thumb, seek), total), h("div.ctl", {}, playB, h("button", {onclick: () => jump(-10), "aria-label": "Back 10 seconds"}, "−10s"), h("button", {onclick: () => jump(30), "aria-label": "Forward 30 seconds"}, "+30s"), vol, info, h("span.gap"),
      nextItem ? h("button", {onclick: goNext}, "Next episode") : null, h("label", {}, h("span", {}, "Subtitles"), subS), h("label", {}, h("span", {}, "Audio"), audS), h("label", {}, h("span", {}, "Quality"), qS), napPick(true),
      h("button", {onclick: full}, "Full screen"))));
  box.replaceChildren(v, ui, note, soon, skipB); box.hidden = false; document.body.style.overflow = "hidden";
  const me = P = {v, sid: null, offset: 0, dur: 0, hls: null, gen: 0, dragging: false, beat: 0, hide: 0, retries: 0, sub: "", forceConvert: false, started: false, file, item, level: null, pace: new Pace(), declined: false};
  const at = () => me.seekTo ?? me.offset + v.currentTime;
  me.at = at;
  v.volume = +vol.value;

  const say = t => { note.textContent = t || ""; note.hidden = !t; };
  async function start(t, opts = {}) {
    const gen = ++me.gen; me.seekTo = t; say(me.started ? "Loading…" : "Starting…");
    if (me.hls) { me.hls.destroy(); me.hls = null; } v.pause();
    const old = me.sid; me.sid = null;
    let d;
    try { await stopping; d = await api("play/" + file.id, {start: t, quality: me.level || qS.value, audio: opts.audio ?? (audS.value ? +audS.value : null), replaces: old, hevc: CAPS.hevc && !me.forceConvert, hevc10: CAPS.hevc10 && !me.forceConvert}); }
    catch (e) { if (gen === me.gen && P === me) { say(e.message); wake(true); } return; }
    if (gen !== me.gen || P !== me) { fetch("/api/stop/" + d.sid, {method: "POST"}); return; }
    Object.assign(me, {sid: d.sid, offset: d.offset, dur: d.duration, seekTo: null});
    seek.max = Math.floor(d.duration); total.textContent = clock(d.duration);
    info.textContent = me.level ? d.size + "p, slower connection" : d.mode !== "copy" ? d.size + "p converted" : d.size < d.best * .9 ? d.size + "p copy" : "Original picture";
    Object.assign(me, {size: d.size, best: d.best, need: d.need, sheets: d.previews, intro: d.intro, credits: d.credits}); me.pace.began();
    if (!me.started) {
      audS.replaceChildren(...d.audios.map(a => h("option", {value: a.index, selected: a.index === d.audio}, a.name)));
      subS.replaceChildren(h("option", {value: ""}, "Off"), ...d.subs.map(s => h("option", {value: s.id, selected: s.id === d.sub}, s.name))); me.sub = d.sub || "";
      audS.parentNode.hidden = d.audios.length < 2; subS.parentNode.hidden = !d.subs.length; me.started = true;
    }
    if (window.Hls && Hls.isSupported()) {
      const hl = me.hls = new Hls({startPosition: 0, maxBufferLength: 40, backBufferLength: 30, maxBufferSize: 120e6});
      hl.on(Hls.Events.ERROR, (_, e) => { if (e.fatal && me.hls === hl) broken(e.type); });
      hl.on(Hls.Events.FRAG_BUFFERED, () => { me.retries = Math.max(0, me.retries - .1); });
      hl.loadSource(d.url); hl.attachMedia(v);
    } else v.src = d.url;
    subtitles(gen);
    v.play().catch(() => { say(""); wake(true); playB.textContent = "Play"; });
  }
  function broken(type) {
    if (++me.retries > 3) { say("Playback stopped. Go back and try again, or pick a lower quality."); wake(true); return; }
    if (type === "mediaError") me.forceConvert = true;      // this browser said it could show the original, but can't
    start(at());
  }
  v.addEventListener("error", () => { if (!me.hls && me.sid && P === me) broken("mediaError"); });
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
  function toggle() { if (v.paused) v.play().catch(() => {}); else v.pause(); wake(); }
  function full() {
    if (document.fullscreenElement) document.exitFullscreen();
    else if (box.requestFullscreen) box.requestFullscreen().catch(() => {});
    else if (v.webkitEnterFullscreen) v.webkitEnterFullscreen();
  }
  function wake(stay) { ui.classList.remove("off"); clearTimeout(me.hide); if (!stay) me.hide = setTimeout(() => { if (!v.paused && !me.dragging && !ui.contains(document.activeElement?.closest("select"))) ui.classList.add("off"); }, 3500); }
  function save() { if (me.dur && me.started && me.seekTo == null) return api("progress/" + file.id, {pos: at(), dur: me.dur, sid: me.sid}).catch(() => {}); }
  async function leave() { const s = save(); closePlayer(); await s; try { await load(); } catch { return; } if (!P) route(); }
  Object.assign(me, {save, leave, toggle, jump, full});
  subS.onchange = () => { me.sub = subS.value; subtitles(me.gen); };
  audS.onchange = () => start(at()); qS.onchange = () => { me.level = null; me.pace = new Pace(); start(at()); };
  function quality() {                  // Automatic: is this the right size for the connection?
    if (qS.value !== "auto" || !me.sid || me.seekTo != null || v.paused || document.hidden) return;
    const ups = stepsBelow(me.best), i = ups.findIndex(([a]) => a === me.level), up = me.level ? ups[i - 1] || [null, me.need] : null;
    const c = me.pace.tick(performance.now() / 1000, v.readyState < 3, (me.hls?.bandwidthEstimate || 0) / 1000, up && up[1]);
    if (c === "up") me.level = up[0]; else if (c === "down" && stepsBelow(me.size).length) me.level = stepsBelow(me.size)[0][0]; else return;
    start(at()); say(c === "up" ? "Back to a better picture…" : `Slower connection, changing to ${me.level}p…`);
  }
  vol.oninput = () => { v.volume = +vol.value; localStorage.vol = vol.value; };
  seek.oninput = () => { me.dragging = true; now.textContent = clock(seek.value); peek(+seek.value); };
  seek.onchange = () => { me.dragging = false; peek(null); go(+seek.value); wake(); };
  v.ontimeupdate = () => { const left = me.dur - at(); soon.hidden = !(nextItem && !me.declined && !nap.end && me.sid && me.dur > 180 && (left <= 20 || me.credits && at() >= me.credits[0])); if (!soon.hidden) soonB.textContent = left > 20 ? "Play now" : `Play now (${Math.max(1, Math.ceil(left))})`;
    const t = at(); skipB.hidden = !(me.intro && me.sid && t >= me.intro[0] && t < me.intro[1] - 2);
    if (me.dragging || target != null || me.seekTo != null) return; now.textContent = clock(at()); seek.value = at(); };
  v.onplaying = () => { say(""); playB.textContent = "Pause"; wake(); };
  v.onwaiting = () => { if (me.sid) say("Loading…"); };
  v.onpause = () => { playB.textContent = "Play"; wake(true); if (me.sid) save(); };
  v.onended = async () => { if (me.sid && at() > me.dur - 15) { await api("progress/" + file.id, {pos: me.dur, dur: me.dur, sid: me.sid}).catch(() => {}); if (P !== me) return; const stop = nap.end; if (stop) nap.off(); nextItem && !me.declined && !stop ? goNext() : leave(); } };
  v.onclick = () => { if (ui.classList.contains("off")) wake(); else toggle(); };
  box.onmousemove = () => wake();
  me.beat = setInterval(save, 10000); me.watch = setInterval(() => { if (nap.due()) { nap.off(); leave(); toast("Sleep timer: stopped, and your place is saved."); return; } quality(); }, 500);
  start(pos || 0);
}
function closePlayer(stayFull) {
  if (!P) return;
  const p = P; P = null; p.gen++; clearInterval(p.beat); clearInterval(p.watch); clearTimeout(p.hide);
  if (p.hls) p.hls.destroy();
  p.v.pause(); p.v.removeAttribute("src"); p.v.load();
  if (p.sid) stopping = fetch("/api/stop/" + p.sid, {method: "POST", keepalive: true}).catch(() => {});
  if (document.fullscreenElement && !stayFull) document.exitFullscreen().catch(() => {});
  box.hidden = true; box.classList.remove("mini"); box.removeAttribute("style"); box.replaceChildren(); document.body.style.overflow = "";
}
addEventListener("pagehide", () => { if (P?.sid) navigator.sendBeacon("/api/stop/" + P.sid); });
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
  return live.list.filter(c => (live.q || !live.group || (live.group === "*" ? c.fav : c.group === live.group)) &&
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
  const playB = h("button", {onclick: () => toggle()}, "Pause"), liveB = h("button", {onclick: () => edge()}, "Go to live");
  const recB = h("button", {onclick: async () => { recB.disabled = true; try { await api("recordings", {channel: ch.id, start: ch.now.start}); ch.now.rec = true; toast(`Recording ${ch.now.title} until ${hm(ch.now.stop)}.`); } catch (e) { toast(e.message); } title(); }}, "Record");
  const qS = h("select", {"aria-label": "Quality"}, [["auto", "Automatic"], ["1080", "1080p"], ["720", "720p"], ["480", "480p"]].filter(([a]) => a === "auto" || !LIB.most || +a <= LIB.most).map(([a, b]) => h("option", {value: a, selected: a === keep.quality}, b)));
  const audS = h("select", {"aria-label": "Sound"}), audL = h("label", {hidden: true}, h("span", {}, "Sound"), audS);
  const vol = h("input.vol", {type: "range", min: 0, max: 1, step: .05, value: localStorage.vol || 1, "aria-label": "Volume"});
  const ui = h("div.ui", {}, h("div.head", {}, h("button", {onclick: () => leave()}, "‹ Back"), h("div", {}, name, on)),
    h("div.foot", {}, h("div.ctl", {}, playB, recB, h("button", {onclick: () => zap(-1)}, "Channel −"), h("button", {onclick: () => zap(1)}, "Channel +"), liveB, vol, info, h("span.gap"),
      audL, h("label", {}, h("span", {}, "Quality"), qS), napPick(false), h("button", {onclick: () => full()}, "Full screen"))));
  const big = h("button.big", {onclick: () => { if (me.sid) { setMini(false); wake(); } else start(); }});
  box.replaceChildren(v, ui, note, big); box.hidden = false; localStorage.lastChannel = ch.id;
  const me = P = {v, live: true, sid: null, hls: null, gen: 0, beat: 0, hide: 0, quality: qS.value, ch, retries: 0, since: 0, level: keep.level || null, pace: new Pace(), audio: null, sound: "", top: 0};
  setMini(!!mini); v.volume = +vol.value;
  const say = t => { note.textContent = t || ""; note.hidden = !t; };
  const title = () => { big.setAttribute("aria-label", `Make ${ch.name} bigger`); recB.hidden = !LIB.record || !ch.now; recB.disabled = !!ch.now?.rec; recB.textContent = ch.now?.rec ? "● Recording" : "Record"; name.textContent = `${ch.num}  ${ch.name}`; on.textContent = ch.now ? `${ch.now.title}  ${hm(ch.now.start)}–${hm(ch.now.stop)}` + (ch.next ? `   Next: ${ch.next.title}` : "") : ""; };
  title();
  async function start(old) {
    const gen = ++me.gen; if (me.hls) { me.hls.destroy(); me.hls = null; } old = old || me.sid; me.sid = null; say("Tuning…");
    let d;
    try { await stopping; d = await api(`live/${ch.id}/play`, {quality: me.level || qS.value, replaces: old || null, audio: me.audio}); }
    catch (e) { if (gen === me.gen && P === me) { say(e.message); wake(true); } return; }
    if (gen !== me.gen || P !== me) { fetch("/api/stop/" + d.sid, {method: "POST"}); return; }
    me.sid = d.sid; me.since = Date.now(); me.pace.began(); sounds(d);
    api(`live/${d.sid}/sound`).then(x => { if (P === me && me.sid === d.sid) sounds(x); }).catch(() => {});
    if (window.Hls && Hls.isSupported()) {
      const hl = me.hls = new Hls({liveSyncDurationCount: 2, maxBufferLength: 20, backBufferLength: 60});
      hl.on(Hls.Events.ERROR, (_, e) => { if (e.fatal && me.hls === hl) again(); });
      hl.loadSource(d.url); hl.attachMedia(v);
    } else v.src = d.url;
    v.play().catch(() => { say(""); wake(true); playB.textContent = "Play"; });
  }
  const describe = () => { info.textContent = [v.videoHeight ? v.videoHeight + "p" + (me.level ? ", slower connection" : "") : "", me.sound].filter(Boolean).join("  ·  "); };
  function sounds(d) {
    me.sound = d.sound; audL.hidden = !d.audios.length;
    audS.replaceChildren(...d.audios.map(a => h("option", {value: a.index, selected: a.index === d.audio}, a.name))); describe();
  }
  function quality() {                  // Automatic, as for films. A channel that stutters by itself isn't the connection's fault.
    if (qS.value !== "auto" || !me.sid || v.paused || document.hidden) return;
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
    if (++me.retries > 3) { say("This channel keeps dropping out. Try another one."); wake(true); if (me.sid) fetch("/api/stop/" + me.sid, {method: "POST"}); me.sid = null; return; }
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
  v.onended = () => again();
  v.addEventListener("error", () => { if (!me.hls && me.sid) again(); });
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
  const inGroup = live.list.filter(c => !live.group || (live.group === "*" ? c.fav : c.group === live.group)), normal = inGroup.filter(c => tvg.all || listed(c)), off = inGroup.filter(c => !listed(c)).length;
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
    none.textContent = live.q ? "No channel or programme matches." : live.group === "*" ? "No favourites yet. Press ☆ next to a channel to add it." : "None of these channels has a guide."; };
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
    playing, h("div.pills", {role: "group", "aria-label": "Channel group"}, pick("", "All channels"), groups.map(g => pick(g, g)), pick("*", "★ Favourites"), off ? h("button.pill", {onclick: () => { tvg.all = !tvg.all; gridPage(); }}, tvg.all ? "Hide channels without a guide" : `Show ${off} without a guide`) : null),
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
  const book = async (p, series) => { try { await api("recordings", {channel: +id, start: p.start, series}); toast(series ? `Every new ${p.title} on ${d.channel.name} will be recorded.` : `${p.title} will be recorded.`); guidePage(id); } catch (e) { toast(e.message); } };
  for (const p of d.programmes) {
    if (day(p.start) !== last) { last = day(p.start); out.push(h("h2", {}, last)); }
    out.push(h("div.slot", {}, h("span.num", {}, hm(p.start)), h("div", {}, h("b", {}, p.title), p.sub ? h("span.sub", {}, "  " + p.sub) : null, p.descr ? h("p", {}, p.descr) : null),
      LIB.record ? h("div.acts", {}, p.rec ? h("span.rec", {}, "● Booked") : h("button", {onclick: () => book(p, false)}, "Record"), h("button.quiet", {onclick: () => book(p, true)}, "Record series")) : null));
  }
  show(h("div.bar", {}, h("h1", {}, `${d.channel.num}  ${d.channel.name}`), h("button.main", {onclick: async () => { await liveLoad().catch(() => {}); const c = live.list.find(x => x.id === +id); if (c) openLive(c); }}, "Watch live")), out.length ? out : h("p.empty", {}, "There's no guide for this channel."));
}
const gb = n => n >= 1e12 ? (n / 1e12).toFixed(1) + " TB" : n >= 1e9 ? (n / 1e9).toFixed(1) + " GB" : Math.round(n / 1e6) + " MB";
let recTimer;
async function recordingsPage() {
  clearTimeout(recTimer);
  let d;
  try { d = await api("recordings"); } catch (e) { if (LIB) show(h("p.empty", {}, e.message)); return; }
  if (location.hash !== "#/recordings" || P) return;
  const act = async (path, msg) => { try { await api(path, {}); toast(msg); setTimeout(recordingsPage, 400); } catch (e) { toast(e.message); } };
  const by = s => d.items.filter(i => i.status === s), line = (r, ...right) => h("li", {}, h("div", {}, h("b", {}, r.title), r.sub ? h("span.sub", {}, "  " + r.sub) : null,
    h("div.sub", {}, `${r.chname}, ${day(r.start)} ${hm(r.start)}–${hm(r.stop)}` + (r.dur ? `, ${Math.round(r.dur / 60)} min, ${gb(r.size)}` : "") + (r.seen ? ", watched" : "") + (LIB.role === "admin" && r.username !== LIB.user ? `, by ${r.username}` : "")),
    r.error ? h("div.sub.warn", {}, r.error) : null), h("div.acts", {}, right));
  const part = (name, rows) => rows.length ? [h("h2", {}, name), h("ul.lines", {}, rows)] : [];
  const play = (r, pos) => { const f = {id: -r.id}, it = {season: 0, ep: 0, files: [f]}; openPlayer({title: r.title, year: r.chname, kind: "film", items: [it]}, it, f, pos); };
  const secs = [part("Recording now", by("recording").map(r => line(r, sure("Stop", "Press again to stop", () => act(`recordings/${r.id}/remove`, "Stopped. What was recorded is being saved."))))),
    part("Recorded", by("done").reverse().map(r => line(r, h("button.main", {onclick: () => play(r, r.pos)}, r.pos ? "Resume " + clock(r.pos) : "Play"), r.pos ? h("button", {onclick: () => play(r, 0)}, "Start again") : null, sure("Delete", "Press again to delete", () => act(`recordings/${r.id}/remove`, "Deleted."))))),
    part("Coming up", by("scheduled").map(r => line(r, h("button.quiet", {onclick: () => act(`recordings/${r.id}/remove`, "Cancelled.")}, "Cancel")))),
    part("Series", d.rules.map(r => h("li", {}, h("div", {}, h("b", {}, r.title), h("div.sub", {}, r.chname)), sure("Stop recording series", "Press again to stop it", () => act(`rules/${r.id}/remove`, "That series won't be recorded any more."))))),
    part("Didn't work", by("failed").reverse().map(r => line(r, h("button.quiet", {onclick: () => act(`recordings/${r.id}/remove`, "Removed.")}, "Remove"))))].flat();
  show(h("div.bar", {}, h("h1", {}, "Recordings"), h("span.mut", {}, gb(d.free) + " free")), secs.length ? secs : h("p.empty", {}, "Nothing recorded yet. Press Record while watching a channel, or pick a later programme in Live TV."));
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
  return [h("h2", {}, "Put it on your home screen"), installer ? h("button", {onclick: async () => { const i = installer; installer = null; await i.prompt(); accountPage(); }}, "Install the app") :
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
function accountPage(code) {
  const cur = secret("current-password"), p = secret("new-password"), p2 = secret("new-password");
  show(...picturePart(), h("button", {onclick: signOut}, "Sign out"),
    ...languagesPart(), ...menuPart(), tvPart(code), phoneHelp(), h("h2", {}, "Change password"), form([h("input", {type: "text", autocomplete: "username", value: LIB.user, hidden: true}), field("Current password", cur), field("New password (10 or more characters)", p), field("New password again", p2)], "Change password", async () => {
      if (p.value !== p2.value) throw new Error("The two new passwords don't match.");
      await api("account/password", {current: cur.value, new: p.value}); cur.value = p.value = p2.value = ""; toast("Password changed. Your other devices and TVs have been signed out."); accountPage();
    }),
    h("h2", {}, "Film and TV information"), h("a.credit", {href: "https://www.themoviedb.org/", target: "_blank", rel: "noopener noreferrer"}, h("img", {src: "/static/tmdb.svg", alt: "TMDB", height: 20})), h("p.mut", {}, "This product uses the TMDB API but is not endorsed or certified by TMDB."));
}
// the side menu in this person's own order, without what they've hidden
const MENUNAMES = {home: "Home", discover: "Discover", calendar: "Calendar", watchlist: "Watchlist", films: "Films", shows: "TV Shows", sports: "Sports", live: "Live TV", recordings: "Recordings"};
// Sports: Sportarr's leagues, each like a show, with the newest events first
function sportsPage() {
  const all = LIB.titles.filter(t => t.sport).sort((a, b) => (b.newest || 0) - (a.newest || 0));
  show(h("div.bar", {}, h("h1", {}, "Sports")), all.length ? h("div.grid", {}, all.map(t => tile(t))) : h("p.empty", {}, "No sport here yet. Sportarr puts what it gets in the sports folder."));
}
function sideMenu() {
  const nav = $("#top nav"), m = LIB.menu; if (!nav || !m) return;
  for (const k of m.order) { const a = nav.querySelector(`[data-m="${k}"]`); if (a) { nav.append(a); a.classList.toggle("off", m.hidden.includes(k)); } }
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
const SETTINGS = {dashboard: ["Dashboard", setDashboard], libraries: ["Libraries", setLibraries], live: ["Live TV & DVR", setLive], transcoding: ["Transcoding", setConvert], languages: ["Languages", setLanguages], users: ["User accounts", setUsers], shares: ["Shares", setShares], plex: ["From Plex", setPlex], network: ["Network", setNetwork], backups: ["Backups", setBackups]};
let setTimer;
async function settingsPage(tab, quiet, opened) {
  clearTimeout(setTimer);
  if (!SETTINGS[tab]) tab = "dashboard";
  const at = location.hash, here = () => location.hash === at && LIB && !P;
  const again = name => here() && settingsPage(tab, true, name);
  const act = async (path, body, msg) => { try { await api(path, body); if (msg) toast(msg); } catch (e) { toast(e.message); } again(); };
  let body;
  try { body = await SETTINGS[tab][1]({act, again, opened}); } catch (e) { if (!here()) return; body = [h("p.empty", {}, e.message)]; }
  if (!here()) return;
  const old = $(".setbody"), kids = body.flat(3).filter(Boolean);
  if (quiet && old) old.replaceChildren(...kids);
  else show(h("div.settings", {}, h("div", {}, h("h1", {}, "Settings"), h("nav.setnav", {"aria-label": "Settings"}, Object.entries(SETTINGS).map(([k, [n]]) => h("a", {href: "#/settings/" + k, "aria-current": k === tab ? "page" : null}, n)))), h("div.setbody", {}, kids)));
  if (!quiet) { const n = $(".setnav"), a = n.querySelector("[aria-current]"); n.scrollLeft = a.offsetLeft - n.offsetLeft - (n.clientWidth - a.offsetWidth) / 2; }
  if (tab === "dashboard") { const next = () => { if (!here()) return; if (document.hidden || document.querySelector(".setbody [data-sure]") || $(".setbody")?.contains(document.activeElement)) setTimer = setTimeout(next, 5000); else again(); }; setTimer = setTimeout(next, 5000); }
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
      stat("NAS processor", `${d.load}%`, "Everything on the NAS", d.load), d.live ? stat("Live TV", plural(d.live.channels, "channel"), d.live.last ? "Guide updated " + ago(d.live.last) : "Getting the guide…") : null,
      stat("Recordings", (d.recordings.done || 0).toLocaleString(), d.next ? `Next: ${d.next.title}, ${day(d.next.start)} ${hm(d.next.start)}` : "Nothing booked"),
      stat("Last backup", d.backup ? ago(d.backup.made) : "None yet", d.backup ? small(d.backup.size) : null)),
    h("h2", {}, "Recent problems"), d.problems.length ? h("ul.lines", {}, d.problems.map(p => h("li", {}, h("div", {}, h("span", {class: p.bad ? "warn" : ""}, p.what), h("div.sub", {}, ago(p.at)))))) : h("p.mut", {}, "None since Tellynest started " + ago(d.started) + "."),
    h("p.sub", {}, "Tellynest " + d.version)];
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
    h("label.check", {}, pics, " Make them"), h("p.mut", {}, `${w.done.toLocaleString()} of ${w.all.toLocaleString()} videos done.` + (w.doing ? ` Working on ${w.doing}.` : ""))];
}
const choose = (list, v) => h("select", {}, list.map(([k, n]) => h("option", {value: k, selected: k === v}, n)));
async function setLive({again}) {
  const d = await api("settings/live"), addr = h("input", {type: "password", autocomplete: "off", required: true, placeholder: "http://…/o/…/playlist.m3u"});
  const tuner = form([field(d.address ? "New Tunerkit address" : "Tunerkit address", addr)], d.address ? "Change address" : "Connect", async () => { await api("settings/tunerkit", {address: addr.value}); await load(); toast("Connected."); again(); });
  const intro = h("p.mut", {}, "In Tunerkit, copy your output's M3U link and paste it here. It's private, so it's never shown again.");
  if (!d.address) return [h("h2", {}, "Connect Live TV"), intro, tuner];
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
  const warn = h("p.warn", {"aria-live": "polite"}); let agreed = r.keep; keep.onchange = () => { agreed = r.keep; warn.textContent = ""; };
  const dvr = form([field("Start recording early by", early), field("Keep recording late by", late), field("Keep recordings for", keep), field("IPTV streams you can use at once", streams), h("p.sub", {}, "Set this to what your IPTV subscription allows. Watching and recording both count."), warn], "Save", async () => {
    const k = +keep.value;
    if (k && k !== agreed) { const old = (await api("recordings")).items.filter(i => i.status === "done" && i.stop < Date.now() / 1000 - k * 86400).length; agreed = k;
      warn.textContent = `Recordings will be deleted for good after ${keep.selectedOptions[0].text.toLowerCase()}, watched or not.${old ? ` That's ${plural(old, "recording")} right away.` : ""} Press Save again to agree.`; return; }
    await api("settings", {dvr: {early: +early.value, late: +late.value, keep: k}, streams: +streams.value}); toast("Saved."); again(); });
  return [h("h2", {}, "Channels and guide"), h("p.mut", {}, d.last ? `Updated ${ago(d.last)}. It updates by itself every hour.` : "Not updated yet."), d.error ? h("p.warn", {}, d.error) : null, update,
    h("h2", {}, "Choose channels"), h("p.mut", {}, "Untick the ones you don't want. They disappear for everyone, on every device. Anything already set to record on them still records."), find, total, chans,
    d.records ? [h("h2", {}, "Recording"), dvr] : null, h("h2", {}, "Tunerkit"), h("p.mut", {}, "Connected to " + d.address), intro, tuner, h("p.sub", {}, "If you switch to a different Tunerkit, check your booked recordings afterwards.")];
}
async function setConvert({again}) {
  const d = await api("settings"), c = d.convert;
  const quality = choose([[0, "Original, up to 4K"], [1080, "1080p"], [720, "720p"], [480, "480p"]], c.quality), most = choose([1, 2, 3, 4].map(n => [n, n]), c.most), engine = choose([["auto", d.gpu ? `Graphics card (${d.gpu.replace("NVIDIA GeForce ", "")})` : "Graphics card, if there is one"], ["cpu", "Processor only"]], c.engine);
  return [h("h2", {}, "Transcoding"), h("p.mut", {}, "Films and shows play as they are when a device can show them. When it can't, Tellynest converts them as you watch. Live TV is always converted."),
    form([field("Highest quality", quality), h("p.sub", {}, "Anything bigger is converted down to this, which is more work for the NAS."), field("Films and shows converted at once", most), field("Convert with", engine), h("p.sub", {}, "If the graphics card can't manage a file, the processor does it. Processor only is much slower, and 4K films may stutter.")], "Save", async () => {
      await api("settings", {convert: {quality: +quality.value, most: +most.value, engine: engine.value}}); await load(); toast("Saved. It's used from the next thing you play."); again(); })];
}
async function setLanguages() { return [languagesPart(), h("p.mut", {}, "Everyone picks their own on their Account page.")]; }
async function setNetwork({again}) {
  const d = await api("settings/network"), url = h("input", {value: d.url, placeholder: d.usual || location.origin, autocapitalize: "none", spellcheck: "false", inputmode: "url"}), out = h("ul.lines", {"aria-live": "polite"}), use = d.url || d.usual;
  const row = (name, ok, why) => h("li", {}, h("div", {}, h("b", {}, name), why ? h("div.sub", {}, why) : null), h("span", {class: ok ? "good" : "warn"}, ok ? "Working" : "Not working"));
  // a picture may come from another address, so it shows whether this device can really open it
  const opens = u => new Promise(done => { const i = new Image(), t = setTimeout(() => done(false), 8000); i.onload = () => { clearTimeout(t); done(true); }; i.onerror = () => { clearTimeout(t); done(false); }; i.src = `${u}/static/icon-180.png?test=${Date.now()}`; });
  const test = h("button", {onclick: async () => { test.disabled = true; test.textContent = "Testing…"; out.replaceChildren();
    try { const [a, l] = await Promise.all([use ? opens(use) : null, api("settings/test", {})]); out.replaceChildren(...(use ? [row(use.replace(/^https?:\/\//, ""), a, a ? "This device can open it" : "This device can't open it")] : []), ...l.map(x => row(x.name, x.ok))); } catch (e) { toast(e.message); }
    test.disabled = false; test.textContent = "Test connections"; }}, "Test connections");
  return [h("h2", {}, "Network"), h("ul.lines", {}, h("li", {}, h("div", {}, h("b", {}, "Who can connect"), h("div.sub", {}, "Only devices on your home network. This is set on the NAS, so it can't be changed here."))), h("li", {}, h("div", {}, h("b", {}, "This device"), h("div.sub", {}, `${d.you}, using ${location.origin}`)))),
    h("h2", {}, "Address"), h("p.mut", {}, "Used in invite links and in the steps for phones. Changing it here doesn't set the address up, so test it afterwards."),
    form([field("Address", url), d.usual ? h("p.sub", {}, `Leave it empty to use ${d.usual}`) : null].filter(Boolean), "Save", async () => { await api("settings", {network: {url: url.value}}); await load(); toast("Saved."); again(); }),
    h("h2", {}, "Connection test"), test, out];
}
async function setUsers({act, again, opened}) {
  const [d, dev] = await Promise.all([api("people"), api("devices")]);
  const person = p => {
    const self = p.username === LIB.user, pw = h("input", {type: "text", autocomplete: "off", minlength: 10, required: true, placeholder: "10 or more characters"}), where = "people/" + encodeURIComponent(p.username);
    const many = h("select", {}, [1, 2, 3, 4, 5, 6].map(i => h("option", {value: i, selected: i === p.streams}, i)));
    const role = h("select", {}, [["viewer", "Viewer"], ["admin", "Admin: everything, and these settings"]].map(([v, n]) => h("option", {value: v, selected: v === p.role}, n)));
    return h("details.person", {open: p.username === opened}, h("summary", {}, h("b", {}, p.username), h("span.sub", {}, (p.role === "admin" ? "Admin" : "Viewer") + (self ? ", you" : ""))),
      h("div.cols", {}, form([field("Type of account", role), p.role === "admin" ? field("Screens at once", many) : null], "Save", async () => { await api(where, {role: role.value, libs: p.libs, live: p.live, record: p.record, streams: p.role === "admin" ? +many.value : p.streams}); toast("Saved."); again(); }),
        self ? h("p.mut", {}, "To change your own password, use the Account page.") : h("div", {}, form([field("New password for " + p.username, pw)], "Set password", async () => { await api(where + "/password", {password: pw.value}); toast("Password set. They need to sign in again."); again(); }),
          sure("Delete account", "Press again to delete " + p.username, () => act(where + "/delete", {}, p.username + " was deleted."))))); };
  return [h("h2", {}, "Accounts"), d.people.map(person), h("p.mut", {}, "To add someone, or choose what they can watch, go to ", h("a.link", {href: "#/settings/shares"}, "Shares"), "."),
    h("h2", {}, "Signed-in devices"), h("ul.lines", {}, dev.map(x => h("li", {}, h("div", {}, h("b", {}, x.name), h("div.sub", {}, `${x.user}, last used ${ago(x.used)}`)), x.this ? h("span.mut", {}, "This one") : sure("Sign out", "Press again to sign it out", () => act(`devices/${x.id}/remove`, {}, x.name + " was signed out.")))))];
}
async function setShares({act, again, opened}) {
  const d = await api("people");
  const person = p => { if (p.role === "admin") return h("div.person.flat", {}, h("b", {}, p.username), h("span.sub", {}, "Admin: can watch and record everything"));
    const [els, read] = accessFields(p); return h("details.person", {open: p.username === opened}, h("summary", {}, h("b", {}, p.username), h("span.sub", {}, `${access(p)}, ${plural(p.streams, "screen")}`)),
      h("div.cols", {}, form(els, "Save", async () => { await api("people/" + encodeURIComponent(p.username), {role: p.role, ...read()}); toast("Saved."); again(); }))); };
  const waiting = h("div");
  const pending = l => waiting.replaceChildren(...(l.length ? [h("h2", {}, "Invites not used yet"), h("ul.lines", {}, l.map(i => h("li", {}, h("div", {}, h("b", {}, i.note || "No name"), h("div.sub", {}, `${access(i)}. Ends ${new Date(i.expires * 1000).toLocaleDateString([], {day: "numeric", month: "long"})}`)), h("button.quiet", {onclick: () => act(`invites/${i.id}/delete`, {}, "Invite cancelled.")}, "Cancel"))))] : []));
  const inviteForm = inviteBox({}, async () => pending((await api("people")).invites));
  pending(d.invites);
  return [h("h2", {}, "Who can watch what"), d.people.map(person), waiting, h("h2", {}, "Invite someone"), inviteForm];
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
  const d = await api("settings/plex"), intro = h("p.mut", {}, "Bring over what people have watched in Plex, and where they stopped. Plex isn't changed, and anything already watched here stays as it is. Passwords can't come over, so new people choose their own.");
  if (!d.people) return [h("h2", {}, "Bring over from Plex"), intro, h("p.empty", {}, "Plex's data isn't connected to Tellynest.")];
  return [h("h2", {}, "Bring over from Plex"), intro, d.people.length ? null : h("p.empty", {}, "Nobody in Plex has watched anything that's in your library."), d.people.map(p => {
    const to = h("select", {"aria-label": "Account for " + p.name}, h("option", {value: ""}, "Choose an account…"), d.accounts.map(a => h("option", {value: a}, a))), b = h("button.main", {disabled: true}, "Bring over");
    to.onchange = () => { b.disabled = !to.value; };
    b.onclick = async () => { b.disabled = true; b.textContent = "Working…"; try { const r = await api("settings/plex", {username: to.value, plex_user: p.id}); toast(r.added ? `${r.added.toLocaleString()} added to ${to.value}.` : `${to.value} already has all of it.`); await load(); } catch (e) { toast(e.message); } again(); };
    return h("details.person", {}, h("summary", {}, h("b", {}, p.name), h("span.sub", {}, `${p.watched.toLocaleString()} watched, ${p.part.toLocaleString()} part way` + (d.invited.includes(p.id) ? ", invite waiting" : ""))),
      h("h3", {}, "They have an account here"), h("div.copy", {}, to, b), h("h3", {}, "They're new"), h("p.mut", {}, "Their history is added when they use the link."), inviteBox({name: p.name, plex: p.id}));
  }), h("p.sub", {}, `From Plex, ${day(d.made)} ${hm(d.made)}.`)];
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
  closePlayer(); meMenu(false); noCardMenu();
  if (!LIB) return;
  const [, a, b, c, d] = location.hash.split("/");
  document.querySelectorAll("#top nav a,#setlink").forEach(n => n.classList.toggle("on", n.hash === "#/" + (a || "")));
  if (a !== "search") $("#search").value = "";
  if (a === "films") section("film", b, c); else if (a === "shows") section("show", b, c); else if (a === "live" && LIB.live) { live.q = ""; gridPage(); } else if (a === "tvguide") return location.replace("#/live"); else if (a === "guide" && LIB.live) guidePage(b); else if (a === "recordings" && LIB.record) recordingsPage(); else if (a === "watchlist") watchlistPage(); else if (a === "account") accountPage(); else if (a === "tv") accountPage(b); else if (a === "settings" && LIB.role === "admin") settingsPage(b); else if (a === "people") return location.replace("#/settings/users");
  else if (a === "title") titlePage(b, c, d);
  else if (a === "discover") b ? discoverPage(decodeURIComponent(b)) : discoverHome();
  else if (a === "calendar") calendarPage();
  else if (a === "sports") sportsPage();
  else if (a === "soon") soonPage(b); else if (a === "person" && b) personPage(b);
  else if (a === "search" && b) search(decodeURIComponent(b)); else home();
}
addEventListener("hashchange", () => { if (location.hash.startsWith("#/invite/")) return invitePage(location.hash.slice(9)); route(); scrollTo(0, 0); });
$("#search").oninput = e => { const q = e.target.value.trim(); history.replaceState(null, "", q ? "#/search/" + encodeURIComponent(q) : "#/"); route(); };
if (location.hash.startsWith("#/invite/")) invitePage(location.hash.slice(9)); else load().then(route).catch(() => { if (!LIB) loginPage(); });
