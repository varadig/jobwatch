// Jobs page: the list on the left, the picked posting beside it (on a narrow screen: full screen). Buttons save in the
// background, the list and the counts follow, and a status change can be undone.
(function () {
var deck = document.getElementById("jobs_deck"), panel = document.getElementById("job_detail"), live = document.getElementById("jw_live");
if (!deck || !panel) return;
var narrow = matchMedia("(max-width:800px)");
var cur = null, seq = 0, lastScroll = 0;

function card(href) { return href && document.querySelector('#job_list article.job[data-href="' + href + '"]'); }
function cards() { return Array.prototype.slice.call(document.querySelectorAll("#job_list article.job[data-href]")); }
function mark() { cards().forEach(function (c) { c.classList.toggle("on", c.dataset.href === cur); }); }
function fetchDoc(url) {
  return fetch(url, {cache: "no-store"}).then(function (r) { if (!r.ok) throw r; return r.text(); })
    .then(function (h) { return new DOMParser().parseFromString(h, "text/html"); });
}
// peek: the list shows it on its own, so it is not marked seen
function load(href, peek) {
  var mine = ++seq;
  cur = href; mark();
  panel.hidden = false;
  panel.setAttribute("aria-busy", "true");
  return fetch(href + "?partial=1" + (peek ? "&peek=1" : ""), {cache: "no-store"})
    .then(function (r) { if (!r.ok) throw r; return r.text(); })
    .then(function (h) {
      if (mine !== seq) return false;   // a newer pick answered first
      panel.innerHTML = h;
      panel.scrollTop = 0;
      panel.removeAttribute("aria-busy");
      if (window.jdLoadPreview) window.jdLoadPreview(panel);
      return true;
    }).catch(function () {
      if (mine !== seq) return false;
      panel.removeAttribute("aria-busy");
      panel.innerHTML = '<button type="button" class="btn back" data-back>← Lista</button>' +
        '<div class="notice bad" role="alert">A hirdetés nem tölthető be.</div><button type="button" class="btn" data-retry>Újrapróbálás</button>';
      return false;
    });
}
function preview() {
  if (narrow.matches) { if (!document.body.classList.contains("reading")) { panel.hidden = !cur; } return; }
  var list = cards();
  if (!list.length) { panel.hidden = true; cur = null; return; }
  if (!card(cur)) load(list[0].dataset.href, true); else mark();
}
function open(href) {
  if (narrow.matches) {
    lastScroll = window.scrollY;
    history.pushState({job: href}, "", location.pathname + location.search + "#allas");
  }
  var was = card(href), unread = was && was.classList.contains("st-new");
  load(href, false).then(function (ok) {
    if (!ok) return;
    if (narrow.matches) { window.scrollTo(0, 0); var t = panel.querySelector("#jd-title"); if (t) t.focus({preventScroll: true}); }
    if (unread) refresh();
  });
  if (narrow.matches) document.body.classList.add("reading");
}
function closeReading() {
  if (!document.body.classList.contains("reading")) return;
  document.body.classList.remove("reading");
  window.scrollTo(0, lastScroll);
  var c = card(cur), a = c && c.querySelector(".jt");
  if (a) a.focus({preventScroll: true});
}
function back() { if (history.state && history.state.job) history.back(); else closeReading(); }
addEventListener("popstate", closeReading);
if (location.hash === "#allas") history.replaceState(null, "", location.pathname + location.search);

// the states, the counts and the list again, without reloading the page
function refresh() {
  return fetchDoc(location.pathname + location.search).then(function (doc) {
    var tools = document.querySelector(".tools");
    ["jw_states", "jw_count", "job_list"].forEach(function (id) {
      var a = document.getElementById(id), b = doc.getElementById(id);
      if (a && b) a.replaceWith(document.importNode(b, true));
    });
    mark();
  });
}
function send(form, body) {
  return fetch(form.action, {method: "POST", body: body,
    headers: {"X-Requested-With": "jobwatch"}}).then(function (r) { if (!r.ok) throw r; });
}
function setStatus(href, status) {
  return fetch(href, {method: "POST", body: new URLSearchParams({status: status}), headers: {"X-Requested-With": "jobwatch"}})
    .then(function (r) { if (!r.ok) throw r; });
}
var LABEL = {hidden: T("Elrejtve"), seen: T("Visszatéve az aktívakhoz"), saved: T("Mentve"), applied: T("Jelentkezettnek jelölve"), "new": T("Újnak jelölve")};
function after(href, index, focusNext) {
  return refresh().then(function () {
    var still = card(href);
    if (still && still.dataset.href === cur) return load(href, true);
    if (still) return;
    var list = cards(), next = list[Math.min(index, list.length - 1)];
    if (narrow.matches) { back(); cur = null; }
    else if (next) load(next.dataset.href, true); else { panel.hidden = true; cur = null; }
    if (next && focusNext) next.querySelector(".jt").focus();
  });
}
panel.addEventListener("submit", function (ev) {
  var f = ev.target;
  if ((f.method || "").toLowerCase() !== "post") return;
  ev.preventDefault();
  var sub = ev.submitter, box = panel.querySelector(".jd"), href = box.dataset.job, previous = box.dataset.status;
  var status = sub && sub.name === "status" ? sub.value : "", index = cards().map(function (c) { return c.dataset.href; }).indexOf(href);
  var title = panel.querySelector("#jd-title").textContent;
  var body = new URLSearchParams(new FormData(f, sub));   // before the buttons are disabled: a disabled one is left out
  f.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
  send(f, body).then(function () {
    live.textContent = title + ": " + (LABEL[status] || T("munkarend módosítva"));
    if (status) window.jwToast(title + " · " + LABEL[status], T("Visszavonás"), function () {
      setStatus(href, previous).then(function () { return refresh(); }).then(function () {
        if (card(href) && !narrow.matches) load(href, true);
      }).catch(function () { window.jwToast(T("A visszavonás nem sikerült.")); });
    });
    if (status) return after(href, Math.max(0, index), true);
    return load(href, true).then(refresh);
  }).catch(function () {
    f.querySelectorAll("button").forEach(function (b) { b.disabled = false; });
    window.jwToast(T("Nem sikerült menteni."), T("Újrapróbálás"), function () { f.requestSubmit(sub || undefined); });
  });
});
panel.addEventListener("click", function (ev) {
  if (ev.target.closest("[data-back]")) back();
  if (ev.target.closest("[data-retry]")) load(cur, true);
});
function rowOf(ev) {
  var c = ev.target.closest("#job_list article.job[data-href]");
  if (!c) return null;
  if (ev.target.closest("a.jt")) return {card: c, link: true};
  if (ev.target.closest("a,button")) return null;
  if (String(window.getSelection && window.getSelection()).trim()) return null;   // selecting text, not clicking
  return {card: c, link: false};
}
document.addEventListener("click", function (ev) {
  if (ev.button !== 0) return;
  var t = rowOf(ev);
  if (!t) return;
  if (ev.ctrlKey || ev.metaKey || ev.shiftKey) { if (!t.link) window.open(t.card.dataset.href, "_blank"); return; }
  ev.preventDefault();
  open(t.card.dataset.href);
});
document.addEventListener("auxclick", function (ev) {
  var t = rowOf(ev);
  if (t && !t.link && ev.button === 1) { ev.preventDefault(); window.open(t.card.dataset.href, "_blank"); }
});
document.addEventListener("keydown", function (ev) {
  if (ev.key === "Escape" && document.body.classList.contains("reading") && !document.querySelector("dialog[open]")) back();
});
document.addEventListener("change", function (ev) {
  if (ev.target.matches("[data-state-select]")) {
    var p = new URLSearchParams(new FormData(document.getElementById("jw_filter")));
    p.set("status", ev.target.value);
    location.href = "/?" + p.toString();
  } else if (ev.target.matches("[data-autosubmit]")) ev.target.form.requestSubmit();
});
document.addEventListener("jw:list", preview);   // live.js inserted new postings
narrow.addEventListener("change", function () { document.body.classList.remove("reading"); preview(); });
preview();
})();
