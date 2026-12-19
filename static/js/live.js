// Pages with <body data-poll="seconds"> are never reloaded: the page is fetched in the background and only the
// [data-live] elements are replaced (matched by id). New postings are offered with a button, not pushed into the list.
(function () {
var timer = 0, known = hrefs(document), offer = null, toast = null, toastTimer = 0;

function hrefs(doc) {
  return Array.prototype.map.call(doc.querySelectorAll("#job_list article.job[data-href]"), function (a) { return a.dataset.href; });
}
function get() {
  return fetch(location.href, {cache: "no-store"}).then(function (r) { if (!r.ok) throw r; return r.text(); })
    .then(function (h) { return new DOMParser().parseFromString(h, "text/html"); });
}
function swap(cur, fresh) {
  var el = document.importNode(fresh, true);
  cur.querySelectorAll("input[type=checkbox][name]").forEach(function (c) {
    var n = el.querySelector('input[type=checkbox][name="' + c.name + '"]');
    if (n && !n.disabled) n.checked = c.checked;
  });
  cur.replaceWith(el);
  el.querySelectorAll("textarea[oninput]").forEach(function (t) { t.dispatchEvent(new Event("input")); });
}
function apply(doc) {
  document.querySelectorAll("[data-live]").forEach(function (cur) {
    var fresh = cur.id && doc.getElementById(cur.id), a = document.activeElement;
    if (!fresh || fresh.outerHTML === cur.outerHTML || (cur.contains(a) && a.matches("input:not([type=checkbox]),textarea,select"))) return;
    swap(cur, fresh);
  });
  var done = !doc.querySelector("#jw_running > *");
  if (done && document.getElementById("job_list") && hrefs(doc).some(function (h) { return known.indexOf(h) < 0; })) showOffer();
}
function showOffer() {
  if (offer) return;
  offer = document.createElement("button");
  offer.type = "button";
  offer.className = "btn btn-primary jw-new";
  offer.textContent = "Új tartalom érkezett – betöltés";
  offer.addEventListener("click", load);
  document.body.appendChild(offer);
}
function load() {
  offer.disabled = true;
  get().then(function (doc) {
    var list = document.getElementById("job_list"), fresh = doc.getElementById("job_list");
    if (!list || !fresh) throw doc;
    [".stats", ".listhead"].forEach(function (sel) {
      var a = document.querySelector(sel), b = doc.querySelector(sel);
      if (a && b) swap(a, b);
    });
    var A = document.querySelectorAll(".ui-filters .row-chips"), B = doc.querySelectorAll(".ui-filters .row-chips");
    if (A.length === B.length) A.forEach(function (x, i) { swap(x, B[i]); });
    swap(list, fresh);
    known = hrefs(document);
    offer.remove(); offer = null;
    var head = document.querySelector(".listhead");
    if (head && head.getBoundingClientRect().top < 0) head.scrollIntoView({behavior: "smooth"});
  }).catch(function () { offer.disabled = false; });
}
function schedule(seconds) {
  clearTimeout(timer);
  if (seconds > 0) timer = setTimeout(poll, seconds * 1000);
}
function poll() {
  var every = +document.body.dataset.poll || 0;
  if (document.hidden) return schedule(every || 3);
  get().then(function (doc) {
    apply(doc);
    document.body.dataset.poll = doc.body.dataset.poll || 0;
    schedule(+document.body.dataset.poll);
  }).catch(function () { schedule(every || 10); });
}
function say(msg) {
  if (!msg) return;
  if (!toast) { toast = document.createElement("div"); toast.setAttribute("role", "status"); document.body.appendChild(toast); }
  toast.className = "alert alert-info jw-toast";
  toast.textContent = msg;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(function () { toast.hidden = true; }, +document.body.dataset.toast || 5000);
}
document.addEventListener("submit", function (ev) {
  var f = ev.target;
  if (f.getAttribute("action") !== "/run" || ev.defaultPrevented) return;
  ev.preventDefault();
  fetch(f.action, {method: "POST", body: new URLSearchParams(new FormData(f, ev.submitter))}).then(function (r) {
    say(new URL(r.url).searchParams.get("msg"));
    document.body.dataset.poll = 3;
    schedule(1);
  }).catch(function () { say("Nem sikerült elindítani a frissítést."); });
});
schedule(+document.body.dataset.poll);
})();
