(() => {
  // Home's rotating cards (docs/specs/home-rest-G1.md §5 to §7, §11): the card menu, the
  // spotlights' popovers, drag, hidden cards and Reset layout. The server decides what is
  // on the page: after a change that moves a card the page is loaded again, at the same
  // scroll position. home.js is the tooltip and the phone's scaling.

  const main = document.querySelector(".home-main");
  if (!main) return;
  const grid = main.querySelector(".home-grid");
  const SCROLL_KEY = "symr_home_scroll";
  const ASK_KEY = "symr_home_ask";

  const saved = sessionStorage.getItem(SCROLL_KEY);
  if (saved !== null) {
    sessionStorage.removeItem(SCROLL_KEY);
    window.addEventListener("load", () => window.scrollTo(0, Number(saved)));
    window.scrollTo(0, Number(saved));
  }
  const reload = () => {
    sessionStorage.setItem(SCROLL_KEY, String(window.scrollY));
    window.location.reload();
  };

  async function post(url, body) {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try { data = await response.json(); } catch (error) { /* an error page */ }
    return { ok: response.ok, status: response.status, data };
  }

  // -- menus and popovers --------------------------------------------------------

  let open = null; // {button, box}
  const close = (focus) => {
    if (!open) return;
    open.box.hidden = true;
    open.button.setAttribute("aria-expanded", "false");
    if (focus) open.button.focus();
    open = null;
  };
  const show = (button, box) => {
    close(false);
    box.hidden = false;
    button.setAttribute("aria-expanded", "true");
    open = { button, box };
    const first = box.querySelector("textarea, button");
    if (first) first.focus();
  };

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") close(true);
    if (!open || !open.box.classList.contains("card-menu")) return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const items = Array.from(open.box.querySelectorAll("button"));
    const at = items.indexOf(document.activeElement);
    items[(at + step + items.length) % items.length].focus();
  });

  document.addEventListener("click", async (event) => {
    const target = event.target;
    const opener = target.closest("[data-menu-open]");
    if (opener) {
      const box = opener.parentElement.querySelector(".card-menu");
      if (open && open.box === box) close(false);
      else show(opener, box);
      return;
    }
    const asker = target.closest("[data-request-open]");
    if (asker) {
      const box = asker.parentElement.querySelector(".request-box");
      if (open && open.box === box) close(false);
      else show(asker, box);
      return;
    }
    const item = target.closest("[data-action]");
    if (item) {
      await act(item);
      return;
    }
    const spot = target.closest("[data-spot-action]");
    if (spot) {
      const section = spot.closest(".spot");
      const result = await post(`/api/home/card/${section.dataset.card}`, { action: spot.dataset.spotAction });
      if (result.ok || result.status === 409) reload();
      return;
    }
    if (open && !open.box.contains(target) && !open.button.contains(target)) close(false);
  });

  async function act(item) {
    const slot = item.closest(".slot");
    const action = item.dataset.action;
    const result = await post(`/api/home/card/${slot.dataset.card}`, { action });
    const note = slot.querySelector(".menu-note");
    if (result.ok && (action === "more" || action === "less")) {
      // The page doesn't change, so the menu says what it did and closes.
      note.textContent = action === "more" ? "Will show more often" : "Will show less often";
      note.hidden = false;
      setTimeout(() => { close(false); note.hidden = true; reload(); }, 1400);
      return;
    }
    if (result.ok || result.status === 409) reload();
    else if (note) {
      note.textContent = "That didn't work. Reload the page.";
      note.hidden = false;
    }
  }

  // -- Request a visual (§11) -------------------------------------------------------

  main.querySelectorAll(".request-box").forEach((form) => {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = form.querySelector("textarea");
      const status = form.querySelector(".request-status");
      const button = form.querySelector("button[type=submit]");
      button.disabled = true;
      const result = await post("/api/home/request", { text: text.value, card: form.closest(".spot").dataset.card });
      button.disabled = false;
      status.hidden = false;
      if (result.ok) {
        status.textContent = "Sent.";
        text.value = "";
      } else {
        status.textContent = result.data.detail || "That didn't send.";
      }
    });
  });

  // -- hidden cards and reset (§7) ------------------------------------------------

  const opener = document.getElementById("hidden-open");
  const hidden = document.getElementById("hidden-cards");
  if (opener) {
    opener.addEventListener("click", async () => {
      if (!hidden.hidden) {
        hidden.hidden = true;
        opener.setAttribute("aria-expanded", "false");
        return;
      }
      const response = await fetch("/api/home/hidden");
      if (!response.ok) return;
      // Our own server's rendered cards, every name escaped there, and the colours
      // their covers need.
      const data = await response.json();
      hidden.innerHTML = data.html;
      let style = document.getElementById("hidden-colours");
      if (!style) {
        style = document.head.appendChild(document.createElement("style"));
        style.id = "hidden-colours";
      }
      style.textContent = data.css;
      hidden.hidden = false;
      opener.setAttribute("aria-expanded", "true");
      hidden.scrollIntoView({ block: "nearest" });
    });
  }

  const reset = document.getElementById("reset-layout");
  let asking = null;
  reset.addEventListener("click", async () => {
    // Twice, as the site's other confirms do.
    if (!asking) {
      reset.textContent = "Reset layout?";
      reset.classList.add("asking");
      asking = setTimeout(() => {
        asking = null;
        reset.textContent = "Reset layout";
        reset.classList.remove("asking");
      }, 4000);
      return;
    }
    clearTimeout(asking);
    const result = await post("/api/home/reset");
    if (result.ok) reload();
  });

  // -- drag (§6) --------------------------------------------------------------------

  const desktop = window.matchMedia("(hover: hover) and (pointer: fine) and (min-width: 920px)");
  let drag = null;
  const movable = () => Array.from(grid.querySelectorAll(".slot[data-segment][data-card]"));
  const clearMarks = () => grid.querySelectorAll(".slot").forEach((s) => s.classList.remove("drop-before", "drop-after"));

  const stop = () => {
    if (!drag) return;
    if (drag.moving) {
      drag.slot.classList.remove("dragging");
      drag.slot.style.translate = "";
      document.body.classList.remove("is-dragging");
      clearMarks();
    }
    drag = null;
  };

  grid.addEventListener("pointerdown", (event) => {
    if (!desktop.matches || event.button !== 0 || event.pointerType === "touch") return;
    const slot = event.target.closest(".slot[data-segment][data-card]");
    if (!slot || event.target.closest("button, a, .card-menu, .ask-box")) return;
    // Or the press selects text and focuses the chart under it.
    event.preventDefault();
    drag = { slot, x: event.clientX, y: event.clientY + window.scrollY, moving: false, target: null };
  });

  document.addEventListener("pointermove", (event) => {
    if (!drag) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY + window.scrollY - drag.y;
    if (!drag.moving) {
      if (Math.hypot(dx, dy) < 6) return;
      drag.moving = true;
      close(false);
      drag.slot.classList.add("dragging");
      document.body.classList.add("is-dragging");
    }
    drag.slot.style.translate = `${dx}px ${dy}px`;
    clearMarks();
    drag.target = null;
    const over = document.elementFromPoint(event.clientX, event.clientY);
    const slot = over && over.closest(".slot[data-segment]");
    if (!slot || slot === drag.slot) return;
    // A curiosity doesn't move: a drop on one lands before the next card after it.
    const box = slot.getBoundingClientRect();
    const after = event.clientX > box.left + box.width / 2;
    drag.target = { slot, after };
    slot.classList.add(after ? "drop-after" : "drop-before");
  });

  document.addEventListener("keydown", (event) => { if (event.key === "Escape") stop(); });
  document.addEventListener("pointercancel", stop);
  document.addEventListener("pointerup", async () => {
    if (!drag) return;
    const { slot, moving, target } = drag;
    stop();
    if (!moving) return;
    // The drag ends in a click on whatever is under it: swallow that one.
    const swallow = (event) => { event.stopPropagation(); event.preventDefault(); };
    document.addEventListener("click", swallow, { capture: true, once: true });
    setTimeout(() => document.removeEventListener("click", swallow, true), 0);
    if (!target) return;
    const segment = target.slot.dataset.segment;
    // The order on screen is the CSS order, not the document's.
    const inOrder = movable()
      .filter((s) => s.dataset.segment === segment && s !== slot)
      .sort((a, b) => Number(getComputedStyle(a).order) - Number(getComputedStyle(b).order));
    const at = Number(getComputedStyle(target.slot).order);
    const next = inOrder.find((s) => {
      const order = Number(getComputedStyle(s).order);
      return target.after ? order > at : order >= at;
    });
    const result = await post("/api/home/move", {
      card: slot.dataset.card, before: next ? next.dataset.card : null, segment,
    });
    if (!result.ok) return;
    if (result.data.ask) sessionStorage.setItem(ASK_KEY, slot.dataset.card);
    reload();
  });

  // -- "Always show this card?" after a drop (§6) ------------------------------------

  const asked = sessionStorage.getItem(ASK_KEY);
  if (asked && main.dataset.askKeep === "1") {
    sessionStorage.removeItem(ASK_KEY);
    const slot = grid.querySelector(`.slot[data-card="${CSS.escape(asked)}"]`);
    if (slot) {
      const box = document.createElement("div");
      box.className = "popover-box ask-box";
      box.setAttribute("role", "dialog");
      box.innerHTML = '<p><b>Always show this card?</b></p><p class="muted">It will rotate out eventually otherwise.</p>'
        + '<label><input type="checkbox"> Don\'t ask again</label>'
        + '<div class="ask-actions"><button type="button" class="pill-button" data-answer="no">Not now</button>'
        + '<button type="button" class="solid" data-answer="yes">Always show</button></div>';
      slot.append(box);
      box.addEventListener("click", async (event) => {
        const answer = event.target.closest("[data-answer]");
        if (!answer) return;
        // The switch is saved with either button.
        if (box.querySelector("input").checked) {
          await fetch("/settings/home", { method: "POST", body: new URLSearchParams({ ask_keep: "0" }) });
        }
        if (answer.dataset.answer === "yes") {
          const result = await post(`/api/home/card/${asked}`, { action: "keep" });
          if (result.ok || result.status === 409) reload();
        } else {
          box.remove();
        }
      });
    }
  }
})();
