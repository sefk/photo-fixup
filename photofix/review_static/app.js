"use strict";
// All text from findings is inserted with textContent, never innerHTML.
const $ = (id) => document.getElementById(id);
const st = { issue: "", page: 1, data: null, sel: 0, detail: null };

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined) e.setAttribute(k, v);
  }
  for (const k of kids.flat()) {
    if (k === null || k === undefined) continue;
    e.append(k.nodeType ? k : document.createTextNode(String(k)));
  }
  return e;
}

function filter() {
  const f = {};
  const put = (k, v) => { if (v !== "" && v !== null) f[k] = v; };
  put("issue", st.issue);
  put("category", $("f-category").value);
  put("min_conf", $("f-min").value);
  put("max_conf", $("f-max").value);
  put("state", $("f-state").value);
  put("group", $("f-group").value.trim());
  put("q", $("f-q").value.trim());
  return f;
}

function qs(f, extra) {
  return new URLSearchParams({ ...f, ...(extra || {}) }).toString();
}

async function api(url, opts) {
  const r = await fetch(url, opts);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

// ---- formatting
const fmtLoc = (lat, lon) =>
  lat === null || lat === undefined || lon === null || lon === undefined
    ? "none" : `${Number(lat).toFixed(5)}, ${Number(lon).toFixed(5)}`;
const fmtDate = (d) => d || "none";

function changeRows(f) {
  const rows = [];
  const cur = f.current || {};
  const prop = f.proposed;
  const showDate = prop ? "date" in prop : f.category === "date";
  const showLoc = prop ? ("lat" in prop || "lon" in prop) : f.category === "location";
  if (showDate) {
    rows.push(["date", fmtDate(cur.date), prop ? fmtDate(prop.date) : null]);
  }
  if (showLoc) {
    rows.push(["location", fmtLoc(cur.lat, cur.lon),
      prop ? fmtLoc("lat" in prop ? prop.lat : cur.lat,
                    "lon" in prop ? prop.lon : cur.lon) : null]);
  }
  return rows;
}

function changeView(f) {
  const rows = changeRows(f);
  const out = rows.map(([name, a, b]) => el("div", { class: "vals" },
    `${name}: `, a, b === null ? null : [el("span", { class: "arrow" }, " → "), b]));
  if (!f.proposed) out.push(el("div", { class: "nofix" }, "no fix proposed"));
  return out;
}

// ---- list
async function load(keepId) {
  const f = filter();
  const d = await api("/api/findings?" + qs(f, { page: st.page }));
  st.data = d;
  st.page = d.page;
  if (keepId) {
    const i = d.items.findIndex((x) => x.id === keepId);
    if (i >= 0) st.sel = i;
  }
  st.sel = Math.min(st.sel, Math.max(0, d.items.length - 1));
  render();
  showDetail();
}

function render() {
  const d = st.data;
  $("totals").textContent = `${d.total} matching of ${d.all_total} findings`;
  const cat = $("f-category");
  if (cat.options.length === 1) {
    for (const c of d.categories) cat.append(el("option", { value: c }, c));
  }
  const ul = $("issues");
  ul.replaceChildren();
  const all = Object.values(d.counts).reduce((a, b) => a + b, 0);
  const mk = (issue, label, n) => el("li", {
    class: st.issue === issue ? "active" : "",
    onclick: () => { st.issue = issue; st.page = 1; st.sel = 0; load(); },
  }, el("span", {}, label), el("span", {}, n));
  ul.append(mk("", "all issues", all));
  for (const k of Object.keys(d.counts).sort()) ul.append(mk(k, k, d.counts[k]));
  $("bulk-info").textContent =
    `${d.total} findings match. Undecided ${d.states.undecided}, approved ` +
    `${d.states.approved}, rejected ${d.states.rejected} (under the other filters).`;
  const disabled = d.total === 0;
  $("bulk-approve").disabled = disabled;
  $("bulk-reject").disabled = disabled;

  for (const id of ["pager", "pager2"]) {
    $(id).replaceChildren(
      el("button", { onclick: () => go(st.page - 1), disabled: st.page <= 1 ? "" : null }, "prev"),
      `page ${d.page} of ${d.pages}`,
      el("button", { onclick: () => go(st.page + 1), disabled: st.page >= d.pages ? "" : null }, "next"));
  }
  const list = $("list");
  list.replaceChildren();
  if (!d.items.length) list.append(el("p", { class: "muted" }, "No findings match."));
  d.items.forEach((f, i) => list.append(card(f, i)));
}

function go(p) { st.page = p; st.sel = 0; load(); }

function card(f, i) {
  const btn = (dec, label) => el("button", {
    class: `${dec === "approved" ? "approve" : "reject"} ${f.state === dec ? "on" : ""}`,
    onclick: (e) => { e.stopPropagation(); st.sel = i; decide([f.id], dec); },
  }, label);
  return el("div", {
    class: `card ${f.state} ${i === st.sel ? "sel" : ""}`, id: "c-" + i,
    onclick: () => { st.sel = i; render(); showDetail(); },
  },
    el("img", { src: "/thumb/" + encodeURIComponent(f.id), loading: "lazy", alt: "" }),
    el("div", {},
      el("div", { class: "name" }, f.path.split("/").pop()),
      el("div", {},
        el("span", { class: "badge" }, f.issue),
        el("span", { class: "badge conf" }, f.confidence.toFixed(2)),
        el("span", { class: "badge" }, f.state),
        f.group ? el("span", { class: "badge" }, "group " + f.group) : null),
      changeView(f),
      el("div", { class: "evidence" }, f.evidence)),
    el("div", { class: "actions" }, btn("approved", "Approve"), btn("rejected", "Reject")));
}

async function decide(ids, decision) {
  const id = st.data.items[st.sel] && st.data.items[st.sel].id;
  await api("/api/decide", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, decision }),
  });
  await load(ids.length === 1 ? null : id);
  // single decision: stay at same index (list shrinks when filtered to
  // undecided) or step forward when the item stays in the list.
  if (ids.length === 1 && st.data.items[st.sel] && st.data.items[st.sel].id === id) {
    if (st.sel < st.data.items.length - 1) st.sel++;
    render(); showDetail();
  }
}

