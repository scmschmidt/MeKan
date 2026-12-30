// Archive page behaviour (all three storage areas): tabs, search over all
// areas, "Show more", Move to… (another area or back to a column), delete,
// and opening a row in the read-only card dialog.
"use strict";

const AREA_LABELS = { archive: "Archive", attic: "Attic", backlog: "Backlog" };

const archive = {
  area: null,
  searchTimer: null,
  query: "",
};

document.addEventListener("DOMContentLoaded", () => {
  archive.area = document.getElementById("archive").dataset.area;

  const box = document.getElementById("search");
  box.addEventListener("input", () => {
    clearTimeout(archive.searchTimer);
    archive.searchTimer = setTimeout(runSearch, 300);
  });
  box.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !document.querySelector("dialog[open]")) {
      box.value = "";
      runSearch();
      box.blur();
    }
  });

  document.getElementById("area-more").addEventListener("click", () => showMore(false));
  document.getElementById("search-more").addEventListener("click", () => showMore(true));
  document.getElementById("archive").addEventListener("click", onRowClick);
});

// ---------------------------------------------------------------- search

async function runSearch() {
  const query = document.getElementById("search").value.trim();
  archive.query = query;
  const searching = query !== "";
  document.getElementById("tabs").hidden = searching;
  document.getElementById("area-view").hidden = searching;
  document.getElementById("search-view").hidden = !searching;
  if (!searching) {
    return;
  }
  const reply = await fetchJSON(`/api/search?q=${encodeURIComponent(query)}&offset=0`)
    .catch(() => null);
  if (!reply || archive.query !== query) {
    return;  // failed, or the user typed on in the meantime
  }
  const rows = document.getElementById("search-rows");
  rows.innerHTML = reply.rows_html;
  noLinkDrag(rows);
  document.getElementById("search-more").hidden = !reply.has_more;
  document.getElementById("search-empty").hidden = rows.children.length > 0;
}

/** Load the next rows. The offset is the number of rows on the page now,
 *  which already accounts for rows removed by moves and deletes. */
async function showMore(searching) {
  const rows = document.getElementById(searching ? "search-rows" : "area-rows");
  const offset = rows.querySelectorAll(".row").length;
  const url = searching
    ? `/api/search?q=${encodeURIComponent(archive.query)}&offset=${offset}`
    : `/api/area/${archive.area}?offset=${offset}`;
  const reply = await fetchJSON(url).catch(() => null);
  if (!reply) {
    return;
  }
  rows.insertAdjacentHTML("beforeend", reply.rows_html);
  document.getElementById(searching ? "search-more" : "area-more").hidden = !reply.has_more;
}

// ---------------------------------------------------------------- rows

function onRowClick(event) {
  const row = event.target.closest(".row");
  if (!row) {
    return;
  }
  if (event.target.closest(".move-to")) {
    event.stopPropagation();
    const from = row.dataset.area;
    const entries = Object.entries(AREA_LABELS)
      .filter(([area]) => area !== from)
      .map(([area, label]) => ({ label: `Move to ${label}`, action: () => moveRow(row, area) }));
    entries.push({ label: "Restore to column…", action: () => restoreRow(row) });
    openMenu(event.target.closest(".move-to"), entries);
  } else if (event.target.closest(".delete-card")) {
    if (confirm("Delete this card? This cannot be undone.")) {
      removeRow(row, null);
      save("/api/card/delete", { card_id: row.dataset.id }, { pageFirst: true }).catch(() => {});
    }
  } else if (!event.target.closest("a")) {
    openCard(row.dataset.id);
  }
}

/** Take a row off the page and fix the tab counts. */
function removeRow(row, toArea) {
  row.remove();
  changeCount(row.dataset.area, -1);
  if (toArea) {
    changeCount(toArea, +1);
  }
}

function changeCount(area, delta) {
  const label = document.querySelector(`.tab[data-area="${area}"] .tab-count`);
  label.textContent = Number(label.textContent) + delta;
}

function moveRow(row, area) {
  if (!confirm(`Move this card to ${AREA_LABELS[area]}?`)) {
    return;
  }
  removeRow(row, area);
  save("/api/card/park", { card_id: row.dataset.id, area }, { pageFirst: true }).catch(() => {});
}

function restoreRow(row) {
  const dialog = document.getElementById("restore-dialog");
  dialog.returnValue = "";
  dialog.addEventListener("close", async () => {
    if (dialog.returnValue !== "restore") {
      return;
    }
    const column_id = document.getElementById("restore-column").value;
    const reply = await save("/api/card/restore", { card_id: row.dataset.id, column_id })
      .catch(() => null);
    if (reply) {
      removeRow(row, null);
    }
  }, { once: true });
  dialog.showModal();
}
