// CV import: the PDF/text is sent in the background so the page (and the editor) stays as it is while Claude reads it.
(function () {
var editor = document.querySelector('textarea[name="profile"]'), note = document.getElementById("import_note");
if (!editor || !note) return;
document.querySelectorAll('form[action="/profile/import-pdf"],form[action="/profile/import"]').forEach(function (f) {
  f.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var btns = f.querySelectorAll("button"), pdf = f.querySelector('input[type=file]');
    if (pdf && !pdf.files.length) { note.textContent = "Choose a PDF first."; return; }
    btns.forEach(function (b) { b.disabled = true; });
    note.textContent = "Reading the CV…";
    var body = pdf ? new FormData(f) : new URLSearchParams(new FormData(f));
    fetch(f.action, {method: "POST", body: body}).then(function (r) { return r.text(); }).then(function (h) {
      var doc = new DOMParser().parseFromString(h, "text/html"), fresh = doc.querySelector('textarea[name="profile"]'), msg = doc.querySelector(".flash");
      if (fresh && msg && /preview/i.test(msg.textContent)) { editor.value = fresh.value; editor.scrollIntoView({behavior: "smooth", block: "center"}); }
      note.textContent = msg ? msg.textContent : "Done.";
    }).catch(function () { note.textContent = "The upload failed, try again."; })
      .then(function () { btns.forEach(function (b) { b.disabled = false; }); });
  });
});
})();
