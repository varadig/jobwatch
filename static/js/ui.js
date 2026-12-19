// Folded sections, one settings section at a time, and the "More" menu.
(function () {
var layout = document.querySelector(".ui-layout"), more = document.querySelector(".nav-more");
var sections = layout ? Array.prototype.slice.call(layout.querySelectorAll("section.ui-section")) : [];
function show(sec) {
  sections.forEach(function (s) { s.classList.toggle("on", s === sec); });
  document.querySelectorAll(".ui-side a").forEach(function (a) { a.classList.toggle("on", a.getAttribute("href") === "#" + sec.id); });
}
function reveal(el) {   // open whatever holds the element
  if (!el) return;
  var tab = sections.filter(function (s) { return s.contains(el); })[0];
  if (tab) show(tab);
  var folded = el.closest("[data-fold]");
  if (folded) folded.classList.add("open");
  for (var d = el.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
}
function target() { return location.hash.length > 1 && document.getElementById(location.hash.slice(1)); }
if (sections.length) {
  layout.classList.add("tabbed");
  show(sections[0]);
  document.addEventListener("invalid", function (ev) { reveal(ev.target); }, true);
}
reveal(target());
addEventListener("hashchange", function () { reveal(target()); });
document.addEventListener("click", function (ev) {
  if (more && !more.contains(ev.target)) more.open = false;
  var side = ev.target.closest(".ui-side a");
  if (side && sections.length) {
    var box = document.querySelector("input[data-search]");
    if (box && box.value) { box.value = ""; box.dispatchEvent(new Event("input")); }
    reveal(document.getElementById(side.getAttribute("href").slice(1)));
    return;
  }
  var head = ev.target.closest("section[data-fold] > header");
  if (head && !ev.target.closest("a,button,input,select,label")) head.parentElement.classList.toggle("open");
});
document.querySelectorAll("section[data-fold] > header").forEach(function (h) {
  h.tabIndex = 0;
  h.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); h.parentElement.classList.toggle("open"); }
  });
});
})();
