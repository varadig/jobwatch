// Every page: theme switch, navigation menu, popups, confirmations, toasts, list-and-detail decks, remembered filters.
// T(text): the English version of an interface text when that language is picked (window.JW_I18N, see i18n.py).
window.T = function (text) {
  var d = window.JW_I18N;
  if (!d) return text;
  function one(p) { var k = p.trim(); return Object.prototype.hasOwnProperty.call(d, k) ? p.replace(k, d[k]) : p; }
  if (Object.prototype.hasOwnProperty.call(d, text.trim())) return one(text);
  return text.split(/(<[^>]*>)/).map(function (p) {
    if (p.charAt(0) !== "<") return one(p);
    return p.replace(/((?:placeholder|title|aria-label)=")([^"]*)(")/g, function (m, a, v, b) { return a + one(v) + b; });
  }).join("");
};
(function () {  // the language is a cookie the server reads; switching reloads the page
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest("[data-lang-set]");
    if (!b) return;
    document.cookie = "jw-lang=" + b.dataset.langSet + ";path=/;max-age=31536000;samesite=lax";
    location.reload();
  });
})();
(function () {  // the Jobs page's filters are remembered in this browser: the Jobs link opens them again
  var K = "jw_jobs_query", saved = null;
  try {
    if (location.pathname === "/") {
      var p = new URLSearchParams(location.search);
      p.delete("msg");
      if (p.get("reset") === "1") { localStorage.removeItem(K); history.replaceState(null, "", "/"); }
      else if (p.toString()) localStorage.setItem(K, "?" + p.toString());
      else if (!location.search && (saved = localStorage.getItem(K))) { location.replace("/" + saved); return; }
    }
    saved = localStorage.getItem(K);
  } catch (x) { return; }
  if (saved) document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll('.rail-nav a[href="/"]').forEach(function (a) { a.href = "/" + saved; });
  });
})();

(function () {  // light / dark; never submits a form, so drafts stay
  function mark() {
    var t = document.documentElement.dataset.theme;
    document.querySelectorAll("[data-theme-set]").forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.themeSet === t); });
  }
  function apply(t) {
    if (t !== "light" && t !== "dark") return;
    document.documentElement.dataset.theme = t;
    document.documentElement.style.colorScheme = t;
    mark();
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest("[data-theme-set]");
    if (!b) return;
    apply(b.dataset.themeSet);
    try { localStorage.setItem("jw-theme", b.dataset.themeSet); } catch (x) {}
  });
  addEventListener("storage", function (ev) { if (ev.key === "jw-theme") apply(ev.newValue); });
  document.addEventListener("DOMContentLoaded", mark);
})();

(function () {  // toast: jwToast(message, button label, action, milliseconds)
  var timer = 0;
  window.jwToast = function (msg, label, fn, ms) {
    var t = document.getElementById("jw_toast");
    if (!t || !msg) return;
    t.textContent = "";
    var s = document.createElement("span"); s.textContent = msg; t.appendChild(s);
    if (label) {
      var b = document.createElement("button"); b.type = "button"; b.textContent = label;
      b.addEventListener("click", function () { t.hidden = true; fn(); });
      t.appendChild(b);
    }
    t.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(function () { t.hidden = true; }, ms || (label ? 8000 : +document.body.dataset.toast || 5000));
  };
})();

(function () {  // mobile menu, header popups, dialog closing
  function menu(open) {
    var rail = document.querySelector(".rail"), b = rail && rail.querySelector(".rail-menu");
    if (!b) return;
    rail.classList.toggle("open", open);
    b.setAttribute("aria-expanded", open);
  }
  var downOut = false;
  function outside(ev) { var d = ev.target.closest && ev.target.closest("dialog[open]"); return d && !ev.target.closest(".modal-box") ? d : null; }
  document.addEventListener("pointerdown", function (ev) { downOut = !!outside(ev); }, true);
  document.addEventListener("click", function (ev) {
    var d = outside(ev);
    if (d && downOut) { ev.preventDefault(); d.close(); }
    downOut = false;
    var m = ev.target.closest(".rail-menu");
    if (m) menu(m.getAttribute("aria-expanded") !== "true");
    var closer = ev.target.closest("[data-close]");
    if (closer) closer.closest("dialog").close();
    document.querySelectorAll("details.pop[open]").forEach(function (p) { if (!p.contains(ev.target) && ev.target.isConnected) p.open = false; });
  }, true);
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape" || document.querySelector("dialog[open]")) return;
    var pop = document.querySelector("details.pop[open]");
    if (pop) { pop.open = false; pop.querySelector("summary").focus(); ev.stopImmediatePropagation(); return; }
    var rail = document.querySelector(".rail.open");
    if (rail) { menu(false); rail.querySelector(".rail-menu").focus(); ev.stopImmediatePropagation(); }
  });
})();

