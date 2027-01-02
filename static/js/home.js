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

  // A song's plays by hour, under its rows: 24 bars from 5 am, the ones in its part of the
  // day in the brand colour, and a label where each part starts.
  const PARTS = [[0, "5 am"], [7, "12 pm"], [12, "5 pm"], [18, "11 pm"]];
  function hourBars(mark) {
    const draw = (name, attributes, parent) => {
      const node = document.createElementNS("http://www.w3.org/2000/svg", name);
      Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
      if (parent) parent.append(node);
      return node;
    };
    const hours = mark.dataset.hours.split(" ").map(Number);
    const [first, end] = mark.dataset.lit.split(" ").map(Number);
    const most = Math.max(...hours);
    const svg = draw("svg", { class: "tip-hours", width: 216, height: 58, "aria-hidden": "true" });
    hours.forEach((plays, i) => {
      // An hour with none keeps a sliver, so the day reads as 24 hours.
      const height = plays ? Math.max(3, (40 * plays) / most) : 1;
      const lit = i >= first && i < end;
      draw("rect", { x: i * 9 + 1, y: 42 - height, width: 7, height, class: lit ? "f-brand" : "f-track" }, svg);
    });
    PARTS.forEach(([i, label]) => {
      draw("text", { x: i * 9 + 1, y: 55, "font-size": 10 }, svg).textContent = label;
    });
    return svg;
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
    if (mark.dataset.hours) tip.append(hourBars(mark));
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

  // Keyboard: each chart is one tab stop, and the arrows walk its marks. Listened for on
  // `main`, since home_cards.js puts new cards in the page without loading it again.
  let walking = null; // {chart, marks, at}
  main.addEventListener("keydown", (event) => {
    const chart = event.target.closest("svg.chart");
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!chart || !step) return;
    if (!walking || walking.chart !== chart) {
      walking = { chart, marks: Array.from(chart.querySelectorAll("[data-tip]")), at: -1 };
    }
    const { marks, at } = walking;
    if (!marks.length) return;
    event.preventDefault();
    walking.at = at < 0 ? (step > 0 ? 0 : marks.length - 1) : (at + step + marks.length) % marks.length;
    show(marks[walking.at]);
  });
  main.addEventListener("focusin", (event) => {
    if (event.target.matches("[data-tip]:not(svg *)")) show(event.target);
  });
  main.addEventListener("focusout", (event) => {
    if (!event.target.matches("svg.chart, [data-tip]:not(svg *)")) return;
    walking = null;
    hide();
  });

  // The hero swaps its three tiles for a top five.
  const hero = main.querySelector(".hero");
  if (hero) {
    const side = hero.querySelector(".hero-side");
    const lists = Array.from(hero.querySelectorAll(".hero-list"));
    const name = hero.querySelector("[data-hero-list]");
    let closing = null;
    let still = null;
    let last = null; // where the mouse was last judged since it left the name: {x, y, away}
    let scrolled = -Infinity;
    const settle = () => {
      clearTimeout(closing);
      clearTimeout(still);
      last = null;
    };
    const open = (kind) => {
      settle();
      if (!lists.some((list) => list.dataset.list === kind)) return;
      lists.forEach((list) => { list.hidden = list.dataset.list !== kind; });
      hero.classList.add("listing");
      name.classList.toggle("open", name.dataset.heroList === kind);
    };
    const close = () => {
      settle();
      lists.forEach((list) => { list.hidden = true; });
      hero.classList.remove("listing");
      name.classList.remove("open");
    };
    const soon = () => { settle(); closing = setTimeout(close, 250); };

    // From the big name the mouse may be on its way to the list. It stays open only while the
    // mouse heads for it: not once it turns aside, stops, or the page scrolled from under it.
    // Heading for it is within 45 degrees of straight there: of each step of the way, at least
    // that share (its cosine) came off the distance. Just getting closer let a mouse going
    // almost straight up or down count. A step is 8 px, since one event's pixel or two has no
    // direction to speak of.
    // The cap is for a mouse passing that way by chance, and long enough for a slow hand or a
    // low sensitivity: 600 ms on a laptop's 1440 px, and a millisecond more per pixel up to a
    // second, since the way there grows until the hero stops growing, at about 1800.
    const STILL_MS = 150;
    const STEP_PX = 8;
    const HEADING = Math.cos(Math.PI / 4);
    const cap = () => Math.min(1000, Math.max(500, document.documentElement.clientWidth - 840));
    const distance = (event) => {
      const box = side.getBoundingClientRect();
      return Math.hypot(Math.max(box.left - event.clientX, 0, event.clientX - box.right),
                        Math.max(box.top - event.clientY, 0, event.clientY - box.bottom));
    };
    const leave = (event) => {
      if (event.pointerType === "touch") return;
      if (performance.now() - scrolled < STILL_MS) {
        close();
        return;
      }
      settle();
      last = { x: event.clientX, y: event.clientY, away: distance(event) };
      closing = setTimeout(close, cap());
      still = setTimeout(close, STILL_MS);
    };
    document.addEventListener("pointermove", (event) => {
      if (!last || event.pointerType === "touch") return;
      const moved = Math.hypot(event.clientX - last.x, event.clientY - last.y);
      if (moved < STEP_PX) return;
      const away = distance(event);
      if (last.away - away < HEADING * moved) {
        close();
        return;
      }
      last = { x: event.clientX, y: event.clientY, away };
      clearTimeout(still);
      still = setTimeout(close, STILL_MS);
    });
    window.addEventListener("scroll", () => {
      scrolled = performance.now();
      if (last) close();
    }, { passive: true });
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
      if (node.matches("[data-hero-list]")) node.addEventListener("pointerleave", leave);
    });
    side.addEventListener("pointerenter", settle);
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
    if (!grid) return; // the admin's pages have cards and no grid
    const most = parseFloat(getComputedStyle(main).getPropertyValue("--home-width"));
    const width = Math.min(most, document.documentElement.clientWidth - 24);
    grid.style.zoom = phone.matches ? String(width / 424) : "";
  };
  window.addEventListener("resize", () => { hide(); scale(); });
  scale();
})();
