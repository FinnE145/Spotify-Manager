(function () {
  // Help popovers, created on first click: base.html defers the Bootstrap bundle,
  // so window.bootstrap does not exist yet when this runs at parse time.
  document.querySelectorAll("[data-help]").forEach(function (button) {
    button.addEventListener("click", function () {
      const popover = bootstrap.Popover.getOrCreateInstance(button, {
        content: button.dataset.help,
        trigger: "manual",
        placement: "bottom",
      });
      popover.toggle();
    });
  });

  const copy = document.getElementById("copy-redirect-uri");
  if (copy) {
    copy.addEventListener("click", function () {
      const field = document.getElementById("redirect-uri");
      navigator.clipboard.writeText(field.value);
    });
  }
})();
