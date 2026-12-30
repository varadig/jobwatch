// A posting's documents: opens the folded section a button points to; checks the JSON before it is sent.
(function () {
function open(hash) {
  var el = hash && document.getElementById(hash.slice(1));
  if (el && el.tagName === "DETAILS") { el.open = true; el.scrollIntoView({block: "start"}); el.querySelector("summary").focus({preventScroll: true}); }
}
document.addEventListener("click", function (ev) {
  var a = ev.target.closest("a[data-open]");
  if (!a) return;
  ev.preventDefault();
  open(a.getAttribute("href"));
});
open(location.hash);
document.addEventListener("submit", function (ev) {
  var bad = Array.prototype.find.call(ev.target.querySelectorAll("textarea[data-json]"), function (t) {
    try { JSON.parse(t.value); return false; } catch (x) { return true; }
  });
  if (!bad) return;
  ev.preventDefault();
  ev.stopImmediatePropagation();
  window.jwToast(T("Hibás JSON, nem mentettük: ") + bad.labels[0].textContent);
  bad.focus();
}, true);
})();