// ---- bulk
function askConfirm(text) {
  return new Promise((res) => {
    $("confirm-text").textContent = text;
    const dlg = $("confirm");
    const done = (v) => { dlg.close(); res(v); };
    $("confirm-yes").onclick = () => done(true);
    $("confirm-no").onclick = () => done(false);
    dlg.showModal();
  });
}

async function bulk(filt, decision, count, what) {
  if (!count) return;
  const ok = await askConfirm(`${decision === "approved" ? "Approve" : "Reject"} ` +
    `${count} finding${count === 1 ? "" : "s"} ${what}? This records a decision for each.`);
  if (!ok) return;
  try {
    await api("/api/decide", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filter: filt, decision, expect_count: count }),
    });
  } catch (e) { alert(e.message); }
  st.page = 1; st.sel = 0;
  await load();
}

// ---- detail
async function showDetail() {
  const box = $("detail");
  const f = st.data.items[st.sel];
  if (!f) { box.replaceChildren(el("p", { class: "muted" }, "Select a finding.")); return; }
  let d;
  try { d = await api("/api/finding/" + encodeURIComponent(f.id)); }
  catch (e) { box.replaceChildren(el("p", {}, e.message)); return; }
  if (st.data.items[st.sel] !== f) return;  // moved on while loading
  const cur = d.current || {};
  const rows = [
    ["id", d.id], ["asset", d.asset_id], ["path", d.path],
    ["issue", `${d.issue} (${d.category})`], ["confidence", d.confidence.toFixed(2)],
    ["decision", d.state + (d.decided_at ? ` at ${d.decided_at}` : "")],
    ["group", d.group || "none"],
    ["date now", fmtDate(cur.date)],
    ["location now", fmtLoc(cur.lat, cur.lon)],
  ];
  if (cur.lat !== null && cur.lat !== undefined && cur.lon !== null && cur.lon !== undefined) {
    rows.push(["geo link", `geo:${cur.lat},${cur.lon}`]);
  }
  if (d.proposed) {
    for (const [k, v] of Object.entries(d.proposed)) rows.push(["proposed " + k, v === null ? "none" : String(v)]);
  } else rows.push(["proposed", "no fix proposed"]);
  rows.push(["evidence", d.evidence]);
  const dl = el("dl", {}, rows.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));
  const strip = el("div", { class: "strip" }, d.neighbours.items.map((n) =>
    el("div", { class: "n" + (n.current ? " cur" : "") },
      el("img", { src: "/thumb/" + encodeURIComponent(n.finding_id || n.asset_id), loading: "lazy", alt: "" }),
      el("div", {}, n.filename || n.asset_id),
      el("div", {}, fmtDate(n.date)),
      el("div", {}, fmtLoc(n.lat, n.lon)),
      n.camera ? el("div", {}, n.camera) : null)));
  const heading = { assets: "Neighbouring photos (by date)", group: "Other findings in this group", none: "No neighbours available" }[d.neighbours.source];
  box.replaceChildren(
    el("img", { class: "big", src: "/thumb/" + encodeURIComponent(d.id), alt: "" }),
    el("div", { class: "row" },
      el("button", { class: "approve" + (d.state === "approved" ? " on" : ""), onclick: () => decide([d.id], "approved") }, "Approve (a)"),
      el("button", { class: "reject" + (d.state === "rejected" ? " on" : ""), onclick: () => decide([d.id], "rejected") }, "Reject (r)")),
    dl,
    d.group ? el("div", { class: "row" },
      el("button", { class: "approve", onclick: () => bulk({ group: d.group }, "approved", d.group_size, `in group ${d.group}`) }, `Approve all in group (${d.group_size})`),
      el("button", { class: "reject", onclick: () => bulk({ group: d.group }, "rejected", d.group_size, `in group ${d.group}`) }, `Reject all in group (${d.group_size})`)) : null,
    el("h2", {}, heading), strip);
}

