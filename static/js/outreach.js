// Recruiters page: the list of people to write to (filled in from a LinkedIn link), counters, copying, unsaved edits.
(function () {
var form = document.getElementById("compose");
if (!form) return;
var RL = [], look = null;
function $(id) { return document.getElementById(id); }
function val(id) { return $(id).value.trim(); }
function hint(t) { $("rhint").textContent = t; }

function draw() {
  var box = $("rlist");
  box.textContent = "";
  RL.forEach(function (r, i) {
    var row = document.createElement("div"), g = document.createElement("div"), b = document.createElement("b"),
        s = document.createElement("small"), del = document.createElement("button");
    row.className = "record"; g.className = "grow";
    b.textContent = r.name;
    s.textContent = [r.title, r.contact, r.role, r.kind === "agency" ? "Ügynökség" : r.kind === "inhouse" ? "Belső" : ""].filter(Boolean).join(" · ");
    del.type = "button"; del.className = "btn"; del.textContent = T("Eltávolítás"); del.setAttribute("aria-label", T("Eltávolítás: ") + r.name);
    del.onclick = function () { RL.splice(i, 1); draw(); $("r_contact").focus(); };
    g.append(b, s); row.append(g, del); box.append(row);
  });
  $("rjson").value = JSON.stringify(RL);
  $("rgo").textContent = RL.length > 1 ? RL.length + " üzenet megírása" : T("Üzenetek megírása");
}
function lookup() {  // LinkedIn link -> name + title from the profile's public link preview
  var url = val("r_contact");
  if (!/linkedin\.com\/in\//i.test(url)) return Promise.resolve();
  hint(T("A profil olvasása…"));
  look = fetch("/outreach/lookup?url=" + encodeURIComponent(url)).then(function (r) { return r.json(); }).then(function (d) {
    if (!d.ok) { hint(d.error || ""); return; }
    if (val("r_contact") === url) $("r_contact").value = d.url;
    if (!val("r_name")) $("r_name").value = d.name || "";
    if (!val("r_title")) $("r_title").value = d.title || "";
    $("r_about").value = d.about || "";
    hint(d.from === "profile" ? T("✓ Kitöltve a profilból. Ellenőrizd, majd add hozzá.")
      : T("A profil nem nyilvános: a nevet a hivatkozásból tippeltük. Ellenőrizd, és írd be a beosztást."));
  }).catch(function () { hint(T("A hivatkozás nem olvasható. Írd be kézzel a nevet.")); })
    .then(function () { look = null; });
  return look;
}
function history() {   // an earlier message to the same person?
  var name = val("r_name").toLowerCase(), url = val("r_contact").toLowerCase().replace(/\/+$/, "");
  return Array.prototype.some.call(document.querySelectorAll("[data-panel]"), function (p) {
    var text = p.textContent.toLowerCase();
    return (name && p.querySelector("h2").textContent.toLowerCase() === name) || (url && text.indexOf(url) >= 0);
  });
}
function add() {
  if (!val("r_name") && /linkedin\.com\/in\//i.test(val("r_contact"))) {  // only the link was given
    (look || lookup()).then(function () { if (val("r_name")) add(); });
    return;
  }
  if (!val("r_name")) { hint(T("Előbb adj meg egy LinkedIn-hivatkozást vagy egy nevet.")); $("r_contact").focus(); return; }
  var earlier = history(), name = val("r_name");
  RL.push({name: name, title: val("r_title"), contact: val("r_contact"), kind: $("r_kind").value, role: val("r_role"), about: $("r_about").value});
  ["r_name", "r_title", "r_contact", "r_kind", "r_role", "r_about"].forEach(function (id) { $(id).value = ""; });
  hint(earlier ? T("Figyelem: ") + name + " már szerepel a korábbi megkeresések között." : "");
  draw(); $("r_contact").focus();
}
$("r_add").addEventListener("click", add);
form.querySelectorAll("#r_contact,#r_name,#r_title,#r_role").forEach(function (i) {
  i.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); add(); } });
});
$("r_contact").addEventListener("change", lookup);
$("r_contact").addEventListener("paste", function () { setTimeout(lookup, 0); });
form.addEventListener("submit", function (ev) {  // a filled-in but not yet added recruiter counts too
  if (val("r_name")) add();
  if (!RL.length) { ev.preventDefault(); ev.stopImmediatePropagation(); hint(T("Adj hozzá legalább egy toborzót.")); $("r_contact").focus(); }
}, true);
function channel() {  // the introducer field matters only for introduction requests
  var intro = $("channel").value === "linkedin_intro";
  $("viawrap").hidden = !intro;
  if (intro) $("rmore").open = true;
}
$("channel").addEventListener("change", channel);
draw(); channel();

// ---- drafts
function count(t) {
  var c = document.querySelector('[data-count="' + t.id + '"]');
  if (!c) return;
  var lim = +c.dataset.limit;
  c.textContent = t.value.length + " / " + lim + T(" karakter") + (t.value.length > lim ? " – túl hosszú" : "");
  c.classList.toggle("over", t.value.length > lim);
}
document.querySelectorAll("[data-count]").forEach(function (c) { var t = $(c.dataset.count); if (t) count(t); });
var dirty = [], sending = false;
document.addEventListener("input", function (ev) {
  var f = ev.target.closest("form[data-draft]");
  if (!f) return;
  if (ev.target.tagName === "TEXTAREA") count(ev.target);
  if (dirty.indexOf(f) < 0) {
    dirty.push(f);
    var panel = f.closest("[data-panel]"), pick = document.querySelector('[data-pick="' + panel.dataset.panel + '"] small');
    if (pick) pick.textContent = T("● mentetlen · ") + pick.textContent;
  }
});
addEventListener("beforeunload", function (ev) { if (dirty.length && !sending) { ev.preventDefault(); ev.returnValue = ""; } });
// sending one form reloads the page: ask before the other drafts' unsaved edits are lost
document.addEventListener("submit", function (ev) {
  var others = dirty.filter(function (f) { return f !== ev.target; });
  if (!others.length || ev.target.jwDiscard) { sending = true; return; }
  ev.preventDefault();
  var f = ev.target, sub = ev.submitter;
  f.jwSent = false;
  window.jwConfirm(T("Másik piszkozatban mentetlen módosítás van, és elveszik. Folytatod?"), "", T("Folytatás"), function () {
    f.jwDiscard = true; f.requestSubmit(sub || undefined);
  }, true);
});
document.addEventListener("click", function (ev) {
  var b = ev.target.closest("[data-copy]");
  if (!b) return;
  var t = $(b.dataset.copy), label = b.textContent;
  function done(ok) { b.textContent = ok ? "✓ Másolva" : T("Nyomj Ctrl+C-t"); setTimeout(function () { b.textContent = label; }, 1800); }
  function old() { t.focus(); t.select(); var ok = false; try { ok = document.execCommand("copy"); } catch (x) {} done(ok); }
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(t.value).then(function () { done(true); }, old);
  else old();
});
})();
