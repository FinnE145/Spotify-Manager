// The Dark / Light / Auto control in the account menu
// (docs/specs/home-new-look-F.md §4).
//
// The *initial* value is not set here -- it is set by an inline script in the
// page's <head>, and that placement is load-bearing. An external file, even one
// loaded synchronously, leaves a window in which the document paints light
// before a stored dark choice lands. This file owns the control and follows a
// system change while on Auto.
//
// Three states, two stored values: "light" and "dark" are explicit choices, and
// the *absence* of the key means Auto, which follows the system.
document.addEventListener("DOMContentLoaded", () => {
  const control = document.getElementById("theme-toggle");
  if (!control) return;
  const root = document.documentElement;
  const system = window.matchMedia("(prefers-color-scheme: dark)");

  // localStorage throws outright in some privacy modes.
  const stored = () => {
    try { return localStorage.getItem("symr_theme"); } catch (e) { return null; }
  };
  let choice = stored() || "auto";

  const apply = () => {
    const dark = choice === "auto" ? system.matches : choice === "dark";
    root.setAttribute("data-bs-theme", dark ? "dark" : "light");
    control.querySelectorAll("[data-theme-choice]").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.themeChoice === choice));
    });
  };

  control.addEventListener("click", (e) => {
    const button = e.target.closest("[data-theme-choice]");
    if (!button) return;
    choice = button.dataset.themeChoice;
    // A failed *write* must still leave the page on the theme the click asked for.
    try {
      if (choice === "auto") localStorage.removeItem("symr_theme");
      else localStorage.setItem("symr_theme", choice);
    } catch (err) {}
    apply();
  });

  system.addEventListener("change", () => { if (choice === "auto") apply(); });
  apply();
});
