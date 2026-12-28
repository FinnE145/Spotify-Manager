(() => {
  // Onboarding's pages (docs/specs/onboarding-AD1.md). One file, each part guarded by the
  // element it drives, so a page loads only what it has. The server decides everything:
  // this only paints what /setup/status says and saves a click here and there.

  // The redirect URI's copy button, and any other field marked data-copy-target.
  document.querySelectorAll("[data-copy-target]").forEach((button) => {
    button.addEventListener("click", () => {
      const field = document.getElementById(button.dataset.copyTarget);
      navigator.clipboard.writeText(field.value);
    });
  });

  // The time zone page: the browser's own zone, unless one was already confirmed
  // (home-new-look-F.md §7). Without this the default stays selected.
  const zone = document.querySelector("select[data-detect]");
  if (zone) {
    const here = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (Array.from(zone.options).some((o) => o.value === here)) zone.value = here;
  }

  function poll(url, onData, delay) {
    let timer = null;
    const tick = () => {
      fetch(url(), { headers: { Accept: "application/json" } })
        .then((r) => r.json())
        .then((data) => {
          if (data.done) {
            window.location.href = "/";
            return;
          }
          if (onData(data) !== false) timer = setTimeout(tick, delay);
        })
        .catch(() => { timer = setTimeout(tick, delay * 2); });
    };
    tick();
    return () => clearTimeout(timer);
  }

  // Page 8a: the import's progress, then the page again once it has ended.
  const historyBox = document.querySelector("[data-history-poll]");
  if (historyBox && historyBox.dataset.historyRunning === "1") {
    const bar = historyBox.querySelector("[data-history-bar]");
    const label = historyBox.querySelector("[data-history-label]");
    poll(() => historyBox.dataset.historyPoll, (data) => {
      const h = data.history;
      if (!h.running) {
        window.location.reload();
        return false;
      }
      const share = h.files_total ? h.files_done / h.files_total : 0;
      bar.style.width = `${Math.round(share * 100)}%`;
      label.textContent = `Importing, ${h.rows_read.toLocaleString()} plays read`;
      return true;
    }, 2000);
  }

  // Page 19: the bar fills from 0 over what was left when the page opened. The baseline is
  // the server's own figure from that first render, sent back on each poll.
  const wait = document.querySelector("[data-wait]");
  if (wait) {
    const bar = wait.querySelector("[data-wait-bar]");
    const label = wait.querySelector("[data-wait-label]");
    const first = wait.dataset.waitState;
    bar.style.width = "0%";
    if (first === "running" || first === "starting") {
      poll(
        () => `${wait.dataset.waitUrl}?baseline=${encodeURIComponent(wait.dataset.waitBaseline)}`,
        (data) => {
          const w = data.wait;
          // Standing in for pages 20 to 22, the page is done as soon as the list is in.
          const listIn = "waitList" in wait.dataset && w && w.listed;
          if (!w || listIn || w.state !== first && !(first === "starting" && w.state === "running")) {
            window.location.reload();
            return false;
          }
          bar.style.width = `${Math.round(w.shown * 100)}%`;
          label.textContent = w.job === "history_import" ? "Importing your export" : "Pulling your playlists";
          return true;
        },
        2000,
      );
    } else if (first === "rate_limited") {
      // The pull starts again by itself once the wait is over: look again every minute.
      poll(() => `${wait.dataset.waitUrl}?baseline=0`, (data) => {
        if (!data.wait || data.wait.state !== "rate_limited") {
          window.location.reload();
          return false;
        }
        return true;
      }, 60000);
    }
  }

  // Page 20: a preset or the custom field sends the form to the server, which ticks exactly
  // the playlists the pattern matches; ticking by hand only shows the warning for a
  // playlist the pattern fits and the person left out.
  const list = document.querySelector("[data-generation-list]");
  if (list) {
    const form = document.getElementById("setup-form");
    const apply = form.querySelector('button[name="action"][value="apply"]');
    form.querySelectorAll('input[name="pattern_choice"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        if (radio.value !== "custom") form.requestSubmit(apply);
      });
    });
    const custom = form.querySelector('input[name="custom_pattern"]');
    custom.addEventListener("input", () => { document.getElementById("preset-custom").checked = true; });
    list.querySelectorAll("li").forEach((item) => {
      const box = item.querySelector('input[type="checkbox"]');
      const warning = item.querySelector("[data-generation-warning]");
      box.addEventListener("change", () => {
        warning.hidden = !(item.dataset.matched === "1" && !box.checked);
      });
    });
  }
})();
