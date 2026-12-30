// A posting's detail view: loads the full posting text from its page.
(function () {
window.jdLoadPreview = function (root) {
  var box = root.querySelector("#jd-text[data-preview]"), src = root.querySelector("#jd-src");
  if (!box) return;
  fetch(box.dataset.preview).then(function (r) { return r.ok ? r.text() : ""; }).then(function (h) {
    if (h) { box.innerHTML = h; src.textContent = T("A hirdetés saját oldaláról."); }
    else src.textContent = T("A teljes hirdetés nem olvasható az oldaláról (lehet, hogy bejelentkezést kér); ez a jobwatch által tárolt szöveg. Használd az „Eredeti hirdetés” gombot.");
  }).catch(function () { src.textContent = T("A teljes hirdetés nem tölthető be; ez a jobwatch által tárolt szöveg."); });
};
})();
