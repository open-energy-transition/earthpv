/* Keep the embedded interactive pages on the same theme as the site.
 *
 * The result pages (`src/earthpv/templates/pv_evidence_atlas.html`,
 * `pv_growth_atlas.html`, `src/earthpv/pose.py`) are standalone documents with no
 * light/dark switch of their own: they read `data-theme` off their own <html>, falling
 * back to `prefers-color-scheme`. Material's switch is separate and writes
 * `data-md-color-scheme` on <body>. Left alone, the two disagree the moment a reader
 * uses the site toggle without also changing the operating system preference -- a dark
 * page with a cream atlas glued into the middle of it.
 *
 * They are served from the same origin (docs/assets/interactive/), so this reaches into
 * each frame and sets `data-theme` directly. The evidence atlas and the pose page
 * observe that attribute themselves (a MutationObserver re-renders the SVG on change);
 * `pv_growth_atlas.html` still drives its recolour off a `#themeBtn` click handler, so
 * for that page only, `syncFrame` clicks the button instead of setting the attribute.
 */
(function () {
  "use strict";

  // Every frame that takes the site's theme: the `.embed` pages, and the PV Atlas pages
  // (`.page-full-bleed`, scripts/build_atlas_pages.py), which otherwise follow the system
  // and put a light atlas inside the dark site, the default since 2026-11-18.
  var THEMED = ".embed iframe, .page-full-bleed iframe";

  function siteWantsDark() {
    var scheme = document.body.getAttribute("data-md-color-scheme");
    if (scheme) return scheme === "slate";
    return true; // the site's default (mkdocs.yml lists the dark palette first)
  }

  function syncFrame(frame) {
    var doc;
    try {
      doc = frame.contentDocument;
    } catch (err) {
      return; // cross-origin, not one of ours
    }
    if (!doc || !doc.documentElement) return;

    var root = doc.documentElement;
    var pinned = root.getAttribute("data-theme");
    var want = siteWantsDark() ? "dark" : "light";

    // The frame's scrollbar is drawn by the browser, not by the page's CSS, so a page
    // that paints itself dark still gets a light scrollbar down the side of the panel.
    // The templates declare both of these; pages built before they did do not, and the
    // docs site copies whatever artifact is on disk, so set them here too. Measured in
    // Firefox 2026-08: `color-scheme` alone computes correctly on the frame's root and
    // still leaves the scrollbar light, so `scrollbar-color` is the one doing the work
    // -- keep both, since color-scheme is what form controls and the canvas read.
    root.style.colorScheme = want;
    root.style.scrollbarColor =
      want === "dark" ? "#4a3a1c #14100b" : "#c3b492 #ece4d2";
    // Same fallback the embedded pages use, evaluated in their own frame.
    var current =
      pinned ||
      (frame.contentWindow.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light");

    if (current === want) {
      // Already correct, but unpinned: pin it so a later OS change cannot desync the
      // frame from the site while the site stays on an explicit choice.
      if (!pinned) root.setAttribute("data-theme", want);
      return;
    }

    var btn = doc.getElementById("themeBtn");
    if (btn) btn.click();
    else root.setAttribute("data-theme", want); // page without a toggle of its own
  }

  function syncAll() {
    var frames = document.querySelectorAll(THEMED);
    for (var i = 0; i < frames.length; i++) syncFrame(frames[i]);
  }

  // An embed marked `.embed.fit` is sized to its own content instead of scrolling inside
  // the fixed 760 px box, for a page whose 3D view zooms on scroll and would otherwise
  // fight the frame's own scrolling (PVscope). The PV Atlas pages (`.page-full-bleed.fit`,
  // scripts/build_atlas_pages.py) are sized the same way, so the site page scrolls as one
  // and the switcher and tier banner scroll away above the map. It measures <body>, not
  // scrollHeight: scrollHeight never drops below the frame's current height, so a frame
  // sized that way can grow but never shrink back after the reader widens the window.
  // A map put in fullscreen leaves its page's flow, so <body> shrinks by the map while
  // the frame fills the screen anyway; resizing then would lose the reader's place on the
  // page when fullscreen ends, so the height is held until it does. The observer is
  // marked on the document, not the frame, so a frame that loads a new page is observed
  // again.
  function fitFrame(frame) {
    var doc;
    try {
      doc = frame.contentDocument;
    } catch (err) {
      return;
    }
    if (!doc || !doc.body || doc.location.href === "about:blank") return;
    var apply = function () {
      if (doc.fullscreenElement) return;
      var h = Math.ceil(doc.body.getBoundingClientRect().height);
      if (h > 0) frame.style.height = h + "px";
    };
    apply();
    if (!doc.pvFitObserved && frame.contentWindow.ResizeObserver) {
      doc.pvFitObserved = true;
      new frame.contentWindow.ResizeObserver(apply).observe(doc.body);
      doc.addEventListener("fullscreenchange", apply);
    }
  }

  // The bottom edge of Material's sticky header: the top of what a reader can see. Lower
  // at the top of the page, where the announcement bar sits above the header.
  function headerBottom() {
    var header = document.querySelector(".md-header");
    return header ? header.getBoundingClientRect().bottom : 0;
  }

  // Where the header's bottom edge rests once the page has scrolled past the announcement
  // bar: the height of the header itself, stuck to the top.
  function headerHeight() {
    var header = document.querySelector(".md-header");
    return header ? header.getBoundingClientRect().height : 0;
  }

  // The element of the atlas an anchor ("#quality") names, or null. An id the site page
  // itself holds is the browser's to scroll to, not this script's.
  function frameTarget(doc, hash) {
    var id = "";
    try {
      id = decodeURIComponent(String(hash || "").replace(/^#/, ""));
    } catch (err) {
      return null;
    }
    if (!id || document.getElementById(id)) return null;
    return doc.getElementById(id);
  }

  // Scroll the site page so `target`, in the atlas, sits just under the sticky header,
  // opening any closed <details> around it first. A target that is not drawn (a section
  // the country does not have) is left alone.
  function scrollToFrameTarget(frame, target, behavior) {
    for (var d = target.closest("details"); d; d = d.parentElement && d.parentElement.closest("details")) {
      d.open = true;
    }
    if (!target.getClientRects().length) return;
    var top = window.scrollY + frame.getBoundingClientRect().top +
      target.getBoundingClientRect().top - headerHeight() - 8;
    window.scrollTo({ top: Math.max(0, top), behavior: behavior });
  }

  // Each title of the atlas links to its own part of it (`a.title-link`, #quality,
  // #provinces, ...; owner, 2026-12-11), to share. The frame has no address bar, so a title
  // here links to this site page with that anchor (atlas-germany/#quality): "Copy link" on
  // a title gives the site's URL, and a click puts the anchor in the site's address bar.
  // `_top`, so a click this script does not take over still never opens the site inside
  // the frame.
  function pointTitleLinks(doc) {
    var here = location.href.split("#")[0];
    var links = doc.querySelectorAll("a.title-link");
    for (var i = 0; i < links.length; i++) {
      var href = links[i].getAttribute("href") || "";
      if (href.charAt(0) !== "#") continue;
      links[i].setAttribute("href", here + href);
      links[i].setAttribute("target", "_top");
    }
  }

  // A site page opened at an anchor of its atlas (atlas-germany/#quality) scrolls to that
  // part once the frame has loaded. The atlas is still drawing then (charts, tables, web
  // fonts), which moves the target down the frame, so the scroll is repeated as the frame
  // grows, for a few seconds or until the reader scrolls or clicks.
  function followHash(frame, doc) {
    var target = frameTarget(doc, location.hash);
    if (!target) return;
    var settled = false;
    var t0 = Date.now();
    var stop = function () {
      settled = true;
    };
    var events = ["wheel", "touchstart", "keydown", "mousedown"];
    for (var i = 0; i < events.length; i++) {
      window.addEventListener(events[i], stop, { once: true, passive: true });
      frame.contentWindow.addEventListener(events[i], stop, { once: true, passive: true });
    }
    var observer = null;
    var again = function () {
      if (settled || Date.now() - t0 > 6000) {
        if (observer) observer.disconnect();
        return;
      }
      scrollToFrameTarget(frame, target, "auto");
    };
    again();
    if (frame.contentWindow.ResizeObserver) {
      observer = new frame.contentWindow.ResizeObserver(again);
      observer.observe(doc.body);
    }
    if (doc.fonts && doc.fonts.ready) doc.fonts.ready.then(again);
    setTimeout(again, 1000);
    setTimeout(again, 3000);
  }

  // An anchor typed into the address bar, or a link to another part of the same atlas,
  // scrolls there as a page opened at it does.
  function onHashChange() {
    var atlases = document.querySelectorAll(".page-full-bleed.fit iframe");
    for (var i = 0; i < atlases.length; i++) {
      var doc;
      try {
        doc = atlases[i].contentDocument;
      } catch (err) {
        continue;
      }
      var target = doc && doc.body ? frameTarget(doc, location.hash) : null;
      if (target) scrollToFrameTarget(atlases[i], target, "smooth");
    }
  }

  // A frame sized to its content never scrolls, so the things the evidence atlas
  // (`src/earthpv/templates/pv_evidence_atlas.html`) does against its own viewport and
  // address bar are done against the site page's here.
  function bindAtlasFrame(frame) {
    var doc;
    try {
      doc = frame.contentDocument;
    } catch (err) {
      return;
    }
    if (!doc || !doc.body || doc.location.href === "about:blank" || doc.pvAtlasBound) return;
    doc.pvAtlasBound = true;

    // In-page links (the hero's "How the estimate is built" -> #method, the title links)
    // scroll the site page to their target, clear of the sticky header. Deferred one task
    // so the atlas's own handler has opened the <details> the link points at. A title's
    // anchor goes into the site's address bar, replaced rather than pushed, so Back still
    // leaves the page as it did before titles were links. A click with a modifier key is
    // the browser's (a title then opens the site page at that part in a new tab).
    doc.addEventListener("click", function (ev) {
      if (ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      var a = ev.target.closest ? ev.target.closest('a[href^="#"], a.title-link') : null;
      var href = a ? a.getAttribute("href") || "" : "";
      var at = href.indexOf("#");
      var id = "";
      try {
        id = at < 0 ? "" : decodeURIComponent(href.slice(at + 1));
      } catch (err) {
        return;
      }
      var target = id ? doc.getElementById(id) : null;
      if (!target) return;
      ev.preventDefault();
      if (a.classList.contains("title-link")) history.replaceState(history.state, "", "#" + id);
      setTimeout(function () {
        scrollToFrameTarget(frame, target, "smooth");
      }, 0);
    });

    var ready = function () {
      pointTitleLinks(doc);
      followHash(frame, doc);
    };
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", ready);
    else ready();

    // The shared tooltip (`showTip`) sits above the pointer and flips below it within
    // 150 px of the frame's top edge. The edge a reader sees is now the frame's top or
    // the header's bottom, whichever is lower, so the flip is decided again after every
    // move, before it paints (mutation observers run before rendering). A fullscreen map
    // covers the header, so there the frame's own edge is the one a reader sees.
    var tip = doc.getElementById("tip");
    if (tip && frame.contentWindow.MutationObserver) {
      new frame.contentWindow.MutationObserver(function () {
        var y = parseFloat(tip.style.top);
        if (isNaN(y)) return;
        var seen = doc.fullscreenElement ? 0 :
          Math.max(0, headerBottom() - frame.getBoundingClientRect().top);
        tip.classList.toggle("below", y - seen < 150);
      }).observe(tip, { attributes: true, attributeFilter: ["style"] });
    }
  }

  function attach() {
    var frames = document.querySelectorAll(THEMED);
    for (var i = 0; i < frames.length; i++) {
      var frame = frames[i];
      if (!frame.dataset.pvThemeBound) {
        frame.dataset.pvThemeBound = "1";
        frame.addEventListener("load", syncFrame.bind(null, frame));
        if (frame.closest(".embed.fit")) frame.addEventListener("load", fitFrame.bind(null, frame));
      }
      syncFrame(frame); // already loaded from cache, or a no-op before load
      if (frame.closest(".embed.fit")) fitFrame(frame);
    }

    // The PV Atlas pages: sized to the whole atlas (see fitFrame).
    var atlases = document.querySelectorAll(".page-full-bleed.fit iframe");
    for (var j = 0; j < atlases.length; j++) {
      var atlas = atlases[j];
      if (!atlas.dataset.pvFitBound) {
        atlas.dataset.pvFitBound = "1";
        atlas.addEventListener("load", fitFrame.bind(null, atlas));
        atlas.addEventListener("load", bindAtlasFrame.bind(null, atlas));
      }
      fitFrame(atlas);
      bindAtlasFrame(atlas);
    }
    if (atlases.length && !window.pvAtlasHashBound) {
      window.pvAtlasHashBound = true;
      window.addEventListener("hashchange", onHashChange);
    }

    // Material rewrites the attribute in place when the palette toggle is used. <body>
    // survives instant navigation, so bind the observer once rather than per page.
    if (!document.body.dataset.pvThemeObserved) {
      document.body.dataset.pvThemeObserved = "1";
      new MutationObserver(syncAll).observe(document.body, {
        attributes: true,
        attributeFilter: ["data-md-color-scheme"],
      });
    }
  }

  // `document$` is Material's per-page-load subject; it also fires once without
  // instant navigation, and guarding on it keeps this working if that feature is
  // switched on later.
  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(attach);
  } else if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", attach);
  } else {
    attach();
  }
})();