// ---- wiring
function refilter() { st.page = 1; st.sel = 0; load(); }
for (const id of ["f-category", "f-state", "f-min", "f-max", "f-group", "f-q"]) {
  $(id).addEventListener(id === "f-q" || id === "f-group" ? "input" : "change", () => {
    clearTimeout(refilter.t); refilter.t = setTimeout(refilter, 200);
  });
}
$("f-band").addEventListener("change", (e) => {
  const [lo, hi] = e.target.value ? e.target.value.split(",") : ["", ""];
  $("f-min").value = lo; $("f-max").value = hi; refilter();
});
$("bulk-approve").onclick = () => bulk(filter(), "approved", st.data.total, "matching the current filter");
$("bulk-reject").onclick = () => bulk(filter(), "rejected", st.data.total, "matching the current filter");

document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, select, textarea") || e.metaKey || e.ctrlKey || e.altKey) return;
  if ($("confirm").open) return;
  const n = st.data ? st.data.items.length : 0;
  if (!n) return;
  if (e.key === "j" && st.sel < n - 1) { st.sel++; }
  else if (e.key === "k" && st.sel > 0) { st.sel--; }
  else if (e.key === "a" || e.key === "r") {
    decide([st.data.items[st.sel].id], e.key === "a" ? "approved" : "rejected");
    return;
  } else return;
  render(); showDetail();
  const c = $("c-" + st.sel); if (c) c.scrollIntoView({ block: "nearest" });
});

load().catch((e) => { $("list").textContent = "Failed to load: " + e.message; });
