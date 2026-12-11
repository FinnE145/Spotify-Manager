// The generations page's Remove buttons ask twice: the first click arms the button, the
// second sends the form. A reorder is undone by the opposite arrow and an add by a remove,
// but a remove also marks the playlist declined, which is why it is the one that asks.
(function () {
  document.querySelectorAll("form[data-two-step]").forEach(function (form) {
    var button = form.querySelector("button[type=submit]");
    var armed = false;
    var label = button.innerHTML;
    form.addEventListener("submit", function (event) {
      if (armed) return;
      event.preventDefault();
      armed = true;
      button.classList.replace("btn-outline-danger", "btn-danger");
      button.textContent = "Confirm";
      setTimeout(function () {
        armed = false;
        button.classList.replace("btn-danger", "btn-outline-danger");
        button.innerHTML = label;
      }, 4000);
    });
  });
})();
