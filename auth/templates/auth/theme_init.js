(function () {
  var stored = null;
  // A signed-out page follows the system (home-new-look-F.md §4).
  if (!document.documentElement.hasAttribute("data-theme-system")) {
    try { stored = localStorage.getItem("symr_theme"); } catch (e) {}
  }
  var dark = stored
    ? stored === "dark"
    : window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.setAttribute("data-bs-theme", dark ? "dark" : "light");
})();
