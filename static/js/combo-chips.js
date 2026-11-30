// Settings → Presets: picking a preset in "Add preset…" adds it and × on a saved preset deletes it (the first click only
// arms the button). Both happen in the background: the list changes at once, the requests go one after another, and the
// page is not reloaded, so the next preset can be added or deleted right away. (The server saves the form first.)
(function () {
var form = document.getElementById("settings");
if (!form) return;
var queue = Promise.resolve(), waiting = 0;

function flash(text) {
  var el = document.querySelector(".flash");
  if (!el) { el = document.createElement("div"); el.className = "alert alert-info flash"; document.querySelector("main").prepend(el); }
  el.textContent = text;
}

function send(extra) {
  var data = new URLSearchParams(new FormData(form));
  Object.keys(extra).forEach(function (k) { data.set(k, extra[k]); });
  ["preset_add", "preset_del", "preset_edit", "preset_only", "preset_remove", "preset_do"].forEach(function (k) {
    if (!(k in extra)) data.delete(k);
  });
  waiting++;
  queue = queue.then(function () {
    return fetch("/preset", {method: "POST", body: data, headers: {"X-Requested-With": "jobwatch"}});
  }).then(function (r) { return r.text(); }).then(function (html) {
    if (--waiting) return;   // the last answer of a series redraws the section
    var doc = new DOMParser().parseFromString(html, "text/html"), fresh = doc.getElementById("presets"), cur = document.getElementById("presets");
    if (!fresh || !cur) { location.reload(); return; }
    cur.innerHTML = fresh.innerHTML;
    var msg = doc.querySelector(".flash");
    if (msg) flash(msg.textContent);
    if (window.jwSettingsSaved) window.jwSettingsSaved();
  }).catch(function () { location.reload(); });
}

document.addEventListener("change", function (ev) {
  var sel = ev.target;
  if (!sel || sel.id !== "combo_add" || !sel.value) return;
  var key = sel.value, opt = sel.options[sel.selectedIndex], chip = document.createElement("span");
  chip.className = "chip"; chip.setAttribute("role", "listitem"); chip.style.opacity = ".6";
  chip.textContent = opt.textContent;
  sel.parentNode.insertBefore(chip, sel);
  opt.remove(); sel.value = "";
  send({preset_add: key, preset_do: "add"});
});

document.addEventListener("click", function (ev) {
  var b = ev.target.closest ? ev.target.closest("#saved_presets button[name=preset_del]") : null;
  if (!b) return;
  ev.preventDefault();
  if (!b.dataset.armed) {
    b.dataset.armed = "1"; b.textContent = "delete?";
    setTimeout(function () { if (b.isConnected) { delete b.dataset.armed; b.textContent = "×"; } }, 3000);
    return;
  }
  var name = b.value;
  b.closest(".chip").remove();
  send({preset_del: name});
});
})();
