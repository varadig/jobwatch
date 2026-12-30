// Pages with <body data-poll="seconds"> are never reloaded: the page is fetched in the background and only the
// [data-live] elements are replaced (matched by id). New postings are offered with a button, not pushed into the list.
(function () {
var timer = 0, known = hrefs(document), offer = null;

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
  if (cur.classList.contains("on")) el.classList.add("on");   // the deck's picked panel stays picked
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
  offer.textContent = T("Új tartalom érkezett – betöltés");
  offer.addEventListener("click", load);
  document.body.appendChild(offer);
}
function load() {
  offer.disabled = true;
  get().then(function (doc) {
    var list = document.getElementById("job_list"), fresh = doc.getElementById("job_list");
    if (!list || !fresh) throw doc;
    ["jw_states", "jw_count"].forEach(function (id) {
      var a = document.getElementById(id), b = doc.getElementById(id);
      if (a && b) swap(a, b);
    });
    swap(list, fresh);
    document.dispatchEvent(new Event("jw:list"));
    known = hrefs(document);
    offer.remove(); offer = null;
    var head = document.getElementById("jw_count");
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
function say(msg) { window.jwToast(msg); }
document.addEventListener("submit", function (ev) {
  var f = ev.target;
  if (f.getAttribute("action") !== "/run" || ev.defaultPrevented) return;
  ev.preventDefault();
  fetch(f.action, {method: "POST", body: new URLSearchParams(new FormData(f, ev.submitter))}).then(function (r) {
    say(new URL(r.url).searchParams.get("msg"));
    document.body.dataset.poll = 3;
    schedule(1);
  }).catch(function () { say(T("Nem sikerült elindítani a frissítést.")); });
});
schedule(+document.body.dataset.poll);
})();