(function () {  // data-confirm="…" on a form or button asks first; data-once forms are sent only once
  var pending = null;
  function val(f, name) { return f.elements[name] ? f.elements[name].value : ""; }
  function mailSummary(f) {
    var files = [];
    f.querySelectorAll('input[name="attach"]:checked, input[name="attach_letter"]:checked').forEach(function (c) {
      files.push(c.closest("label").textContent.trim());
    });
    return T("Címzett: ") + val(f, "to") + "\nTárgy: " + val(f, "subject") + "\nCsatolmány: " + (files.join(", ") || T("nincs")) +
      "\n\n" + val(f, "body");
  }
  function ask(text, summary, ok, run, danger) {
    var d = document.getElementById("confirm_dlg"), s = document.getElementById("confirm_summary"), b = document.getElementById("confirm_ok");
    document.getElementById("confirm_text").textContent = text;
    s.textContent = summary || ""; s.hidden = !summary;
    b.textContent = ok || T("Rendben");
    b.className = "btn " + (danger ? "btn-danger" : "btn-primary");
    pending = run;
    d.showModal();
  }
  window.jwConfirm = ask;
  document.addEventListener("click", function (ev) {
    if (ev.target.id !== "confirm_ok") return;
    var run = pending; pending = null;
    document.getElementById("confirm_dlg").close();
    if (run) run();
  });
  window.addEventListener("submit", function (ev) {
    var f = ev.target, sub = ev.submitter;
    var src = sub && sub.hasAttribute("data-confirm") ? sub : f.hasAttribute("data-confirm") ? f : null;
    if (src && !f.jwConfirmed) {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      ask(src.getAttribute("data-confirm"), src.dataset.summary === "mail" ? mailSummary(f) : "", src.dataset.ok, function () {
        f.jwConfirmed = true;
        f.requestSubmit(sub || undefined);
        f.jwConfirmed = false;
      }, "danger" in src.dataset);
      return;
    }
    if (f.hasAttribute("data-once")) {
      if (f.jwSent) { ev.preventDefault(); ev.stopImmediatePropagation(); return; }
      f.jwSent = true;
      setTimeout(function () { f.querySelectorAll("button").forEach(function (b) { b.disabled = true; }); }, 0);
    }
  }, true);
  addEventListener("pageshow", function (ev) {
    if (!ev.persisted) return;
    document.querySelectorAll("form[data-once]").forEach(function (f) {
      f.jwSent = false; f.querySelectorAll("button").forEach(function (b) { b.disabled = false; });
    });
  });
})();

(function () {  // list-and-detail: [data-deck] holds [data-pick="key"] items and [data-panel="key"] panels
  function show(deck, key, move) {
    var found = false;
    deck.querySelectorAll("[data-panel]").forEach(function (p) { var on = p.dataset.panel === key; p.classList.toggle("on", on); found = found || on; });
    deck.querySelectorAll("[data-pick]").forEach(function (b) {
      var on = b.dataset.pick === key;
      b.classList.toggle("on", on);
      if (on) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
    });
    if (found && move) {
      var list = deck.querySelector(".deck-list");
      if (list) list.classList.remove("open");
      var panel = deck.querySelector('[data-panel="' + key + '"]');
      if (matchMedia("(max-width:800px)").matches) panel.scrollIntoView({block: "start"});
    }
    return found;
  }
  window.jwDeck = show;
  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-deck]").forEach(function (deck) {
      var picks = deck.querySelectorAll("[data-pick]");
      if (!picks.length) return;
      var want = location.hash.slice(1);
      if (!want || !show(deck, want)) {
        var on = deck.querySelector("[data-pick].on") || picks[0];
        show(deck, on.dataset.pick);
      }
    });
  });
  document.addEventListener("click", function (ev) {
    var more = ev.target.closest(".deck-more");
    if (more) {
      var open = more.closest(".deck-list").classList.toggle("open");
      more.setAttribute("aria-expanded", open);
      more.textContent = open ? "Lista bezárása" : T("Lista megnyitása");
      return;
    }
    var pick = ev.target.closest("[data-pick]");
    if (!pick || pick.tagName === "A") return;
    show(pick.closest("[data-deck]"), pick.dataset.pick, true);
    history.replaceState(null, "", "#" + pick.dataset.pick);
  });
})();

