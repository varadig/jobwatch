// CV profile: a form over the same object as the JSON editor (unknown fields stay as they are), and the import with
// a review step: the PDF / text is read in the background, and only the ticked changes are taken over.
(function () {
var area = document.querySelector('textarea[name="profile"]'), box = document.getElementById("profile_form");
var note = document.getElementById("import_note"), review = document.getElementById("import_review");
var saved = document.getElementById("profile_state");
if (!area || !box) return;
var data = null, dirty = false, seq = 0;
var LABEL = {name: T("Név"), headline: T("Címsor"), contact: T("Elérhetőség"), summary: T("Összefoglaló"), objective: T("Cél"), languages: T("Nyelvek"),
  skills: T("Készségek"), experience: T("Tapasztalat")};

function parse() {
  try { var d = JSON.parse(area.value); return d && typeof d === "object" && !Array.isArray(d) ? d : null; } catch (x) { return null; }
}
function changed() {
  area.value = JSON.stringify(data, null, 2);
  dirty = true;
  saved.textContent = T("Mentetlen változások.");
}
function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; }
function field(parent, label, value, set, opt) {
  opt = opt || {};
  var wrap = el("div", "field" + (opt.wide ? " wide" : "")), lab = el("label", "", label);
  var input = el(opt.rows ? "textarea" : "input", opt.rows ? "textarea" : "input");
  input.id = "pf" + (++seq); lab.htmlFor = input.id;
  if (opt.rows) input.rows = opt.rows; else input.type = opt.type || "text";
  input.value = value == null ? "" : value;
  input.addEventListener("input", function () { set(input.value); changed(); });
  wrap.append(lab, input); parent.append(wrap);
}
function text(parent, obj, key, label, opt) { field(parent, label, obj[key], function (v) { obj[key] = v; }, opt); }
function lines(parent, obj, key, label) {
  field(parent, label + T(" (soronként egy)"), (obj[key] || []).join("\n"), function (v) {
    obj[key] = v.split("\n").map(function (s) { return s.trim(); }).filter(Boolean);
  }, {rows: 4, wide: true});
}
function list(key, title, blank, draw) {
  var sec = el("div", "col");
  sec.append(el("h3", "", title));
  (Array.isArray(data[key]) ? data[key] : []).forEach(function (item, i) {
    var card = el("div", "sub-card"), grid = el("div", "form"), remove = el("button", "btn btn-danger", T("Eltávolítás"));
    remove.type = "button";
    remove.setAttribute("aria-label", title + T(" eltávolítása: ") + (i + 1) + ".");
    remove.onclick = function () {
      window.jwConfirm(T("Eltávolítod ezt a bejegyzést? (") + title + " " + (i + 1) + ".)", "", T("Eltávolítás"), function () {
        data[key].splice(i, 1); changed(); render();
      }, true);
    };
    draw(grid, item); card.append(grid, remove); sec.append(card);
  });
  var add = el("button", "btn", "＋ " + title + T(" hozzáadása"));
  add.type = "button";
  add.onclick = function () { if (!Array.isArray(data[key])) data[key] = []; data[key].push(blank()); changed(); render(); };
  sec.append(add); box.append(sec);
}
function render() {
  data = parse();
  box.textContent = "";
  if (!data) { box.append(el("p", "notice bad", T("A JSON hibás; javítsd a JSON fülön."))); return; }
  var g = el("div", "form");
  text(g, data, "name", LABEL.name); text(g, data, "headline", LABEL.headline);
  var c = data.contact || {};
  [["email", "E-mail", "email"], ["phone", T("Telefon"), "tel"], ["linkedin", "LinkedIn"], ["portfolio", T("Portfólió")], ["location", T("Lakóhely")]]
    .forEach(function (f) {
      field(g, f[1], c[f[0]], function (v) { data.contact = data.contact || {}; data.contact[f[0]] = v; }, {type: f[2]});
    });
  text(g, data, "summary", LABEL.summary, {rows: 4, wide: true});
  text(g, data, "objective", LABEL.objective, {rows: 2, wide: true});
  text(g, data, "languages", LABEL.languages, {wide: true});
  box.append(g);
  list("skills", T("Készségcsoport"), function () { return {group: "", items: []}; }, function (grid, s) {
    text(grid, s, "group", T("Csoport neve"), {wide: true}); lines(grid, s, "items", T("Készségek"));
  });
  list("experience", T("Tapasztalat"), function () {
    return {heading: "", role: "", period: "", intro: "", bullets: [], projects: [], links: []};
  }, function (grid, x) {
    text(grid, x, "heading", T("Cég")); text(grid, x, "role", T("Beosztás")); text(grid, x, "period", T("Időszak"));
    text(grid, x, "intro", T("Bevezető"), {rows: 2, wide: true}); lines(grid, x, "bullets", T("Eredmények"));
    if ((x.projects || []).length) grid.append(el("p", "muted wide", x.projects.length + T(" projekt: a JSON fülön szerkeszthető.")));
  });
}
function valid() {
  var d = parse();
  if (d && d.name && d.experience && d.experience.length !== 0) return true;
  window.jwToast(d ? "A névnek és legalább egy tapasztalatnak szerepelnie kell; nem mentettük." : T("Hibás JSON, nem mentettük."));
  return false;
}
document.getElementById("profile_save").addEventListener("click", function () {
  document.getElementById("profile_json").requestSubmit();
});
document.getElementById("profile_json").addEventListener("submit", function (ev) {
  if (!valid()) { ev.preventDefault(); return; }
  dirty = false;
});
area.addEventListener("input", function () { dirty = true; saved.textContent = T("Mentetlen változások."); });
document.addEventListener("click", function (ev) { if (ev.target.closest('[data-tab="tab_form"]')) render(); });
addEventListener("beforeunload", function (ev) { if (dirty) { ev.preventDefault(); ev.returnValue = ""; } });

// ---- import
function show(value) { return typeof value === "string" ? value : JSON.stringify(value, null, 1); }
function propose(fresh) {
  var now = parse() || {};
  var keys = Object.keys(fresh).filter(function (k) { return JSON.stringify(fresh[k]) !== JSON.stringify(now[k]); });
  review.textContent = "";
  review.hidden = false;
  if (!keys.length) { review.textContent = T("A beolvasott adatok megegyeznek a jelenlegi profillal."); return; }
  review.append(el("h3", "", T("Változások áttekintése")));
  var checks = keys.map(function (k) {
    var lab = el("label", "check"), c = el("input", "checkbox"), d = el("details", "fold"), pre = el("pre", "summary ui-mono");
    c.type = "checkbox"; c.checked = true; c.value = k;
    lab.append(c, document.createTextNode(LABEL[k] || k));
    pre.style.whiteSpace = "pre-wrap";
    pre.textContent = T("Jelenlegi:\n") + show(now[k] === undefined ? "" : now[k]) + "\n\nÚj:\n" + show(fresh[k]);
    d.append(el("summary", "", T("Részletek: ") + (LABEL[k] || k)), pre);
    review.append(lab, d);
    return c;
  });
  var bar = el("div", "bar"), ok = el("button", "btn btn-primary", T("Kijelöltek átvétele")), no = el("button", "btn", T("Mégse"));
  ok.type = no.type = "button";
  ok.onclick = function () {
    checks.forEach(function (c) { if (c.checked) now[c.value] = fresh[c.value]; });
    data = now; changed(); render(); review.hidden = true;
    window.jwTab(document.querySelector("[data-tabs]"), "tab_form");
    window.jwToast(T("Átvéve. A Mentés gombbal kerül a profilba."));
  };
  no.onclick = function () { review.hidden = true; note.textContent = T("Az import elvetve, a profil nem változott."); };
  bar.append(ok, no); review.append(bar);
  review.scrollIntoView({block: "nearest"});
}
document.querySelectorAll('form[action="/profile/import-pdf"],form[action="/profile/import"]').forEach(function (f) {
  f.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var btns = f.querySelectorAll("button"), pdf = f.querySelector("input[type=file]");
    if (pdf && !pdf.files.length) { note.textContent = T("Előbb válassz egy PDF-fájlt."); return; }
    btns.forEach(function (b) { b.disabled = true; });
    note.textContent = T("Az önéletrajz beolvasása…");
    var body = pdf ? new FormData(f) : new URLSearchParams(new FormData(f));
    fetch(f.action, {method: "POST", body: body}).then(function (r) { if (!r.ok) throw r; return r.text(); }).then(function (h) {
      var doc = new DOMParser().parseFromString(h, "text/html"), fresh = doc.querySelector('textarea[name="profile"][data-preview]');
      var msg = doc.querySelector(".flash");
      note.textContent = msg ? msg.textContent : T("Kész.");
      if (fresh) propose(JSON.parse(fresh.value));
    }).catch(function () { note.textContent = T("A feltöltés nem sikerült, próbáld újra. A profil nem változott."); })
      .then(function () { btns.forEach(function (b) { b.disabled = false; }); });
  });
});
render();
if (area.dataset.preview) dirty = true;   // the no-JS import path brought a preview
})();
