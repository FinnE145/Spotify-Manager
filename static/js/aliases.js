(() => {
  // The round-trip's manual-alias picker, on Grouping and Aliases (advanced-mode-AF1.md
  // §3.3). One save for the whole table: saving row-by-row reloaded the page and threw
  // away every other selection made along the way.
  const reviewError = document.getElementById("review-error");
  const reviewSaveBtn = document.getElementById("review-save-btn");
  if (!reviewSaveBtn) return;

  const chosen = () =>
    [...document.querySelectorAll("[data-review-uri]")]
      .map((row) => {
        const select = row.querySelector("[data-review-select]");
        return select && select.value
          ? { requested_uri: row.dataset.reviewUri, track_id: select.value }
          : null;
      })
      .filter(Boolean);

  document.querySelectorAll("[data-review-select]").forEach((select) => {
    select.addEventListener("change", () => {
      reviewSaveBtn.disabled = chosen().length === 0;
    });
  });

  reviewSaveBtn.addEventListener("click", () => {
    const aliases = chosen();
    if (!aliases.length) return;
    reviewSaveBtn.disabled = true;
    reviewSaveBtn.textContent = "Saving…";
    reviewError.hidden = true;
    fetch("/api/roundtrip/alias", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ aliases }),
    })
      .then((r) => r.json())
      .then((data) => {
        if (data.error) throw new Error(data.detail || data.error);
        window.location.reload();
      })
      .catch((e) => {
        reviewError.hidden = false;
        reviewError.textContent = `Could not save: ${e.message || e}. Nothing was changed.`;
        reviewSaveBtn.disabled = false;
        reviewSaveBtn.textContent = "Save aliases";
      });
  });
})();
