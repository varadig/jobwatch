// The server-side searches (Jobs, Log) run by themselves shortly after the last keystroke (tuning.ini).
(function () {
var KEY = "jw_search_focus", timer = 0;
document.querySelectorAll('main form[method="get"] input[type="search"][name="q"]').forEach(function (box) {
  var sent = box.value;
  try {
    if (sessionStorage.getItem(KEY) === location.pathname) {   // back from our own reload: keep typing where you were
      sessionStorage.removeItem(KEY);
      box.focus({preventScroll: true});
      box.setSelectionRange(box.value.length, box.value.length);
    }
  } catch (x) {}
  box.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (box.value === sent) return;
      try { sessionStorage.setItem(KEY, location.pathname); } catch (x) {}
      box.form.requestSubmit();
    }, +document.body.dataset.searchDelay || 800);
  });
  box.form.addEventListener("submit", function () { clearTimeout(timer); });
});
})();
// Quick search on a page: <input data-search="items" data-group="their sections" data-fields="parts of an item">.
(function () {
var box = document.querySelector("input[data-search]");
if (!box) return;
var note = document.getElementById("search_none");
function norm(s) { return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
function all(sel, root) { return sel ? Array.prototype.slice.call((root || document).querySelectorAll(sel)) : []; }
function hide(el, off) { el.classList.toggle("s-hide", off); }
function has(text, words) {
  var t = norm(text);
  return words.every(function (w) { return t.indexOf(w) >= 0; });
}
function run() {
  var words = norm(box.value).split(/\s+/).filter(Boolean), d = box.dataset, shown = 0;
  document.body.classList.toggle("searching", words.length > 0);
  var items = all(d.search), groups = all(d.group);
  items.forEach(function (el) {
    var group = d.group && el.closest(d.group), title = group && group !== el && group.querySelector(":scope > header h2");
    var off = !has(el.textContent + " " + (title ? title.textContent : ""), words);
    hide(el, off);
    if (!off) shown++;
    var fields = all(d.fields, el), head = el.querySelector(":scope > header");
    var found = fields.filter(function (f) { return has(f.textContent, words); });
    var whole = !words.length || !found.length || (head && has(head.textContent, words));
    fields.forEach(function (f) { hide(f, !whole && found.indexOf(f) < 0); });
  });
  groups.forEach(function (g) {
    var inside = items.filter(function (el) { return g.contains(el) && el !== g; });
    if (!inside.length) return;
    var off = inside.every(function (el) { return el.classList.contains("s-hide"); });
    hide(g, off);
    if (words.length && !off && g.tagName === "DETAILS") g.open = true;
  });
  all(".ui-side a").forEach(function (a) {
    var sec = document.getElementById((a.getAttribute("href") || "").slice(1));
    if (sec) hide(a, sec.classList.contains("s-hide"));
  });
  if (note) note.hidden = !words.length || shown > 0;
}
box.addEventListener("input", run);
box.addEventListener("keydown", function (ev) {
  if (ev.key === "Enter") ev.preventDefault();
  if (ev.key === "Escape") { box.value = ""; run(); }
});
var timer = 0;
new MutationObserver(function () {
  if (!box.value) return;
  clearTimeout(timer);
  timer = setTimeout(run, 50);
}).observe(document.querySelector("main"), {childList: true, subtree: true});
run();
})();
