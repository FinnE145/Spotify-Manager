// The bell (docs/specs/home-new-look-F.md §5.3): fetched after the page has
// painted, so no page waits for it. The html is rendered by the server from a
// template, never built here.
document.addEventListener("DOMContentLoaded", () => {
  const button = document.getElementById("bell-button");
  const menu = document.getElementById("bell-menu");
  const dot = document.getElementById("bell-dot");
  if (!button || !menu || !dot) return;

  const LABELS = { new: "New notifications", seen: "Notifications", none: "No notifications" };
  let state = null;

  const show = (next) => {
    state = next;
    dot.hidden = next === "none";
    // A disc while new, a ring once seen, so colour is not the only signal.
    dot.classList.toggle("is-new", next === "new");
    dot.classList.toggle("is-seen", next === "seen");
    button.setAttribute("aria-label", LABELS[next]);
  };

  const failed = () => {
    dot.hidden = true;
    menu.textContent = "";
    const note = document.createElement("p");
    note.className = "menu-note";
    note.textContent = "Could not load notifications.";
    menu.appendChild(note);
  };

  const markSeen = () => {
    if (state !== "new") return;
    fetch("/api/notifications/seen", { method: "POST" })
      .then((r) => { if (r.ok) show("seen"); })
      .catch(() => {});
  };

  fetch("/api/notifications")
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then((data) => {
      menu.innerHTML = data.html;
      show(data.dot);
      // Each form returns to the page it was submitted from.
      menu.querySelectorAll("input[name=next]").forEach((input) => {
        input.value = location.pathname + location.search;
      });
      if (window.applyRelativeTimes) window.applyRelativeTimes(menu);
      // Opened before this arrived: the rows are being looked at now.
      if (!menu.hidden) markSeen();
    })
    .catch(failed);

  menu.addEventListener("menu:open", markSeen);
});
