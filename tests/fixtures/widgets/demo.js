(() => {
  ForgeWidgets.register("demo", {
    defaults: { n: 3 },
    validate(params) {
      if (!Number.isInteger(params.n) || params.n < 1) throw new Error("demo: n must be a positive integer");
    },
    mount(el, params, ctl) {
      const out = document.createElement("div");
      out.className = "demo-out";
      out.textContent = "n=" + params.n;
      el.appendChild(out);
      let k = 0;
      ctl.onStep(() => { k += 1; out.textContent = "n=" + params.n + " step " + k; });
      ctl.onPlay((playing) => { out.dataset.playing = String(playing); });
      return { destroy() { out.remove(); }, stepsCount: 2 };
    },
    math: { double: (x) => 2 * x },
  });
})();
