(() => {
  function api(path, options) {
    return fetch(path, options).then((r) => r.json());
  }

  // ---------- exclude toggle (playlist detail header) ----------

  document.querySelectorAll("[data-exclude-toggle]").forEach((el) => {
    el.addEventListener("change", () => {
      const excluded = el.checked;
      api("/api/snapshot/exclude", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ playlist_ids: [el.dataset.playlistId], excluded }),
      }).catch(() => {
        el.checked = !excluded;
      });
    });
  });

  // ---------- excluded playlists (Library pulls) ----------
  // The list's Remove buttons and the Add control, both through the same endpoint
  // as the toggle above; the page reloads so the list and the table beside it
  // cannot disagree about what is excluded.

  const excludeError = document.getElementById("exclude-error");

  function setExcluded(button, playlistId, excluded) {
    if (excludeError) excludeError.hidden = true;
    button.disabled = true;
    api("/api/snapshot/exclude", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ playlist_ids: [playlistId], excluded }),
    })
      .then((data) => {
        if (data.error) throw new Error(data.detail || data.error);
        window.location.reload();
      })
      .catch((e) => {
        button.disabled = false;
        if (excludeError) {
          excludeError.hidden = false;
          excludeError.textContent = `Could not change that: ${e.message || e}`;
        }
      });
  }

  document.querySelectorAll("[data-exclude-set]").forEach((btn) => {
    btn.addEventListener("click", () => setExcluded(btn, btn.dataset.playlistId, false));
  });

  const excludeAddBtn = document.getElementById("exclude-add-btn");
  const excludeAddSelect = document.getElementById("exclude-add-select");
  if (excludeAddBtn && excludeAddSelect) {
    excludeAddBtn.addEventListener("click", () => {
      if (excludeAddSelect.value) setExcluded(excludeAddBtn, excludeAddSelect.value, true);
    });
  }

  // ---------- pull / refresh controls (index page) ----------

  const pullBtn = document.getElementById("pull-btn");
  const refreshBtn = document.getElementById("refresh-btn");
  const backfillBtn = document.getElementById("backfill-btn");
  const stopBtn = document.getElementById("snapshot-stop-btn");
  if (!pullBtn && !refreshBtn) return;

  const errorEl = document.getElementById("snapshot-error");
  const progressEl = document.getElementById("snapshot-progress");
  const progressFill = document.getElementById("snapshot-progress-fill");
  const progressLabel = document.getElementById("snapshot-progress-label");
  const requestsEl = document.getElementById("snapshot-requests");
  const hideUncapturableToggle = document.getElementById("hide-uncapturable-toggle");

  // ---------- uncapturable-playlist toggle ----------

  function applyUncapturableFilter() {
    const hide = hideUncapturableToggle && hideUncapturableToggle.checked;
    document.querySelectorAll("#playlist-table tbody tr[data-uncapturable]").forEach((row) => {
      row.hidden = hide;
    });
  }

  if (hideUncapturableToggle) {
    hideUncapturableToggle.addEventListener("change", applyUncapturableFilter);
  }

  function setField(name, value) {
    document.querySelectorAll(`[data-field="${name}"]`).forEach((el) => {
      // Same shape as roundtrip.js / history_import.js: the server renders
      // these with thousands separators, so a live update has to put them
      // back or the first poll silently strips them.
      el.textContent = typeof value === "number" ? value.toLocaleString() : value;
    });
    // Companion "s" spans, so a live-updated count doesn't leave "1 tracks".
    document.querySelectorAll(`[data-plural-for="${name}"]`).forEach((el) => {
      el.textContent = value === 1 ? "" : "s";
    });
  }

  function setFailingField(count) {
    setField("playlists_failing", count);
    const wrap = document.getElementById("playlists-failing-wrap");
    if (wrap) wrap.hidden = !count;
  }

  function setDateField(name, isoValue) {
    document.querySelectorAll(`[data-field="${name}"]`).forEach((el) => {
      if (isoValue) {
        el.dataset.datetime = isoValue;
        el.title = isoValue;
        el.textContent = formatRelativeTime(isoValue);
      } else {
        delete el.dataset.datetime;
        el.removeAttribute("title");
        el.textContent = "never";
      }
    });
  }

  // Tracked separately from `running` so the backfill button doesn't get
  // re-enabled at the end of a run that left nothing to backfill.
  let backfillPending = backfillBtn ? !backfillBtn.disabled : false;

  // Which action the running job is, so the terminal message can say
  // "Backfill finished" rather than "Pull finished" -- and, load-bearing,
  // so a backfill's failures are never offered the exclude button. The
  // server reports it (status.action), because a page that reloaded mid-run
  // or picked the run up from the Canvas page never saw it start; the local
  // value only covers the gap before the first poll returns.
  let lastAction = "pull";

  function setRunning(running) {
    if (pullBtn) pullBtn.disabled = running;
    if (refreshBtn) refreshBtn.disabled = running;
    if (backfillBtn) backfillBtn.disabled = running || !backfillPending;
    if (stopBtn) stopBtn.disabled = !running;
    progressEl.hidden = !running;
    requestsEl.hidden = !running;
  }

  function phaseLabel(status) {
    if (status.phase === "tracks") {
      let label = `Pulling tracks: ${status.run_done}/${status.run_total}`;
      if (status.current_playlist) label += ` (${status.current_playlist})`;
      return label;
    }
    if (status.phase === "backfill") {
      let label = `Backfilling tracks: ${status.run_done}/${status.run_total}`;
      if (status.current_playlist) label += ` (${status.current_playlist})`;
      return label;
    }
    if (status.phase === "liked_songs") return "Pulling Liked Songs…";
    return "Pulling playlists…";
  }

  function showDone(status) {
    progressLabel.hidden = false;
    progressLabel.textContent = "";
    errorEl.hidden = true; // terminal state is fully described here, not duplicated below

    // A backfill reuses this whole status/progress machinery, so the wording
    // follows whichever action was started rather than saying "Pull".
    const backfill = lastAction === "backfill";
    const noun = backfill ? "Backfill" : "Pull";
    const unit = backfill ? "track" : "playlist";
    // What *this run* captured, not what the library holds. run_done/run_total
    // are the run's own work list; playlists_pulled/playlists_total are
    // lifetime counts and would report ~the same "146 of 154" however little
    // the run actually did. Undefined when a run died before its work list
    // existed (rate-limited during the playlist-list fetch), which is why this
    // is guarded rather than assumed. Not meaningful for a backfill, which
    // counts tracks.
    const captureNote =
      backfill || typeof status.run_total !== "number" || status.run_total === 0
        ? null
        : `${status.run_done} of ${status.run_total} captured, ` +
          `${status.run_total - status.run_done} remaining`;

    if (status.error) {
      if (status.retry_at) {
        progressLabel.append(
          captureNote
            ? `Rate limited after ${captureNote}. Resume `
            : `${noun} failed: rate limited by Spotify. Retry `
        );
        progressLabel.appendChild(makeDateSpan(status.retry_at));
      } else {
        const summary = document.createElement("span");
        summary.textContent = `${noun} failed: ${status.error}`;
        progressLabel.appendChild(summary);
      }
      return;
    }

    const failed = status.failed_playlists || [];
    const summary = document.createElement("span");
    if (status.phase === "stopped") {
      // A deliberate stop is not a fault and must not read as one.
      summary.textContent = captureNote ? `Stopped after ${captureNote}.` : `${noun} stopped.`;
    } else {
      summary.textContent = failed.length
        ? `${noun} finished with ${failed.length} ${unit}(s) failed:`
        : `${noun} finished.`;
    }
    progressLabel.appendChild(summary);

    const reloadLink = document.createElement("a");
    reloadLink.href = "#";
    reloadLink.textContent = "Reload to see results";
    reloadLink.addEventListener("click", (e) => {
      e.preventDefault();
      window.location.reload();
    });

    if (failed.length) {
      const list = document.createElement("ul");
      failed.forEach((f) => {
        const li = document.createElement("li");
        li.textContent = `${f.name}: ${f.error}`;
        list.appendChild(li);
      });
      progressLabel.appendChild(list);
    }

    // Exclusion is a playlist-level flag, so it must never be offered for a
    // backfill's failures -- those entries carry track ids, not playlist ids.
    if (failed.length && !backfill) {
      const excludeBtn = document.createElement("button");
      excludeBtn.type = "button";
      const excludeLabel = `Exclude the ${failed.length} playlist${failed.length === 1 ? "" : "s"} that failed`;
      excludeBtn.textContent = excludeLabel;
      excludeBtn.addEventListener("click", () => {
        if (!window.confirm(`Exclude ${failed.length} playlist${failed.length === 1 ? "" : "s"} from future pulls?`)) {
          return;
        }
        // Visual feedback while the request is in flight, and hide the reload
        // link so it can't race the request and abort it via navigation.
        excludeBtn.disabled = true;
        excludeBtn.textContent = "Excluding…";
        reloadLink.hidden = true;
        api("/api/snapshot/exclude", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            playlist_ids: failed.map((f) => f.playlist_id),
            excluded: true,
          }),
        })
          .then(() => window.location.reload())
          .catch(() => {
            excludeBtn.disabled = false;
            excludeBtn.textContent = excludeLabel;
            reloadLink.hidden = false;
          });
      });
      progressLabel.appendChild(excludeBtn);
    }

    progressLabel.appendChild(reloadLink);
  }

  function poll() {
    api("/api/snapshot/status").then((status) => {
      setField("playlists_pulled", status.playlists_pulled);
      setField("playlists_total", status.playlists_total);
      setField("playlists_excluded", status.playlists_excluded);
      setField("playlists_stale", status.playlists_stale);
      setFailingField(status.playlists_failing);
      setField("live_memberships", status.live_memberships);
      setField("backfill_pending", status.backfill_pending);
      setField("requests", status.requests);
      setDateField("last_full_pull_at", status.last_full_pull_at);
      setDateField("last_refresh_at", status.last_refresh_at);
      // The next-refresh line, server-rendered, so a refresh that has just finished
      // moves it without a reload. Re-run the time pass over what was swapped in.
      const nextRefresh = document.getElementById("next-refresh");
      if (nextRefresh && status.next_refresh_html !== undefined) {
        nextRefresh.innerHTML = status.next_refresh_html;
        applyRelativeTimes(nextRefresh);
      }

      backfillPending = status.backfill_pending > 0;
      if (status.action) lastAction = status.action;
      setRunning(status.running);
      if (stopBtn) {
        stopBtn.disabled = !status.running || status.stopping;
        stopBtn.textContent = status.stopping ? "Stopping…" : "Stop";
      }

      if (status.running) {
        progressLabel.hidden = false;
        progressLabel.textContent = phaseLabel(status);
        const pct = status.run_total
          ? Math.round((status.run_done / status.run_total) * 100)
          : 0;
        progressFill.style.width = `${pct}%`;
        setTimeout(poll, 1000);
      } else if (status.finished_at) {
        showDone(status);
      }
    }).catch(() => {
      // Transient failure (e.g. dev server restart mid-pull) — keep polling.
      setTimeout(poll, 1000);
    });
  }

  function start(path, action) {
    lastAction = action;
    errorEl.hidden = true;
    api(path, { method: "POST" })
      .then((data) => {
        if (data.error) {
          errorEl.hidden = false;
          errorEl.textContent = data.error;
          return;
        }
        setRunning(true);
        poll();
      })
      .catch((e) => {
        errorEl.hidden = false;
        errorEl.textContent = `Request failed: ${e}. The dev server may have restarted. Try again.`;
      });
  }

  if (pullBtn) pullBtn.addEventListener("click", () => start("/api/snapshot/pull", "pull"));
  if (refreshBtn) refreshBtn.addEventListener("click", () => start("/api/snapshot/refresh", "refresh"));
  if (backfillBtn) backfillBtn.addEventListener("click", () => start("/api/snapshot/backfill", "backfill"));
  if (stopBtn) {
    stopBtn.addEventListener("click", () => {
      // Cooperative: stop waits for the current playlist (or track) to
      // finish and commit.
      stopBtn.disabled = true;
      stopBtn.textContent = "Stopping…";
      api("/api/snapshot/stop", { method: "POST" }).catch(() => {});
    });
  }

  // Pick up a run already going (e.g. kicked off from the Canvas page, or a
  // page reload mid-pull) -- the counter reconnects to its running total.
  api("/api/snapshot/status").then((status) => {
    if (status.running) {
      setField("requests", status.requests);
      if (status.action) lastAction = status.action;
      setRunning(true);
      poll();
    }
  });
})();
