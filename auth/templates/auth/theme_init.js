(function () {
  var stored = null;
  try { stored = localStorage.getItem("symr_theme"); } catch (e) {}
  var dark = stored
    ? stored === "dark"
    : window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.setAttribute("data-bs-theme", dark ? "dark" : "light");
})();
