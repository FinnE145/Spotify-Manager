// The sign-up form's slides (docs/specs/onboarding-AD1.md §3.1). One form, one POST: this only
// decides which section is showing. Nothing is sent before the privacy slide's submit, and
// the server checks everything again, so a skipped slide changes nothing.
(() => {
  const form = document.getElementById("signup-form");
  if (!form) return;

  const slides = {};
  form.querySelectorAll("[data-slide]").forEach((el) => { slides[el.dataset.slide] = el; });
  const premium = document.getElementById("premium");

  // Script is on: the checkbox gives way to Yes / No, and each slide gets its own buttons.
  form.querySelectorAll("[data-no-script]").forEach((el) => { el.hidden = true; });
  form.querySelectorAll("[data-script-only]").forEach((el) => { el.hidden = false; });
  premium.required = false;

  function show(name) {
    Object.entries(slides).forEach(([key, el]) => { el.hidden = key !== name; });
    const focus = slides[name].querySelector("input, button");
    if (focus) focus.focus();
  }

  // A slide's own fields must be valid before moving on (the browser's message, on that field).
  function valid(name) {
    return Array.from(slides[name].querySelectorAll("input")).every((input) => input.reportValidity());
  }

  form.querySelectorAll("[data-premium]").forEach((button) => {
    button.addEventListener("click", () => {
      premium.checked = button.dataset.premium === "yes";
      show(premium.checked ? "email" : "no_premium");
    });
  });
  form.querySelectorAll("[data-go]").forEach((button) => {
    button.addEventListener("click", () => show(button.dataset.go));
  });
  form.querySelectorAll("[data-next]").forEach((button) => {
    button.addEventListener("click", () => {
      const here = button.closest("[data-slide]").dataset.slide;
      if (!valid(here)) return;
      if (here === "password") {
        const again = document.getElementById("again");
        if (document.getElementById("password").value !== again.value) {
          again.setCustomValidity("The passwords don't match.");
          again.reportValidity();
          again.addEventListener("input", () => again.setCustomValidity(""), { once: true });
          return;
        }
      }
      show(button.dataset.next);
    });
  });

  // Enter on a slide that is not the last moves on instead of submitting early.
  form.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.target.tagName !== "INPUT") return;
    const next = event.target.closest("[data-slide]").querySelector("[data-next]");
    if (next) { event.preventDefault(); next.click(); }
  });

  // Agree hashes the password and sends the email, which takes a moment: say so, and keep it
  // from being pressed twice. Disabled a tick later, or the browser drops the button's own
  // agree=1 from what it sends (a disabled submitter is left out).
  form.addEventListener("submit", (event) => {
    const button = event.submitter;
    if (!button) return;
    setTimeout(() => {
      button.disabled = true;
      button.textContent = "Sending the code";
    }, 0);
  });

  // A server problem shows on the slide that owns the field; otherwise the first.
  show(slides[form.dataset.start] ? form.dataset.start : "premium");
})();
