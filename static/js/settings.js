// Settings: one group at a time, a search that jumps to the field, and a question before leaving with unsaved changes.
(function () {
var form = document.getElementById("settings"), dlg = document.getElementById("leave_dlg");
if (!form || !dlg) return;
var SEARCH = ["search", "own"], SKIP = /^(preset_name|preset_do|preset_del|preset_add|what|next|save_first)$/;
function snap() {
  var out = {};
  form.querySelectorAll("section.ui-section").forEach(function (sec) {
    var v = [];
    sec.querySelectorAll("input,select,textarea").forEach(function (el) {
      if (!el.name || SKIP.test(el.name) || el.type === "button" || el.type === "submit") return;
      v.push(el.name + "=" + (el.type === "checkbox" || el.type === "radio" ? el.checked : el.value));
    });
    out[sec.id] = v.join("\u0001");
  });
  return out;
}
var base = snap(), leaving = false, pending = null;
window.jwSettingsSaved = function () { base = snap(); update(); };   // the presets script saved the form in the background
function dirty() {
  var now = snap(), out = [];
  Object.keys(now).forEach(function (k) { if (now[k] !== base[k]) out.push(k); });
  return out;
}
function title(id) { var h = document.getElementById(id + "-h"); return h ? h.textContent : id; }
var note = document.getElementById("savebar_note"), note0 = note.textContent;
function update() {
  var d = dirty();
  if (!d.length) { note.textContent = note0; return; }
  note.textContent = T("Mentetlen módosítások: ") + d.map(title).join(", ") +
    (d.some(function (x) { return SEARCH.indexOf(x) >= 0; }) ? ". A keresés változott: mentéskor a talált hirdetések törlődnek, és újra keresünk." : ".");
}
form.addEventListener("input", update); form.addEventListener("change", update); document.addEventListener("chips", update);
form.addEventListener("submit", function () { leaving = true; });
window.addEventListener("beforeunload", function (ev) { if (!leaving && dirty().length) { ev.preventDefault(); ev.returnValue = ""; } });
function ask(onSave, onDiscard, saveLabel, discardLabel) {
  var d = dirty();
  document.getElementById("leave_what").textContent = T("Módosítottad: ") + d.map(title).join(", ") + ".";
  document.getElementById("leave_search").hidden = !d.some(function (x) { return SEARCH.indexOf(x) >= 0; });
  document.getElementById("leave_save").textContent = saveLabel;
  document.getElementById("leave_discard").textContent = discardLabel;
  pending = {save: onSave, discard: onDiscard};
  dlg.showModal();
}
document.getElementById("leave_stay").onclick = function () { pending = null; dlg.close(); };
document.getElementById("leave_save").onclick = function () { var p = pending; dlg.close(); if (p) { leaving = true; p.save(); } };
document.getElementById("leave_discard").onclick = function () { var p = pending; dlg.close(); if (p) { leaving = true; p.discard(); } };
// links and other forms that leave the page
document.addEventListener("click", function (ev) {
  var a = ev.target.closest("a[href]");
  if (!a || ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.shiftKey || a.target === "_blank") return;
  var href = a.getAttribute("href");
  if (!href || href.charAt(0) === "#" || !dirty().length) return;
  ev.preventDefault();
  ask(function () { document.getElementById("settings_next").value = a.pathname + a.search;
                    form.requestSubmit(document.getElementById("settings_save")); },
      function () { location.href = a.href; }, T("Mentés és tovább"), T("Nem mentem"));
}, true);
document.querySelectorAll("form").forEach(function (f) {
  if (f === form || f.method === "dialog") return;
  f.addEventListener("submit", function (ev) {
    if (leaving || !dirty().length) return;
    ev.preventDefault();
    var sub = ev.submitter;
    ask(function () { document.getElementById("settings_next").value = "/settings";
                      form.requestSubmit(document.getElementById("settings_save")); },
        function () { leaving = true; f.requestSubmit(sub || undefined); }, T("Mentés (maradok)"), T("Folytatás mentés nélkül"));
  });
});
// discard: the saved values again
document.getElementById("settings_reset").onclick = function () {
  if (!dirty().length) return;
  window.jwConfirm(T("Elveted a mentetlen módosításokat?"), "", T("Elvetés"), function () { leaving = true; location.reload(); }, true);
};
// one group at a time, picked by the address (#notify …); while searching, every matching group shows
var layout = document.querySelector(".ui-layout"), find = document.querySelector("input[data-search]");
var sections = Array.prototype.slice.call(layout.querySelectorAll("section.ui-section"));
function pick() {
  var id = location.hash.slice(1);
  var on = sections.filter(function (s) { return s.id === id; })[0] || sections[0];
  sections.forEach(function (s) { s.classList.toggle("on", s === on); });
  layout.querySelectorAll(".ui-side a").forEach(function (a) {
    var cur = a.getAttribute("href") === "#" + on.id;
    a.classList.toggle("on", cur);
    if (cur) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
  });
}
addEventListener("hashchange", function () {
  pick();
  var s = document.querySelector("section.ui-section.on");
  if (s && s.getBoundingClientRect().top < 0) s.scrollIntoView();
});
find.addEventListener("input", function () { layout.classList.toggle("tabbed", !find.value.trim()); });
find.addEventListener("keydown", function (ev) {   // Enter: to the first field that matched
  if (ev.key === "Escape") layout.classList.add("tabbed");
  if (ev.key !== "Enter" || !find.value.trim()) return;
  ev.preventDefault();
  var hits = layout.querySelectorAll("section.ui-section:not(.s-hide) :is(.form > .field, .form > fieldset, .record):not(.s-hide)");
  var target = hits[0] || layout.querySelector("section.ui-section:not(.s-hide)");
  if (!target) return;
  target.scrollIntoView({block: "center"});
  var input = target.querySelector("input:not([type=hidden]),select,textarea:not([hidden]),button");
  if (input) input.focus({preventScroll: true});
});
pick();
})();
