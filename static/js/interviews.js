// Interviews page: the picked interview shows beside the list; its buttons and forms are sent in the background.
// While Claude researches, only the preparation section is updated, so what is typed in the edit form stays.
(function () {
var pane = document.getElementById("iv_pane"), deck = document.getElementById("iv_deck"), live = document.getElementById("iv_live");
if (!pane || !deck) return;
var cur = pane.dataset.id ? "/interviews/" + pane.dataset.id : null, seq = 0, timer = 0, dirty = false;
var narrow = matchMedia("(max-width:800px)");

function items() { return Array.prototype.slice.call(deck.querySelectorAll("a.iv")); }
function mark() {
  items().forEach(function (a) {
    var on = a.dataset.href === cur;
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
  });
}
function refreshList() {
  return fetch("/interviews", {cache: "no-store"}).then(function (r) { return r.text(); }).then(function (h) {
    var doc = new DOMParser().parseFromString(h, "text/html");
    ["iv_up", "iv_past"].forEach(function (id) {
      var a = document.getElementById(id), b = doc.getElementById(id);
      if (a && b) a.innerHTML = b.innerHTML;
    });
    document.querySelectorAll('[data-iv] b').forEach(function (n) {
      var b = doc.querySelector('[data-iv="' + n.parentNode.dataset.iv + '"] b');
      if (b) n.textContent = b.textContent;
    });
    mark();
  });
}
function watch() {
  clearTimeout(timer);
  if (pane.querySelector("[data-running]")) timer = setTimeout(function () { update(cur); }, 6000);
}
function update(href) {
  fetch(href + "?partial=1", {cache: "no-store"}).then(function (r) { if (!r.ok) throw r; return r.text(); }).then(function (h) {
    var doc = new DOMParser().parseFromString(h, "text/html"), a = pane.querySelector("#iv_prep"), b = doc.getElementById("iv_prep");
    if (cur !== href || !a || !b) return;
    a.replaceWith(document.importNode(b, true));
    if (!doc.querySelector("[data-running]")) { pane.querySelector("[data-running]").removeAttribute("data-running"); refreshList(); }
    watch();
  }).catch(watch);
}
function load(href) {
  var mine = ++seq;
  cur = href; dirty = false; mark();
  return fetch(href + "?partial=1", {cache: "no-store"}).then(function (r) { if (!r.ok) throw r; return r.text(); })
    .then(function (h) { if (mine !== seq) return; pane.innerHTML = h; watch(); });
}
function open(href) {
  function go() {
    load(href).then(function () {
      deck.querySelector(".deck-list").classList.remove("open");
      if (narrow.matches) pane.scrollIntoView({block: "start"});
    }).catch(function () { location.href = href; });
  }
  if (dirty) window.jwConfirm(T("A szerkesztett interjúban mentetlen módosítás van. Elveted?"), "", T("Elvetés"), go, true);
  else go();
}
function setList(which) {
  document.getElementById("iv_up").hidden = which !== "up";
  document.getElementById("iv_past").hidden = which !== "past";
  var first = document.querySelector("#iv_" + which + " a.iv");
  if (first && first.dataset.href !== cur) load(first.dataset.href);
  pane.hidden = !first;
}
document.addEventListener("click", function (ev) {
  var tab = ev.target.closest("[data-iv]");
  if (tab) {
    setList(tab.dataset.iv);
    return;
  }
  var a = ev.target.closest("a.iv");
  if (!a || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
  ev.preventDefault();
  open(a.dataset.href);
});
pane.addEventListener("input", function () { dirty = true; });
pane.addEventListener("submit", function (ev) {
  var f = ev.target;
  if ((f.method || "").toLowerCase() !== "post" || ev.defaultPrevented) return;
  ev.preventDefault();
  var fd = new FormData(f, ev.submitter);
  fetch(f.action, {method: "POST", body: new URLSearchParams(fd)}).then(function (r) {
    if (!r.ok) throw r;
    var u = new URL(r.url), msg = u.searchParams.get("msg") || "";
    live.textContent = msg;
    window.jwToast(msg);
    if (!/^[/]interviews[/][0-9]+$/.test(u.pathname)) {   // deleted
      dirty = false;
      return refreshList().then(function () {
        var next = items().filter(function (a) { return !a.closest("[hidden]"); })[0];
        if (next) return load(next.dataset.href).then(function () { next.focus(); });
        pane.hidden = true; cur = null;
      });
    }
    return load(cur).then(refreshList);
  }).catch(function () {
    f.jwSent = false;
    f.querySelectorAll("button").forEach(function (b) { b.disabled = false; });
    window.jwToast(T("Nem sikerült menteni, próbáld újra."));
  });
});
document.addEventListener("click", function (ev) {
  var b = ev.target.closest("[data-copy-feed]");
  if (!b) return;
  var input = document.getElementById("iv_feed");
  function done() { b.textContent = T("✓ Másolva"); setTimeout(function () { b.textContent = T("Naptárhivatkozás másolása"); }, 1800); }
  function old() {
    input.type = "text"; input.select();
    try { if (document.execCommand("copy")) done(); else window.jwToast(T("Nyomj Ctrl+C-t a másoláshoz.")); } catch (x) {}
  }
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(input.value).then(done, old); else old();
});
var add = document.getElementById("add");
if (location.hash === "#add" && add) { add.open = true; add.scrollIntoView(); }
mark();
watch();
})();
