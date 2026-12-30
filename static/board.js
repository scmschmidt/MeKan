// Board page behaviour: columns (add, rename, colour, move, delete) and cards
// (add, move, park in an area, delete, open). Moves, parking and deleting a
// card change the page first and then save ({pageFirst: true}); everything
// else waits for the reply.
"use strict";

const AREA_NAMES = { archive: "Archive", attic: "Attic", backlog: "Backlog" };

document.addEventListener("DOMContentLoaded", () => {
  const columns = document.getElementById("columns");
  columns.querySelectorAll(".column").forEach(initColumn);
  noLinkDrag(columns);

  // Column order: drag by the header.
  makeSortable(columns, ".column", ".column-header", (column, _container, index) => {
    save("/api/column/move", { column_id: column.dataset.id, index }, { pageFirst: true })
      .catch(() => {});
  });

  columns.addEventListener("click", onBoardClick);
  columns.addEventListener("change", (event) => {
    if (event.target.matches(".column-color")) {
      const column = event.target.closest(".column");
      updateColumn(column, column.querySelector(".column-name").textContent, event.target.value);
    }
  });
  setupAddColumn();
  initBoardSearch();
});

function initColumn(column) {
  makeSortable(column.querySelector(".cards"), ".card", null, (card, container, index) => {
    updateCounts();
    const columnId = container.closest(".column").dataset.id;
    save("/api/card/move", { card_id: card.dataset.id, column_id: columnId, index },
         { pageFirst: true }).catch(() => {});
  });
}

function updateCounts() {
  document.querySelectorAll(".column").forEach((column) => {
    column.querySelector(".column-count").textContent =
      column.querySelectorAll(".cards > .card").length;
  });
}

function onBoardClick(event) {
  const target = event.target;
  const column = target.closest(".column");
  const card = target.closest(".card");

  if (target.closest(".move-to") && card) {
    event.stopPropagation();
    openMenu(target.closest(".move-to"), Object.entries(AREA_NAMES).map(([area, label]) => ({
      label: `Move to ${label}`,
      action: () => parkCard(card, area, label),
    })));
  } else if (target.closest(".delete-card") && card) {
    if (confirm("Delete this card? This cannot be undone.")) {
      card.remove();
      updateCounts();
      save("/api/card/delete", { card_id: card.dataset.id }, { pageFirst: true }).catch(() => {});
    }
  } else if (card && !target.closest("a")) {
    openCard(card.dataset.id);
  } else if (target.closest(".add-card")) {
    addCard(column);
  } else if (target.closest(".column-menu-button")) {
    event.stopPropagation();
    const menu = column.querySelector(".column-menu");
    const wasHidden = menu.hidden;
    closeMenu();
    menu.hidden = !wasHidden;
  } else if (target.closest('[data-action="rename"]')) {
    closeMenu();
    renameColumn(column);
  } else if (target.closest('[data-action="delete"]')) {
    closeMenu();
    deleteColumn(column);
  }
}

// ---------------------------------------------------------------- cards

function parkCard(card, area, label) {
  if (!confirm(`Move this card to ${label}?`)) {
    return;
  }
  card.remove();
  updateCounts();
  save("/api/card/park", { card_id: card.dataset.id, area }, { pageFirst: true }).catch(() => {});
}

async function addCard(column) {
  const reply = await save("/api/card/create", { column_id: column.dataset.id }).catch(() => null);
  if (!reply) {
    return;
  }
  const card = fromHTML(reply.card_html);
  column.querySelector(".cards").appendChild(card);
  updateCounts();
  openCard(reply.card.id, { editTitle: true });
}

// ---------------------------------------------------------------- columns

/** An inline text input in place of an element; resolves with the text or null. */
function inlineInput(anchor, value) {
  return new Promise((resolve) => {
    const form = document.createElement("form");
    form.className = "inline-form";
    const input = document.createElement("input");
    input.type = "text";
    input.maxLength = 100;
    input.required = true;
    input.value = value;
    form.appendChild(input);
    anchor.hidden = true;
    anchor.after(form);
    input.focus();
    input.select();
    let done = false;
    const finish = (result) => {
      if (done) {
        return;
      }
      done = true;
      form.remove();
      anchor.hidden = false;
      resolve(result);
    };
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      finish(input.value.trim() || null);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        finish(null);
      }
    });
    input.addEventListener("blur", () => finish(null));
    // Clicks in the input must not start a column drag.
    form.addEventListener("mousedown", (event) => event.stopPropagation());
  });
}

async function renameColumn(column) {
  const label = column.querySelector(".column-name");
  const name = await inlineInput(label, label.textContent);
  if (name && name !== label.textContent) {
    updateColumn(column, name, column.querySelector(".column-color").value);
  }
}

/** Rename or recolour: waits for the reply, which brings the new column HTML. */
async function updateColumn(column, name, color) {
  const reply = await save("/api/column/update", { column_id: column.dataset.id, name, color })
    .catch(() => null);
  if (!reply) {
    column.querySelector(".column-color").value =
      rgbToHex(column.querySelector(".column-header").style.background);
    return;
  }
  replaceColumn(column, reply.column_html);
}

function replaceColumn(old, html) {
  const column = fromHTML(html);
  old.replaceWith(column);
  initColumn(column);
  noLinkDrag(column);
  colorDates(column);
  applyBoardSearch();
}

async function deleteColumn(column) {
  const name = column.querySelector(".column-name").textContent;
  if (!confirm(`Delete the column '${name}'?`)) {
    return;
  }
  const reply = await save("/api/column/delete", { column_id: column.dataset.id }).catch(() => null);
  if (reply) {
    column.remove();
  }
}

function setupAddColumn() {
  const button = document.getElementById("add-column");
  const form = document.getElementById("add-column-form");
  const input = form.querySelector("input");
  const close = () => {
    form.hidden = true;
    button.hidden = false;
    input.value = "";
  };
  button.addEventListener("click", () => {
    button.hidden = true;
    form.hidden = false;
    input.focus();
  });
  form.querySelector(".cancel").addEventListener("click", close);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      close();
    }
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = input.value.trim();
    if (!name) {
      return;
    }
    const reply = await save("/api/column/create", { name, color: "#dfe3e6" }).catch(() => null);
    if (reply) {
      const column = fromHTML(reply.column_html);
      document.getElementById("columns").appendChild(column);
      initColumn(column);
      close();
    }
  });
}

/** "rgb(1, 2, 3)" (how the browser reports a colour) to "#010203". */
function rgbToHex(rgb) {
  const parts = rgb.match(/\d+/g);
  if (!parts) {
    return "#dfe3e6";
  }
  return "#" + parts.slice(0, 3).map((n) => Number(n).toString(16).padStart(2, "0")).join("");
}
