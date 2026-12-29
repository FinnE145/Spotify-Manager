// docs/specs/home-new-look-F.md §5: the navbar's menus, the banner slot and the
// scrolled look. Loaded by both page shells, so nothing here may depend on a
// page having any one of them. The account pages' policy admits it as 'self'.
document.addEventListener("DOMContentLoaded", () => {
  const nav = document.getElementById("navbar");
  if (!nav) return;

  // -- Menus: click to open, Escape or a click outside to close, focus kept in.
  let open = null; // {button, panel}

  // Behind an open sheet on a phone; the stylesheet shows it nowhere else.
  const scrim = document.createElement("div");
  scrim.className = "menu-scrim";
  scrim.hidden = true;
  document.body.append(scrim);
  const dim = () => { scrim.hidden = !open; };

  const focusables = (el) =>
    Array.from(el.querySelectorAll("a[href], button:not([disabled]), input, [tabindex='0']"))
      .filter((n) => n.offsetParent !== null);

  const close = (refocus) => {
    if (!open) return;
    const { button, panel } = open;
    open = null;
    panel.hidden = true;
    button.setAttribute("aria-expanded", "false");
    nav.classList.remove("sheet-open");
    dim();
    if (refocus) button.focus();
  };

  document.querySelectorAll("[data-menu]").forEach((button) => {
    const panel = document.getElementById(button.dataset.menu);
    if (!panel) return;
    button.addEventListener("click", () => {
      const reopen = !open || open.panel !== panel;
      close(false);
      if (!reopen) return;
      panel.hidden = false;
      button.setAttribute("aria-expanded", "true");
      open = { button, panel };
      nav.classList.toggle("sheet-open", nav.contains(panel));
      dim();
      panel.dispatchEvent(new CustomEvent("menu:open"));
      const first = focusables(panel)[0];
      if (first) first.focus();
    });
  });

  document.addEventListener("keydown", (e) => {
    if (!open) return;
    if (e.key === "Escape") {
      e.preventDefault();
      close(true);
    } else if (e.key === "Tab") {
      const items = focusables(open.panel);
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && (document.activeElement === first || !open.panel.contains(document.activeElement))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !open.panel.contains(document.activeElement))) {
        e.preventDefault();
        first.focus();
      }
    }
  });

  document.addEventListener("click", (e) => {
    // A click whose target has already left the document (a dismissed row) is
    // not "outside".
    if (!open || !e.target.isConnected) return;
    if (!open.panel.contains(e.target) && !open.button.contains(e.target)) close(false);
  });

  // -- The banner slot: the first notice shows, +n opens the rest.
  const slot = document.getElementById("banner-slot");
  const list = document.getElementById("notice-list");
  const more = document.getElementById("notice-more");

  const render = () => {
    const count = list.querySelectorAll(".notice").length;
    slot.hidden = count === 0;
    more.hidden = count < 2;
    more.textContent = "+" + (count - 1);
    more.setAttribute("aria-label", (count - 1) + " more notices");
    if (count < 2) {
      slot.classList.remove("open");
      more.setAttribute("aria-expanded", "false");
    }
    place();
  };

  // Under the bar when the space between the two halves is too narrow (§5.2);
  // below 1200px the stylesheet puts it there whatever this says.
  const place = () => {
    nav.classList.remove("banner-below");
    if (slot.hidden) return;
    const left = nav.querySelector(".topbar-left").getBoundingClientRect();
    const right = nav.querySelector(".topbar-right").getBoundingClientRect();
    if (right.left - left.right - 32 < 240) nav.classList.add("banner-below");
  };

  if (slot && list && more) {
    more.addEventListener("click", () => {
      const now = slot.classList.toggle("open");
      more.setAttribute("aria-expanded", String(now));
    });
    document.addEventListener("click", (e) => {
      if (slot.classList.contains("open") && e.target.isConnected && !slot.contains(e.target)) {
        slot.classList.remove("open");
        more.setAttribute("aria-expanded", "false");
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && slot.classList.contains("open")) {
        slot.classList.remove("open");
        more.setAttribute("aria-expanded", "false");
        more.focus();
      }
    });
    // Bootstrap fires this on the alert once it has removed it.
    document.addEventListener("closed.bs.alert", () => setTimeout(render, 0));
    window.addEventListener("resize", place);
    render();
  }

  // -- The search box, collapsed to an icon below 1200px.
  const toggle = document.getElementById("search-toggle");
  const input = document.getElementById("nav-search-input");
  if (toggle && input) {
    const search = (now) => {
      nav.classList.toggle("search-open", now);
      toggle.setAttribute("aria-expanded", String(now));
    };
    toggle.addEventListener("click", () => {
      const now = !nav.classList.contains("search-open");
      search(now);
      if (now) input.focus();
    });
    // Another menu's button is outside too, so only one is ever open.
    document.addEventListener("click", (e) => {
      if (!nav.classList.contains("search-open") || !e.target.isConnected) return;
      if (!input.form.contains(e.target) && !toggle.contains(e.target)) search(false);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && nav.classList.contains("search-open")) {
        search(false);
        toggle.focus();
      }
    });
  }

  // -- Frosted once the page scrolls; an immersive page never does.
  const scrolled = () => {
    nav.classList.toggle("scrolled", window.scrollY > 0 && !document.body.classList.contains("immersive"));
  };
  window.addEventListener("scroll", scrolled, { passive: true });
  scrolled();
});
