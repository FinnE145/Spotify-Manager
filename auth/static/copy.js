// A copy button: puts the text of the element a button names (data-copy) on the
// clipboard. It decides nothing.
(function () {
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy]");
    if (!button) { return; }
    var source = document.querySelector(button.getAttribute("data-copy"));
    if (!source || !navigator.clipboard) { return; }
    navigator.clipboard.writeText(source.textContent.trim()).then(function () {
      button.lastChild.textContent = "Copied";
    });
  });
})();