(function () {  // tabs: [data-tabs] holds [data-tab="id"] buttons; the elements with those ids are the panels
  function show(bar, id, button) {   // several buttons may show the same panel: only one of them is selected
    var all = Array.prototype.slice.call(bar.querySelectorAll("[data-tab]"));
    var chosen = button || all.filter(function (b) { return b.dataset.tab === id; })[0];
    all.forEach(function (b) {
      var p = document.getElementById(b.dataset.tab);
      b.setAttribute("aria-selected", b === chosen);
      if (p) p.hidden = b.dataset.tab !== id;
    });
  }
  function fromHash(bar) {
    var h = location.hash.slice(1), el = h && document.getElementById(h);
    var tab = Array.prototype.find.call(bar.querySelectorAll("[data-tab]"), function (b) {
      var p = document.getElementById(b.dataset.tab);
      return el && p && (p === el || p.contains(el));
    });
    show(bar, (tab || bar.querySelector("[data-tab][aria-selected=true]") || bar.querySelector("[data-tab]")).dataset.tab);
    if (el && tab) el.scrollIntoView({block: "nearest"});
  }
  window.jwTab = show;
  document.addEventListener("DOMContentLoaded", function () { document.querySelectorAll("[data-tabs]").forEach(fromHash); });
  addEventListener("hashchange", function () { document.querySelectorAll("[data-tabs]").forEach(fromHash); });
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest("[data-tab]");
    if (b) show(b.closest("[data-tabs]"), b.dataset.tab, b);
  });
})();

(function () {  // mouse wheel: a notch carries further and glides to a stop (momentum with friction)
  if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var v = 0, raf = 0, BOOST = 0.3, FRICTION = 0.88;   // one notch (100 px) travels about 100 * BOOST / (1 - FRICTION) = 250 px
  function tune() {   // the body does not exist yet when this script runs
    var d = document.body.dataset;
    if (d.scrollBoost) BOOST = +d.scrollBoost;
    if (d.scrollFriction) FRICTION = +d.scrollFriction;
  }
  function ownScroller(el) {   // inside something that scrolls by itself: leave it to the browser
    for (; el && el.nodeType === 1 && el !== document.body && el !== document.documentElement; el = el.parentElement) {
      if (el.matches("textarea, select, dialog")) return true;
      var oy = getComputedStyle(el).overflowY;
      if ((oy === "auto" || oy === "scroll") && el.scrollHeight > el.clientHeight + 1) return true;
    }
    return false;
  }
  function step() {
    var before = window.scrollY;
    window.scrollBy(0, v);
    v *= FRICTION;
    if (Math.abs(v) < 0.6 || window.scrollY === before) { v = 0; raf = 0; return; }
    raf = requestAnimationFrame(step);
  }
  addEventListener("wheel", function (ev) {
    tune();
    if (!BOOST || ev.ctrlKey || ev.shiftKey || ev.defaultPrevented || Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) return;
    var d = ev.deltaY * (ev.deltaMode === 1 ? 40 : ev.deltaMode === 2 ? innerHeight : 1);
    if (ev.deltaMode === 0 && Math.abs(d) < 50) return;   // a touchpad: small steps, it has its own momentum
    if (document.querySelector("dialog[open]") || ownScroller(ev.target)) return;
    ev.preventDefault();
    if (v && (v > 0) !== (d > 0)) v = 0;   // the other way: stop first
    v += d * BOOST;
    if (!raf) raf = requestAnimationFrame(step);
  }, {passive: false});
  ["mousedown", "keydown", "touchstart"].forEach(function (t) { addEventListener(t, function () { v = 0; }, {passive: true}); });
})();
