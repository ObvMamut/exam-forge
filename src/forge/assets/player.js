/* Forge lecture player. Plain ES2020, no dependencies, no network.
 * Defines window.ForgeWidgets (the widget registry) first, then drives the
 * one-step-at-a-time presentation from the JSON blob #lecture-data. */
(function () {
  "use strict";

  var registry = (window.ForgeWidgets = {
    registry: {},
    register: function (name, def) {
      this.registry[name] = def;
    },
    /* ---- words and numbers, shared by every widget.
     * A widget prints its words from a table {en: {key: template}, fr: {...}}; `labels`
     * renames any key; a template's {name} is a value or another label. */
    /* The table of `lang`, English for any other language. */
    words: function (table, lang) {
      return Object.prototype.hasOwnProperty.call(table, lang) ? table[lang] : table.en;
    },
    /* `tpl` with each {name} replaced by vars[name] (kept as is where vars has none). */
    fill: function (tpl, vars) {
      return String(tpl).replace(/\{(\w+)\}/g, function (m, k) { return vars[k] !== undefined ? vars[k] : m; });
    },
    /* The params every widget takes: lang "en"/"fr", decimal "."/",", and labels, an
     * object of strings whose keys are `keys`. Throws "<name>: <what is wrong>". */
    checkWords: function (name, p, keys) {
      var fail = function (msg) { throw new Error(name + ": " + msg); };
      if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") fail('lang must be "en" or "fr"');
      if (p.decimal !== undefined && p.decimal !== "." && p.decimal !== ",") fail('decimal must be "." or ","');
      if (p.labels == null) return;
      if (typeof p.labels !== "object" || Array.isArray(p.labels)) fail("labels must be an object");
      var unknown = Object.keys(p.labels).filter(function (k) { return keys.indexOf(k) < 0; });
      if (unknown.length) fail("unknown labels key(s) " + unknown.join(", ") + "; valid keys: " + keys.join(", "));
      Object.keys(p.labels).forEach(function (k) {
        if (typeof p.labels[k] !== "string") fail("labels." + k + " must be a string");
      });
    },
    /* The last step of a widget's number formatting: "." becomes "," with a decimal comma. */
    decimal: function (decimal) {
      return decimal === ","
        ? function (t) { return String(t).replace(/\./g, ","); }
        : function (t) { return String(t); };
    },
    /* `items` joined by ", ", or by " ; " where a decimal comma makes ", " ambiguous:
     * between two numbers (a digit before it, a digit or a sign and a digit after it). */
    join: function (items, decimal) {
      return items.reduce(function (acc, item, i) {
        var s = String(item);
        if (i === 0) return s;
        var between = decimal === "," && /\d$/.test(acc) && /^[-−+]?\d/.test(s);
        return acc + (between ? " ; " : ", ") + s;
      }, "");
    },
    /* Width in px of `text` set at `px` px in the font of `el` (`weight` optional):
     * widgets size their margins from their labels with it. */
    textWidth: function (text, px, el, weight) {
      if (this._ctx === undefined) {
        var canvas = document.createElement("canvas");
        this._ctx = (canvas && canvas.getContext && canvas.getContext("2d")) || null;
      }
      var ctx = this._ctx;
      if (!ctx) return 0.6 * px * String(text).length; // no canvas (a test DOM): an estimate
      var family = el && window.getComputedStyle ? window.getComputedStyle(el).fontFamily : "sans-serif";
      ctx.font = (weight || "normal") + " " + px + "px " + (family || "sans-serif");
      return ctx.measureText(String(text)).width;
    },
    /* Move every text of `svg` whose box crosses the viewBox back inside it (by a
     * translate, recomputed on each call). The margins come first; this catches a
     * label that moves with the data. Returns how many texts moved. */
    keepInside: function (svg, pad) {
      var m = svg && svg.getScreenCTM && svg.getScreenCTM();
      var vb = svg && svg.viewBox && svg.viewBox.baseVal;
      if (!m || !vb || !(vb.width > 0) || !(m.a > 0) || !(m.d > 0)) return 0;
      pad = (pad == null ? 1 : pad);
      var left = m.a * (vb.x + pad) + m.e, right = m.a * (vb.x + vb.width - pad) + m.e;
      var top = m.d * (vb.y + pad) + m.f, bottom = m.d * (vb.y + vb.height - pad) + m.f;
      var moved = 0;
      [].forEach.call(svg.querySelectorAll("text"), function (t) {
        if (!t.hasAttribute("data-fw-transform")) t.setAttribute("data-fw-transform", t.getAttribute("transform") || "");
        var own = t.getAttribute("data-fw-transform");
        if (own) t.setAttribute("transform", own); else t.removeAttribute("transform");
        var r = t.getBoundingClientRect();
        if (!(r.width > 0)) return;
        var dx = r.left < left ? left - r.left : r.right > right ? right - r.right : 0;
        var dy = r.top < top ? top - r.top : r.bottom > bottom ? bottom - r.bottom : 0;
        if (!dx && !dy) return;
        t.setAttribute("transform", "translate(" + dx / m.a + " " + dy / m.d + ")" + (own ? " " + own : ""));
        moved++;
      });
      return moved;
    },
  });

  var LABELS = {
    fr: {
      intuition: "Intuition", definition: "Définition", property: "Propriété",
      example: "Exemple", summary: "À retenir", formula: "Formule",
      derivation: "Démonstration", viz: "Visualisation", trap: "Piège",
      exam: "Annale", solution: "Correction", prev: "Précédent", next: "Suivant",
      playHint: "Espace\u202f: lecture / pause", of: "sur",
    },
    en: {
      intuition: "Intuition", definition: "Definition", property: "Property",
      example: "Example", summary: "Key points", formula: "Formula",
      derivation: "Derivation", viz: "Visualization", trap: "Pitfall",
      exam: "Past exam", solution: "Solution", prev: "Previous", next: "Next",
      playHint: "Space: play / pause", of: "of",
    },
  };

  /* A viz step's drawing is never shrunk below MIN_SCALE of its natural size, nor so far that
   * its smallest text falls under MIN_TEXT px on screen. From TWO_COLUMNS px of viewport
   * width, a step whose widget and caption do not fit in one column puts the drawing on the
   * left, the widget's controls on the right and the caption under one or the other. In one
   * column the drawing shrinks for at most CAPTION_LINES lines of caption; what is left
   * scrolls, with the ↓ cue. */
  var MIN_SCALE = 0.75;
  var MIN_TEXT = 10;
  var TWO_COLUMNS = 1100;
  var CAPTION_LINES = 2;
  var SCROLL_PART = 0.85; // of the stage's height, per press, on a step taller than the stage
  var data = null;
  var L = LABELS.en;
  var stage, bar, posEl, prevBtn, nextBtn, moreEl;
  var current = null; // { index, frag, view }
  var scrollGoal = null; // where a smooth scroll of the stage is heading
  var entering = false; // a step is being opened: it opens at its top
  var reducedMotion = false;

  function h(tag, cls, html) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (html != null) node.innerHTML = html;
    return node;
  }
  function text(tag, cls, str) {
    var node = h(tag, cls);
    node.textContent = str;
    return node;
  }
  /* Step html lives in <template id="frag-N"> elements; step data holds the N. */
  function H(ref) {
    var tpl = ref == null ? null : document.getElementById("frag-" + ref);
    return tpl ? tpl.innerHTML : "";
  }
  function toggleShown(node, on) {
    node.classList.toggle("shown", on);
  }

  /* ---------------------------------------------------------------- views
   * A view is { root, max(), apply(frag), activate(), deactivate() }.
   * frag runs 0..max(); each "next" press reveals one more fragment. */

  function frame(kind, label, sub) {
    var root = h("section", "step step-" + kind);
    var gutter = h("div", "gutter");
    gutter.appendChild(text("span", "kind", label));
    if (sub) gutter.appendChild(text("span", "sub", sub));
    var body = h("div", "body");
    root.appendChild(gutter);
    root.appendChild(body);
    return { root: root, gutter: gutter, body: body };
  }

  function staticView(root, max, apply) {
    return {
      root: root,
      max: function () { return max; },
      apply: apply || function () {},
      activate: function () {},
      deactivate: function () {},
    };
  }

  function titleView(step) {
    var root = h("section", "step step-title");
    var body = h("div", "body");
    body.appendChild(text("h1", "", step.title));
    body.appendChild(text("p", "subtitle", step.subtitle));
    root.appendChild(body);
    return staticView(root, 0);
  }

  function textView(step) {
    var f = frame("text kind-" + step.kind, L[step.kind] || step.kind);
    if (step.title) f.body.appendChild(text("h2", "", step.title));
    f.body.appendChild(h("div", "prose", H(step.html)));
    return staticView(f.root, 0);
  }

  function formulaView(step) {
    var f = frame("formula", L.formula);
    f.body.appendChild(text("h2", "", step.title));
    var plate = h("div", "plate", H(step.html));
    f.body.appendChild(plate);
    if (step.caption_html != null) f.body.appendChild(h("div", "prose caption", H(step.caption_html)));
    return staticView(f.root, step.parts - 1, function (frag) {
      for (var k = 0; k < step.parts; k++) {
        var nodes = plate.querySelectorAll(".fw-p" + k);
        for (var j = 0; j < nodes.length; j++) toggleShown(nodes[j], k <= frag);
      }
    });
  }

  function derivationView(step) {
    var f = frame("derivation", L.derivation);
    f.body.appendChild(text("h2", "", step.title));
    var list = h("ol", "lines");
    var items = step.lines.map(function (line) {
      var li = h("li", "line");
      li.appendChild(h("div", "tex", H(line.html)));
      if (line.why_html != null) li.appendChild(h("div", "why prose", H(line.why_html)));
      list.appendChild(li);
      return li;
    });
    f.body.appendChild(list);
    return staticView(f.root, items.length - 1, function (frag) {
      items.forEach(function (li, k) {
        toggleShown(li, k <= frag);
        if (k === frag) revealScroll(li);
      });
    });
  }

  function trapView(step) {
    var f = frame("trap", L.trap);
    f.body.appendChild(h("div", "prose", H(step.html)));
    return staticView(f.root, 0);
  }

  function examView(step) {
    var f = frame("exam", L.exam, step.source);
    f.body.appendChild(h("div", "prose prompt", H(step.prompt_html)));
    var sol = h("div", "solution");
    sol.appendChild(text("div", "solution-label", L.solution));
    var list = h("ol", "lines");
    var items = step.steps_html.map(function (html) {
      var li = h("li", "line");
      li.appendChild(h("div", "prose", H(html)));
      list.appendChild(li);
      return li;
    });
    sol.appendChild(list);
    f.body.appendChild(sol);
    return staticView(f.root, items.length, function (frag) {
      toggleShown(sol, frag > 0);
      items.forEach(function (li, k) {
        toggleShown(li, k < frag);
        if (k === frag - 1) revealScroll(li);
      });
    });
  }

  function vizView(step) {
    var f = frame("viz", L.viz);
    f.body.appendChild(text("h2", "", step.title));
    var box = h("div", "vizbox");
    var mountEl = h("div", "vizmount");
    box.appendChild(mountEl);
    f.body.appendChild(box);
    // the Space hint sits in the gutter, under the step's kind: the body keeps its height for the widget
    var hint = text("span", "sub hint", L.playHint);
    hint.hidden = true;
    f.gutter.appendChild(hint);
    var caption = step.caption_html != null ? h("div", "prose caption", H(step.caption_html)) : null;
    if (caption) f.body.appendChild(caption);

    var handle = null;
    var playFns = [];
    var stepFns = [];
    var playing = false;
    var shownFrag = 0;
    var stepsCount = 0;

    function fail(err) {
      console.error(err);
      mountEl.textContent = "";
      mountEl.appendChild(text("p", "viz-error", String((err && err.message) || err)));
    }

    function mountWidget() {
      unmountWidget();
      var def = registry.registry[step.widget];
      if (!def) return fail(new Error(step.widget + ": widget not loaded"));
      var params = Object.assign({}, def.defaults || {}, step.params || {});
      // widget UI text follows the lecture language unless the step sets its own
      // (normalised like the player's own labels: "fr-FR" -> "fr"; anything but en/fr -> "en", which widgets validate)
      if (!(step.params && step.params.lang)) {
        var wl = String((data && data.lang) || "").slice(0, 2).toLowerCase();
        params.lang = wl === "fr" ? "fr" : "en";
      }
      // every number a widget prints uses the lecture's decimal separator
      if (!(step.params && step.params.decimal)) params.decimal = (data && data.decimal) || ".";
      var ctl = {
        onPlay: function (fn) { playFns.push(fn); },
        onStep: function (fn) { stepFns.push(fn); },
        reducedMotion: reducedMotion,
      };
      try {
        if (def.validate) def.validate(params);
        handle = def.mount(mountEl, params, ctl) || null;
      } catch (err) {
        return fail(err);
      }
      stepsCount = (handle && handle.stepsCount | 0) || 0;
      shownFrag = 0;
      hint.hidden = playFns.length === 0;
      fitDrawing(true);
    }

    /* Room for the drawing (the widget's largest svg or canvas). `fresh` (mount, window
     * resize) starts from the widget's own size and picks the layout; otherwise, in one
     * column, the drawing only shrinks further, within its floor (a readout grew a line). */
    var natural = null; // the drawing in one column, unshrunk: { node, height, floor }
    function mainDrawing() {
      var best = null, area = 0;
      [].forEach.call(mountEl.querySelectorAll("svg, canvas"), function (d) {
        if (!d.parentNode || d.parentNode.tagName === "SPAN" || (d.parentNode.closest && d.parentNode.closest("svg"))) return;
        var r = d.getBoundingClientRect();
        if (r.width * r.height > area) { area = r.width * r.height; best = d; }
      });
      return best;
    }
    /* The smallest widget text on screen, in px (Infinity when the drawing has none). */
    function smallestText(d) {
      var min = Infinity;
      if (String(d.tagName).toLowerCase() !== "svg") return min;
      [].forEach.call(d.querySelectorAll("text"), function (t) {
        var m = t.getScreenCTM && t.getScreenCTM();
        var size = parseFloat(window.getComputedStyle(t).fontSize);
        if (m && size > 0 && t.getBoundingClientRect().width > 0) min = Math.min(min, size * Math.sqrt(m.a * m.a + m.b * m.b));
      });
      return min;
    }
    function height(d) { return d.getBoundingClientRect().height; }
    function shrink(d, ratio) {
      d.style.maxHeight = ratio >= 1 ? natural.max : Math.floor(natural.height * ratio) + "px";
    }
    function columns(d, on, beside) {
      // the drawing's ancestors inside the box step aside (display: contents) so that the
      // drawing, the widget's other blocks and the caption share one grid: the drawing on
      // the left, the widget's other blocks on the right, the caption under the drawing or,
      // `beside`, under the blocks
      var path = [];
      for (var n = d.parentNode; n && n !== box; n = n.parentNode) path.push(n);
      path.forEach(function (n) { n.classList.toggle("fw-flat", on); });
      d.classList.toggle("fw-drawing", on);
      f.root.classList.toggle("viz-2col", on);
      if (caption) (on ? box : f.body).appendChild(caption);
      var side = 0;
      path.forEach(function (n) {
        [].forEach.call(n.children, function (c) { if (c !== d && path.indexOf(c) < 0) side++; });
      });
      beside = !!(caption && beside);
      side = Math.max(1, side + (beside ? 1 : 0));
      d.style.gridRow = on ? "1 / span " + side : "";
      if (caption) {
        caption.style.gridRow = on ? String(beside ? side : side + 1) : "";
        caption.style.gridColumn = on ? (beside ? "2" : "1") : "";
      }
      // the last row beside the drawing takes what the drawing is taller than the blocks
      box.style.gridTemplateRows = on
        ? (side > 1 ? "repeat(" + (side - 1) + ", auto) " : "") + "minmax(0, 1fr)" + (caption && !beside ? " auto" : "")
        : "";
    }
    function fitDrawing(fresh) {
      if (!f.root.isConnected) return;
      var d = mainDrawing();
      if (!d) return;
      if (!natural || natural.node !== d) fresh = true;
      if (fresh) {
        if (!d.hasAttribute("data-fw-max")) d.setAttribute("data-fw-max", d.style.maxHeight || "");
        if (f.root.classList.contains("viz-2col")) columns(d, false);
        f.root.classList.remove("viz-wide");
        d.style.maxHeight = d.getAttribute("data-fw-max");
        var px = smallestText(d);
        if (px < MIN_TEXT) {
          // text too small even unshrunk: lift the drawing's height cap, then (a narrow
          // screen) let the step take the full width, its kind above it
          d.style.maxHeight = "none";
          px = smallestText(d);
          if (px < MIN_TEXT) {
            f.root.classList.add("viz-wide");
            px = smallestText(d);
          }
        }
        natural = {
          node: d, height: height(d), max: d.style.maxHeight,
          floor: Math.min(1, Math.max(MIN_SCALE, px < Infinity ? MIN_TEXT / px : 0)),
        };
      } else if (f.root.classList.contains("viz-2col")) {
        return; // two columns: the right one scrolls if it must
      }
      var over = overflow();
      if (over <= 1 || !(natural.height > 0)) return;
      var current = height(d);
      var fits = Math.min(1, (current - over - 2) / natural.height); // one column, everything on screen
      if (fresh && window.innerWidth >= TWO_COLUMNS) {
        // two columns, the caption under the drawing or beside it: the larger drawing with
        // everything on screen wins, one column included; failing that, the one that leaves
        // least below the stage's edge
        var best = null;
        [false, true].forEach(function (beside) {
          if (beside && !caption) return;
          columns(d, true, beside);
          d.style.maxHeight = "none"; // as tall as the stage allows, its width allowing
          var under = caption && !beside
            ? caption.getBoundingClientRect().height + (parseFloat(window.getComputedStyle(caption).marginTop) || 0)
            : 0;
          var room = stage.getBoundingClientRect().bottom - d.getBoundingClientRect().top - boxBottom() - under - 8;
          if (height(d) > room) d.style.maxHeight = Math.max(0, Math.floor(room)) + "px";
          var v = { beside: beside, ratio: height(d) / natural.height, rest: Math.max(0, overflow()), max: d.style.maxHeight };
          var fitsAll = v.rest <= 1;
          if (v.ratio >= natural.floor && (!best ||
              (fitsAll && (best.rest > 1 || v.ratio > best.ratio)) || (!fitsAll && best.rest > 1 && v.rest < best.rest))) best = v;
          columns(d, false);
          d.style.maxHeight = natural.max;
        });
        if (best && !(fits >= natural.floor && (best.rest > 1 || fits > best.ratio))) {
          columns(d, true, best.beside);
          d.style.maxHeight = best.max;
          return;
        }
      }
      if (fits >= natural.floor) return shrink(d, fits);
      // the floor holds: the drawing shrinks for at most CAPTION_LINES of caption, the rest scrolls
      var extra = 0;
      if (caption) {
        var line = parseFloat(window.getComputedStyle(caption).lineHeight) || 24;
        extra = Math.max(0, caption.getBoundingClientRect().height - CAPTION_LINES * line);
      }
      shrink(d, Math.max(natural.floor, Math.min(1, (current - Math.max(0, over - extra) - 2) / natural.height)));
    }
    function boxBottom() {
      var cs = window.getComputedStyle(box);
      return (parseFloat(cs.paddingBottom) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
    }
    function overflow() {
      var top = stage.getBoundingClientRect().top - stage.scrollTop, low = 0;
      [].forEach.call(f.body.children, function (c) {
        var r = c.getBoundingClientRect();
        if (r.height > 0) low = Math.max(low, r.bottom - top);
      });
      return low - stage.clientHeight;
    }
    var observer = window.ResizeObserver ? new ResizeObserver(function () { fitDrawing(false); }) : null;
    function onResize() { fitDrawing(true); }

    function unmountWidget() {
      if (handle && handle.destroy) {
        try { handle.destroy(); } catch (err) { console.error(err); }
      }
      handle = null;
      playFns = [];
      stepFns = [];
      playing = false;
      stepsCount = 0;
      shownFrag = 0;
      mountEl.textContent = "";
    }

    var view = {
      root: f.root,
      max: function () { return stepsCount; },
      apply: function (frag) {
        if (frag < shownFrag) mountWidget(); // widgets only move forward: replay
        while (shownFrag < frag) {
          shownFrag += 1;
          try {
            stepFns.forEach(function (fn) { fn(); });
          } catch (err) {
            stepFns = []; // the widget is broken: show why instead of drifting out of sync
            fail(err);
            break;
          }
        }
      },
      activate: function () {
        mountWidget();
        if (observer) observer.observe(f.body);
        window.addEventListener("resize", onResize);
      },
      deactivate: function () {
        if (observer) observer.disconnect();
        window.removeEventListener("resize", onResize);
        unmountWidget();
      },
      togglePlay: function () {
        if (!playFns.length) return false;
        playing = !playing;
        playFns.forEach(function (fn) { fn(playing); });
        return true;
      },
    };
    return view;
  }

  function revealScroll(node) {
    if (entering || reducedMotion || !node.scrollIntoView) return;
    node.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  var BUILDERS = {
    title: titleView, text: textView, formula: formulaView, derivation: derivationView,
    viz: vizView, trap: trapView, exam: examView,
  };

  /* ----------------------------------------------------------- navigation */

  function writeHash(index, frag) {
    var hash = "#" + (index + 1) + (frag ? "." + frag : "");
    if (location.hash === hash) return;
    try {
      history.replaceState(null, "", hash);
    } catch (err) {
      location.hash = hash;
    }
  }

  function updateChrome(index, frag, max) {
    var total = data.steps.length;
    var progress = total > 1 ? (index + (max ? frag / max : 0)) / (total - 1) : 1;
    bar.style.transform = "scaleX(" + Math.min(1, Math.max(0, progress)) + ")";
    bar.parentNode.setAttribute("aria-valuenow", String(Math.round(progress * 100)));
    updateMore();
  }

  /* ------------------------------------------------- a step taller than the stage
   * → / ↓ / Space / the next button reveal the step's fragments first, then scroll what
   * is left below by SCROLL_PART of the stage; ← / ↑ scroll back up before leaving the
   * step. While shown content is below the stage's edge, a fade with ↓ sits on that edge
   * and the step counter ends with " · ↓". */

  /* How far the shown content reaches below (dir > 0) or above (dir < 0) the stage's
   * visible part once the scroll under way ends, in px. */
  function rest(dir) {
    if (!current || !stage.getBoundingClientRect || !(stage.clientHeight > 0)) return 0;
    var pending = scrollGoal === null ? 0 : scrollGoal - stage.scrollTop;
    if (dir < 0) return Math.max(0, stage.scrollTop + pending);
    var body = current.view.root.querySelector(".body") || current.view.root;
    var low = -Infinity;
    var reach = function (e) {
      var r = e.getBoundingClientRect();
      if (r.height > 0) low = Math.max(low, r.bottom);
    };
    [].forEach.call(body.children, function (c) {
      if (c.classList.contains("lines") || c.classList.contains("solution")) {
        // fragments not shown yet take room but show nothing
        [].forEach.call(c.querySelectorAll(".line.shown, .solution.shown > .solution-label"), reach);
      } else reach(c);
    });
    if (low === -Infinity) return 0;
    return Math.max(0, Math.ceil(low - stage.getBoundingClientRect().top - pending - stage.clientHeight));
  }

  function scrollStage(dir) {
    var left = rest(dir);
    if (left <= 8) return false;
    var by = Math.min(left, Math.round(stage.clientHeight * SCROLL_PART));
    scrollGoal = (scrollGoal === null ? stage.scrollTop : scrollGoal) + dir * by;
    if (stage.scrollTo) stage.scrollTo({ top: scrollGoal, behavior: reducedMotion ? "auto" : "smooth" });
    else stage.scrollTop = scrollGoal;
    clearTimeout(scrollStage.timer);
    scrollStage.timer = setTimeout(function () { scrollGoal = null; updateMore(); }, 1200); // a scroll cut short
    updateMore();
    return true;
  }

  function updateMore() {
    if (!current || !posEl) return;
    var more = rest(1) > 8;
    var total = data.steps.length;
    posEl.textContent = current.index + 1 + " " + L.of + " " + total + (more ? " · ↓" : "");
    if (moreEl) moreEl.classList.toggle("on", more);
    prevBtn.disabled = current.index === 0 && current.frag === 0 && rest(-1) <= 8;
    nextBtn.disabled = current.index === total - 1 && current.frag === current.view.max() && !more;
  }

  function onStageScroll() {
    if (scrollGoal !== null && Math.abs(stage.scrollTop - scrollGoal) < 2) scrollGoal = null;
    if (onStageScroll.queued) return;
    onStageScroll.queued = true;
    (window.requestAnimationFrame || setTimeout)(function () {
      onStageScroll.queued = false;
      updateMore();
    });
  }

  /* Show step `index` at fragment `frag` (Infinity = fully revealed). */
  function show(index, frag, direction) {
    var total = data.steps.length;
    index = Math.min(total - 1, Math.max(0, index));
    if (!current || current.index !== index) {
      if (current) current.view.deactivate();
      var step = data.steps[index];
      var view = BUILDERS[step.type](step);
      stage.textContent = "";
      stage.classList.toggle("stage-viz", step.type === "viz");
      var dir = direction || 0;
      if (dir && !reducedMotion) view.root.classList.add(dir > 0 ? "enter-next" : "enter-prev");
      stage.appendChild(view.root);
      scrollGoal = null;
      stage.scrollTop = 0;
      if (dir && !reducedMotion) {
        void view.root.offsetWidth; // commit the start state, then let it transition
        view.root.classList.remove("enter-next", "enter-prev");
      }
      view.activate();
      current = { index: index, frag: 0, view: view };
      if (window.ResizeObserver) {
        // fonts, maths and widgets settle after the step opens: the ↓ cue follows
        show.observer = show.observer || new ResizeObserver(function () { updateMore(); });
        show.observer.disconnect();
        show.observer.observe(view.root);
      }
      entering = true; // the step opens at its top, whatever fragment it opens at
    }
    var max = current.view.max();
    frag = Math.min(Math.max(0, frag), max);
    try {
      current.view.apply(frag);
    } finally {
      entering = false;
    }
    current.frag = frag;
    updateChrome(index, frag, max);
    writeHash(index, frag);
  }

  function next() {
    if (!current) return;
    if (current.frag < current.view.max()) show(current.index, current.frag + 1);
    else if (scrollStage(1)) return;
    else if (current.index < data.steps.length - 1) show(current.index + 1, 0, 1);
  }

  function prev() {
    if (!current) return;
    if (current.frag > 0) show(current.index, current.frag - 1);
    else if (scrollStage(-1)) return;
    else if (current.index > 0) show(current.index - 1, Infinity, -1);
  }

  function fromHash() {
    var m = /^#(\d+)(?:\.(\d+))?$/.exec(location.hash);
    return m ? { index: parseInt(m[1], 10) - 1, frag: parseInt(m[2] || "0", 10) } : null;
  }

  /* Which keys does the focused element need for itself? Text entry keeps every
   * key; sliders and radios keep the arrows; buttons and checkboxes keep Space
   * (their activation key). Everything else, buttons included, leaves
   * navigation alone: after a click the focus stays on the button. */
  var NON_TEXT_INPUTS = ["range", "checkbox", "radio", "button", "submit", "reset", "image", "file", "color"];
  var ARROWS = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];

  function capturesKey(target, key) {
    if (!target || !target.tagName) return false;
    var tag = target.tagName;
    if (target.isContentEditable || tag === "TEXTAREA" || tag === "SELECT") return true;
    if (tag === "INPUT") {
      var type = String(target.type || "text").toLowerCase();
      if (NON_TEXT_INPUTS.indexOf(type) < 0) return true;
      if ((type === "range" || type === "radio") && ARROWS.indexOf(key) >= 0) return true;
    }
    // custom sliders (e.g. a draggable SVG point) move with the arrows too
    if (ARROWS.indexOf(key) >= 0 && target.getAttribute && target.getAttribute("role") === "slider") return true;
    return (key === " " || key === "Spacebar") && (tag === "BUTTON" || tag === "INPUT");
  }

  function isFormControl(target) {
    return Boolean(target && target.closest && target.closest("input, select, textarea, button, [contenteditable]"));
  }

  function onKey(event) {
    if (event.altKey || event.ctrlKey || event.metaKey || capturesKey(event.target, event.key)) return;
    switch (event.key) {
      case "ArrowRight": case "PageDown": case "ArrowDown":
        event.preventDefault(); next(); break;
      case "ArrowLeft": case "PageUp": case "ArrowUp":
        event.preventDefault(); prev(); break;
      case " ": case "Spacebar":
        event.preventDefault();
        if (!(current && current.view.togglePlay && current.view.togglePlay())) {
          if (!event.shiftKey) next(); else prev();
        }
        break;
      case "Home":
        event.preventDefault(); show(0, 0, -1); break;
      case "End":
        event.preventDefault(); show(data.steps.length - 1, Infinity, 1); break;
    }
  }

  function bindTouch() {
    var x0 = null;
    var y0 = null;
    document.addEventListener("touchstart", function (e) {
      if (e.touches.length !== 1 || isFormControl(e.target) || e.target.closest(".vizbox")) { x0 = null; return; }
      x0 = e.touches[0].clientX;
      y0 = e.touches[0].clientY;
    }, { passive: true });
    document.addEventListener("touchend", function (e) {
      if (x0 === null) return;
      var dx = e.changedTouches[0].clientX - x0;
      var dy = e.changedTouches[0].clientY - y0;
      x0 = null;
      if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(dy)) (dx < 0 ? next : prev)();
    }, { passive: true });
  }

  function start() {
    var blob = document.getElementById("lecture-data");
    data = JSON.parse(blob.textContent);
    // the player's own words; English for a language it has none for, like the widgets
    L = LABELS[String(data.lang || "en").slice(0, 2).toLowerCase()] || LABELS.en;
    var mq = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)");
    reducedMotion = Boolean(mq && mq.matches);

    stage = document.getElementById("stage");
    bar = document.getElementById("progress-bar");
    posEl = document.getElementById("position");
    prevBtn = document.getElementById("prev");
    nextBtn = document.getElementById("next");
    moreEl = document.getElementById("more");
    stage.addEventListener("scroll", onStageScroll, { passive: true });
    window.addEventListener("resize", function () { updateMore(); });
    prevBtn.setAttribute("aria-label", L.prev);
    nextBtn.setAttribute("aria-label", L.next);
    // blur after a click so the arrow keys keep navigating
    prevBtn.addEventListener("click", function () { prevBtn.blur(); prev(); });
    nextBtn.addEventListener("click", function () { nextBtn.blur(); next(); });
    document.addEventListener("keydown", onKey);
    window.addEventListener("hashchange", function () {
      var pos = fromHash();
      if (!pos) return;
      var index = Math.min(data.steps.length - 1, Math.max(0, pos.index));
      if (current && current.index === index && current.frag === pos.frag) return;
      show(index, pos.frag, current ? Math.sign(index - current.index) : 0);
    });
    bindTouch();

    var pos = fromHash() || { index: 0, frag: 0 };
    show(pos.index, pos.frag, 0);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
