(() => {
  // Home's rotating cards (docs/specs/home-rest-G1.md §5 to §7, §11): the card menu, the
  // spotlights' popovers, drag, hidden cards and Reset layout. The server decides what is
  // on the page: after a change its cards are fetched and put in place of these, so nothing
  // reloads and the page stays where it is. Everything in the grid is therefore replaced now
  // and then: listen on `grid` or `document`, never on something inside it. home.js is the
  // tooltip and the phone's scaling.

  const main = document.querySelector(".home-main");
  if (!main) return;
  const grid = main.querySelector(".home-grid");

  // The page's cards as the server has them now, in place of the ones shown.
  async function refresh(focusCard) {
    let page = null;
    try {
      const response = await fetch(window.location.pathname);
      // Signed out, or anything else that isn't home: let the browser go there.
      if (response.ok && !response.redirected) page = new DOMParser().parseFromString(await response.text(), "text/html");
    } catch (error) { /* offline: the load below says so */ }
    const fresh = page && page.querySelector(".home-grid");
    if (!fresh) {
      window.location.reload();
      return;
    }
    close(false);
    clearTimeout(asking);
    asking = null;
    const listing = !document.getElementById("hidden-cards").hidden;
    const top = window.scrollY;
    // The cards' orders and colours are in home's one style block.
    const style = page.head.querySelector("style");
    const old = document.head.querySelector("style");
    if (style && old) old.textContent = style.textContent;
    else if (style) document.head.append(document.importNode(style, true));
    document.getElementById("tip").hidden = true;
    grid.replaceChildren(...Array.from(fresh.children, (node) => document.importNode(node, true)));
    window.scrollTo(0, top);
    if (listing && !document.getElementById("hidden-open").disabled) await openHidden();
    const button = focusCard && grid.querySelector(`[data-card="${CSS.escape(focusCard)}"] [data-menu-open]`);
    if (button) button.focus({ preventScroll: true });
  }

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
    const items = Array.from(open.box.querySelectorAll("button:not([hidden])"));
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
      if (result.ok || result.status === 409) await refresh(section.dataset.card);
      return;
    }
    if (target.closest("#hidden-open")) {
      await toggleHidden();
      return;
    }
    if (target.closest("#reset-layout")) {
      await reset(target.closest("#reset-layout"));
      return;
    }
    if (open && !open.box.contains(target) && !open.button.contains(target)) close(false);
  });

  // A card kept or put back: nothing moves, so only its pin and menu change, and the count.
  function swapMenu(slot, html) {
    close(false);
    slot.querySelector(".card-menu").remove();
    slot.querySelector("[data-menu-open]").outerHTML = html;
    slot.querySelector(".ask-box")?.remove();
    slot.toggleAttribute("data-rotating", !slot.querySelector(".kept-pill"));
    const kept = grid.querySelectorAll(".kept-pill").length;
    const rotating = grid.querySelectorAll("[data-rotating]").length;
    grid.querySelector("[data-count]").textContent =
      `${kept.toLocaleString()} kept, ${rotating.toLocaleString()} rotating cards remaining`;
    slot.querySelector("[data-menu-open]").focus({ preventScroll: true });
  }

  async function act(item) {
    const slot = item.closest(".slot");
    const action = item.dataset.action;
    const moves = action === "hide" || action === "back";
    if (moves) {
      close(false);
      slot.classList.add("waiting");
    }
    const result = await post(`/api/home/card/${slot.dataset.card}`, { action });
    const note = slot.querySelector(".menu-note");
    if (result.ok && (action === "more" || action === "less")) {
      // The page doesn't change, so the menu says what it did, offers what is left, and closes.
      note.textContent = action === "more" ? "Will show more often" : "Will show less often";
      note.hidden = false;
      slot.querySelector('[data-action="more"]').hidden = !result.data.more;
      slot.querySelector('[data-action="less"]').hidden = !result.data.less;
      const menu = note.closest(".card-menu");
      setTimeout(() => {
        note.hidden = true;
        if (open && open.box === menu) close(true);
      }, 1400);
      return;
    }
    if (result.ok && result.data.menu) swapMenu(slot, result.data.menu);
    else if (result.ok || result.status === 409) await refresh(slot.dataset.card);
    else if (note) {
      slot.classList.remove("waiting");
      if (moves) show(slot.querySelector("[data-menu-open]"), slot.querySelector(".card-menu"));
      note.textContent = "That didn't work. Reload the page.";
      note.hidden = false;
    }
  }

  // -- Request a visual (§11) -------------------------------------------------------

  grid.addEventListener("submit", async (event) => {
    const form = event.target.closest(".request-box");
    if (!form) return;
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

  // -- hidden cards and reset (§7) ------------------------------------------------

  async function openHidden() {
    const response = await fetch("/api/home/hidden");
    if (!response.ok) return false;
    // Our own server's rendered cards, every name escaped there, and the colours
    // their covers need.
    const data = await response.json();
    const hidden = document.getElementById("hidden-cards");
    hidden.innerHTML = data.html;
    let style = document.getElementById("hidden-colours");
    if (!style) {
      style = document.body.appendChild(document.createElement("style"));
      style.id = "hidden-colours";
    }
    style.textContent = data.css;
    hidden.hidden = false;
    document.getElementById("hidden-open").setAttribute("aria-expanded", "true");
    return true;
  }

  async function toggleHidden() {
    const hidden = document.getElementById("hidden-cards");
    if (!hidden.hidden) {
      hidden.hidden = true;
      document.getElementById("hidden-open").setAttribute("aria-expanded", "false");
    } else if (await openHidden()) {
      hidden.scrollIntoView({ block: "nearest" });
    }
  }

  let asking = null;
  async function reset(button) {
    // Twice, as the site's other confirms do.
    if (!asking) {
      button.textContent = "Reset layout?";
      button.classList.add("asking");
      asking = setTimeout(() => {
        asking = null;
        button.textContent = "Reset layout";
        button.classList.remove("asking");
      }, 4000);
      return;
    }
    clearTimeout(asking);
    asking = null;
    const result = await post("/api/home/reset");
    if (result.ok) await refresh();
  }

  // -- drag (§6) --------------------------------------------------------------------

  const desktop = window.matchMedia("(hover: hover) and (pointer: fine) and (min-width: 920px)");
  let drag = null;
  const movable = () => Array.from(grid.querySelectorAll(".slot[data-segment][data-card]"));
  const clearMarks = () => grid.querySelectorAll(".slot").forEach((s) => s.classList.remove("drop-before", "drop-after"));

  const stop = () => {
    if (!drag) return;
    cancelAnimationFrame(drag.frame);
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

  // Near the top or bottom edge the page scrolls under the card: slowly where the zone starts,
  // faster towards the edge, and at the full speed past it. A spotlight can fill the window, so
  // without this a card could not cross one. The top edge is the bar's, which covers the page.
  const EDGE_PX = 140;
  const SLOWEST = 60; // pixels a second
  const FASTEST = 1600;
  const scrollSpeed = (y) => {
    const bar = document.getElementById("navbar");
    const top = bar ? Math.max(0, bar.getBoundingClientRect().bottom) : 0;
    const bottom = document.documentElement.clientHeight;
    const speed = (inside) => {
      const near = Math.min(1, Math.max(0, 1 - inside / EDGE_PX));
      return near && SLOWEST + (FASTEST - SLOWEST) * near * near;
    };
    return speed(bottom - y) - speed(y - top);
  };
  const edgeScroll = (now) => {
    if (!drag) return;
    // A frame that came late must not jump the page.
    const seconds = Math.min(now - drag.last, 50) / 1000;
    drag.last = now;
    const before = window.scrollY;
    // Whole pixels are all some browsers scroll by, so the rest waits for the next frame.
    drag.owed += scrollSpeed(drag.clientY) * seconds;
    const step = Math.trunc(drag.owed);
    drag.owed -= step;
    if (step) window.scrollBy({ top: step, behavior: "instant" });
    if (window.scrollY !== before) follow();
    drag.frame = requestAnimationFrame(edgeScroll);
  };

  document.addEventListener("pointermove", (event) => {
    if (!drag) return;
    drag.clientX = event.clientX;
    drag.clientY = event.clientY;
    if (!drag.moving) {
      if (Math.hypot(event.clientX - drag.x, event.clientY + window.scrollY - drag.y) < 6) return;
      drag.moving = true;
      close(false);
      drag.slot.classList.add("dragging");
      document.body.classList.add("is-dragging");
      drag.owed = 0;
      drag.last = performance.now();
      drag.frame = requestAnimationFrame(edgeScroll);
    }
    follow();
  });

  // The card under the pointer, and the line where it would land: after a move or a scroll.
  function follow() {
    const dx = drag.clientX - drag.x;
    const dy = drag.clientY + window.scrollY - drag.y;
    drag.slot.style.translate = `${dx}px ${dy}px`;
    clearMarks();
    drag.target = null;
    const over = document.elementFromPoint(drag.clientX, drag.clientY);
    const slot = over && over.closest(".slot[data-segment]");
    if (!slot || slot === drag.slot) return;
    // A curiosity doesn't move: a drop on one lands before the next card after it.
    const box = slot.getBoundingClientRect();
    const after = drag.clientX > box.left + box.width / 2;
    drag.target = { slot, after };
    slot.classList.add(after ? "drop-after" : "drop-before");
  }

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
    slot.classList.add("waiting");
    const result = await post("/api/home/move", {
      card: slot.dataset.card, before: next ? next.dataset.card : null, segment,
    });
    if (!result.ok && result.status !== 409) {
      slot.classList.remove("waiting");
      return;
    }
    await refresh();
    if (result.ok && result.data.ask) ask(slot.dataset.card);
  });

  // -- "Always show this card?" after a drop (§6) ------------------------------------

  function ask(key) {
    const slot = grid.querySelector(`.slot[data-card="${CSS.escape(key)}"]`);
    if (!slot) return;
    const box = document.createElement("div");
    box.className = "popover-box ask-box";
    box.setAttribute("role", "dialog");
    box.innerHTML = '<p><b>Always show this card?</b></p><p class="muted">It will rotate out eventually otherwise.</p>'
      + '<label><input type="checkbox"> Don\'t ask again</label>'
      + '<div class="ask-actions"><button type="button" class="pill-button" data-answer="no">Not now</button>'
      + '<button type="button" class="pill-button primary" data-answer="yes">Always show</button></div>';
    slot.append(box);
    box.addEventListener("click", async (event) => {
      const answer = event.target.closest("[data-answer]");
      if (!answer) return;
      // The switch is saved with either button.
      if (box.querySelector("input").checked) {
        await fetch("/settings/home", { method: "POST", body: new URLSearchParams({ ask_keep: "0" }) });
      }
      if (answer.dataset.answer === "yes") {
        const result = await post(`/api/home/card/${key}`, { action: "keep" });
        if (result.ok && result.data.menu) swapMenu(slot, result.data.menu);
        else if (result.ok || result.status === 409) await refresh(key);
      } else {
        box.remove();
      }
    });
  }
})();
