(() => {
  // Home's hovers (docs/specs/home-new-look-F.md §11) and the phone's scaling. The server
  // drew everything; this only shows what each mark carries in data-tip. Names come from
  // Spotify, so text is only ever set as text.

  const tip = document.getElementById("tip");
  const main = document.querySelector(".home-main");
  if (!tip || !main) return;
  let owner = null;

  function hide() {
    if (owner) owner.classList.remove("marked");
    owner = null;
    tip.hidden = true;
  }

  function show(mark) {
    if (owner) owner.classList.remove("marked");
    owner = mark;
    mark.classList.add("marked");
    tip.replaceChildren(...mark.dataset.tip.split("\n").map((line, i) => {
      const row = document.createElement("div");
      if (!i) {
        row.className = "tip-title";
        row.textContent = line;
        return row;
      }
      row.className = "tip-row";
      const [label, value] = line.split("\t");
      const left = document.createElement("span");
      left.textContent = label;
      row.append(left);
      if (value !== undefined) {
        const right = document.createElement("span");
        right.className = "tip-value";
        right.textContent = value;
        row.append(right);
      }
      return row;
    }));
    tip.hidden = false;
    // Above the mark and centred on it, flipped below or shifted to stay in view.
    const box = mark.getBoundingClientRect();
    const size = tip.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const left = Math.max(8, Math.min(width - size.width - 8, box.left + box.width / 2 - size.width / 2));
    const top = box.top - size.height - 8 < 8 ? box.bottom + 8 : box.top - size.height - 8;
    tip.style.left = `${left + window.scrollX}px`;
    tip.style.top = `${top + window.scrollY}px`;
  }

  const marked = (node) => (node instanceof Element ? node.closest("[data-tip]") : null);

  main.addEventListener("pointerover", (event) => {
    if (event.pointerType === "touch") return;
    const mark = marked(event.target);
    if (mark) show(mark);
    else hide();
  });
  main.addEventListener("pointerleave", (event) => {
    if (event.pointerType !== "touch") hide();
  });

  // Touch: a tap shows a mark's tooltip and a tap anywhere else closes it.
  let touched = false;
  document.addEventListener("pointerdown", (event) => { touched = event.pointerType === "touch"; }, true);
  document.addEventListener("click", (event) => {
    if (!touched) return;
    const mark = marked(event.target);
    if (mark) show(mark);
    else hide();
  });

  // Keyboard: each chart is one tab stop, and the arrows walk its marks.
  main.querySelectorAll("svg.chart").forEach((chart) => {
    const marks = Array.from(chart.querySelectorAll("[data-tip]"));
    let at = -1;
    chart.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (step && marks.length) {
        event.preventDefault();
        at = at < 0 ? (step > 0 ? 0 : marks.length - 1) : (at + step + marks.length) % marks.length;
        show(marks[at]);
      }
    });
    chart.addEventListener("blur", () => { at = -1; hide(); });
  });
  main.querySelectorAll("[data-tip]:not(svg *)").forEach((node) => {
    node.addEventListener("focus", () => show(node));
    node.addEventListener("blur", hide);
  });

  // The hero swaps its three tiles for a top five.
  const hero = main.querySelector(".hero");
  if (hero) {
    const side = hero.querySelector(".hero-side");
    const lists = Array.from(hero.querySelectorAll(".hero-list"));
    const name = hero.querySelector("[data-hero-list]");
    let closing = null;
    const open = (kind) => {
      clearTimeout(closing);
      if (!lists.some((list) => list.dataset.list === kind)) return;
      lists.forEach((list) => { list.hidden = list.dataset.list !== kind; });
      hero.classList.add("listing");
      name.classList.toggle("open", name.dataset.heroList === kind);
    };
    const close = () => {
      clearTimeout(closing);
      lists.forEach((list) => { list.hidden = true; });
      hero.classList.remove("listing");
      name.classList.remove("open");
    };
    // Late enough to cross from the big name to the list without losing it.
    const soon = () => { clearTimeout(closing); closing = setTimeout(close, 250); };
    const kindOf = (node) => {
      if (node.matches("[data-hero-list]")) return node.dataset.heroList;
      const found = Array.from(node.classList).find((c) => c.startsWith("tile-"));
      return found && found.slice(5);
    };
    hero.querySelectorAll(".hero-tile, [data-hero-list]").forEach((node) => {
      node.addEventListener("pointerenter", (event) => {
        if (event.pointerType !== "touch") open(kindOf(node));
      });
      node.addEventListener("focusin", () => open(kindOf(node)));
      node.addEventListener("click", () => { if (touched) open(kindOf(node)); });
      if (node.matches("[data-hero-list]")) node.addEventListener("pointerleave", soon);
    });
    side.addEventListener("pointerenter", () => clearTimeout(closing));
    // At once: only the name has a gap to cross, so here a wait would just be lag.
    side.addEventListener("pointerleave", (event) => { if (event.pointerType !== "touch") close(); });
    side.addEventListener("focusout", (event) => { if (!side.contains(event.relatedTarget)) soon(); });
    document.addEventListener("click", (event) => {
      if (touched && !hero.contains(event.target)) close();
    });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
  }

  document.addEventListener("keydown", (event) => { if (event.key === "Escape") hide(); });

  // One across: the column is scaled evenly to the width, up to the stylesheet's --home-width.
  const grid = main.querySelector(".home-grid");
  const phone = window.matchMedia("(max-width: 919.98px)");
  const scale = () => {
    const most = parseFloat(getComputedStyle(main).getPropertyValue("--home-width"));
    const width = Math.min(most, document.documentElement.clientWidth - 24);
    grid.style.zoom = phone.matches ? String(width / 424) : "";
  };
  window.addEventListener("resize", () => { hide(); scale(); });
  scale();
})();
