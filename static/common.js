// MeKan browser code shared by all pages: the save chain, the error banner,
// drag and drop, date colours, the board search, and small menus.
// Plain JavaScript, no libraries.
"use strict";

// ------------------------------------------------------------------ save

// The data version this tab knows. Every change sends it; every reply brings
// the new one. A mismatch gives 409 (another tab changed the board).
let mekanVersion = document.querySelector('meta[name="mekan-version"]').content;

// All saves run one after another: two quick saves must not carry the same
// version, and a field save must be built from the state after the previous
// reply. `saveChain` is the promise of the last queued save.
let saveChain = Promise.resolve();
// Set after a failure that leaves the page out of step with the server.
// From then on every save is refused without a request, until a reload.
let saveStopped = false;

/**
 * Send one change. `body` is an object, or a function that returns one; the
 * function runs only after the previous save finished, so it sees the state
 * after the previous reply. `options.pageFirst` marks a change the page has
 * already shown (card drag, column drag, park, delete): if it fails, the page
 * no longer matches the server, so the chain stops.
 * Resolves with the reply, or rejects (after showing the banner).
 */
function save(path, body, options = {}) {
  const run = async () => {
    if (saveStopped) {
      throw new Error("Saving is stopped; reload the page.");
    }
    const data = typeof body === "function" ? body() : body;
    let response;
    try {
      response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-MeKan": "1" },
        body: JSON.stringify(Object.assign({}, data, { version: mekanVersion })),
      });
    } catch (err) {
      saveStopped = true;
      showBanner("MeKan cannot be reached.", true);
      throw err;
    }
    let reply = null;
    try {
      reply = await response.json();
    } catch (err) {
      reply = null;  // not JSON (for example a proxy error page)
    }
    if (response.ok) {
      mekanVersion = reply.version;
      return reply;
    }
    const message = (reply && reply.error) || `Error ${response.status}`;
    const fatal = response.status === 409 || response.status >= 500 || options.pageFirst;
    if (fatal) {
      saveStopped = true;
    }
    showBanner(message, fatal);
    throw new Error(message);
  };
  const result = saveChain.then(run);
  // The next save waits for this one, but does not inherit its failure.
  saveChain = result.catch(() => {});
  return result;
}

/** Read-only request for JSON (GET). Shows the banner on failure. */
async function fetchJSON(url) {
  let response;
  try {
    response = await fetch(url);
  } catch (err) {
    showBanner("MeKan cannot be reached.", true);
    throw err;
  }
  const reply = await response.json().catch(() => null);
  if (!response.ok) {
    const message = (reply && reply.error) || `Error ${response.status}`;
    showBanner(message, false);
    throw new Error(message);
  }
  return reply;
}

/** Show a message in the error banner, optionally with a Reload button. */
function showBanner(message, withReload) {
  const banner = document.getElementById("banner");
  banner.querySelector(".banner-text").textContent = message;
  const reload = document.getElementById("banner-reload");
  reload.hidden = !withReload;
  reload.onclick = () => location.reload();
  banner.hidden = false;
}

function hideBanner() {
  document.getElementById("banner").hidden = true;
}

/** One element from an HTML string (server-rendered partials). */
function fromHTML(html) {
  const template = document.createElement("template");
  template.innerHTML = html.trim();
  return template.content.firstElementChild;
}

/** Links inside draggable things must not start their own drag. */
function noLinkDrag(root) {
  root.querySelectorAll("a").forEach((a) => { a.draggable = false; });
}

// --------------------------------------------------------- drag and drop

// The drag in progress: the item, its selector (which lists accept it),
// and where it came from (to put it back if the drag is cancelled).
// getData() is empty during dragover, so the item is kept here instead.
let currentDrag = null;

/**
 * Native HTML5 drag and drop for one list. Lists that use the same
 * `itemSelector` exchange items (cards between columns). The item moves on
 * the page while the mouse moves; on drop, `onDrop(item, container, index)`
 * is called, where `index` is the item's position in the list after it was
 * taken out of its old place (the rule of move_card and move_column).
 *
 * Browser pitfalls handled here:
 * - Only the handle is draggable when `handleSelector` is given, because
 *   Firefox blocks text selection inside a draggable parent.
 * - `dragover` must call preventDefault, or the drop is refused.
 * - Firefox starts a drag only if dragstart calls setData.
 * - A card's drag events must not reach its column (stopPropagation).
 * - Links get draggable=false (noLinkDrag), so dragging a title link
 *   moves the card.
 * - Moving the item itself instead of highlighting a drop zone avoids the
 *   flicker of dragenter/dragleave on child elements.
 */
function makeSortable(container, itemSelector, handleSelector, onDrop) {
  const horizontal = getComputedStyle(container).flexDirection === "row" &&
    getComputedStyle(container).display.includes("flex");

  container.addEventListener("dragstart", (event) => {
    const item = event.target.closest(itemSelector);
    if (!item || item.parentElement !== container) {
      return;
    }
    if (handleSelector && !event.target.closest(handleSelector)) {
      return;
    }
    event.stopPropagation();
    currentDrag = { item, selector: itemSelector, from: container,
                    next: item.nextSibling, dropped: false, onDrop };
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", "");
    // Add the class after the browser took the drag image.
    requestAnimationFrame(() => item.classList.add("dragging"));
  });

  container.addEventListener("dragover", (event) => {
    if (!currentDrag || currentDrag.selector !== itemSelector) {
      return;  // not ours; let an outer list (the columns) handle it
    }
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = "move";
    const before = itemAtPointer(container, itemSelector, event, horizontal);
    if (before === null) {
      if (container.lastElementChild !== currentDrag.item) {
        container.appendChild(currentDrag.item);
      }
    } else if (before !== currentDrag.item && before.previousElementSibling !== currentDrag.item) {
      container.insertBefore(currentDrag.item, before);
    }
  });

  container.addEventListener("drop", (event) => {
    if (!currentDrag || currentDrag.selector !== itemSelector) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    currentDrag.dropped = true;
  });
}

/** The first item whose middle lies after the pointer, or null (append). */
function itemAtPointer(container, itemSelector, event, horizontal) {
  const pointer = horizontal ? event.clientX : event.clientY;
  for (const item of container.children) {
    if (!item.matches(itemSelector) || item === currentDrag.item) {
      continue;
    }
    const box = item.getBoundingClientRect();
    const middle = horizontal ? box.left + box.width / 2 : box.top + box.height / 2;
    if (pointer < middle) {
      return item;
    }
  }
  return null;
}

// dragend fires on the dragged item, wherever it is now, so it is handled once
// for the whole document.
document.addEventListener("dragend", () => {
  if (!currentDrag) {
    return;
  }
  const drag = currentDrag;
  currentDrag = null;
  drag.item.classList.remove("dragging");
  const container = drag.item.parentElement;
  const moved = container !== drag.from || drag.item.nextSibling !== drag.next;
  if (!drag.dropped) {
    // Cancelled (Esc or dropped outside): put it back.
    drag.from.insertBefore(drag.item, drag.next);
    return;
  }
  if (moved) {
    const siblings = Array.from(container.children).filter((el) => el.matches(drag.selector));
    drag.onDrop(drag.item, container, siblings.indexOf(drag.item));
  }
});

// ------------------------------------------------------------ date colours

/**
 * Colour the date labels: yellow (`soon`) on the day before, red (`due`) on
 * the day and after. Compared with the local date of this computer.
 */
function colorDates(root = document) {
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  root.querySelectorAll(".date-label[data-date]").forEach((label) => {
    const [y, m, d] = label.dataset.date.split("-").map(Number);
    const days = Math.round((new Date(y, m - 1, d) - today) / 86400000);
    label.classList.toggle("due", days <= 0);
    label.classList.toggle("soon", days === 1);
  });
}

// A tab that was hidden overnight is correct when the user comes back.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    colorDates();
  }
});

// ------------------------------------------------------------ board search

/** Fade every card whose search text lacks the query. */
function applyBoardSearch() {
  const query = document.getElementById("search").value.trim().toLowerCase();
  document.querySelectorAll(".card").forEach((card) => {
    card.classList.toggle("faded", query !== "" && !card.dataset.search.includes(query));
  });
}

function initBoardSearch() {
  const box = document.getElementById("search");
  box.addEventListener("input", applyBoardSearch);
  box.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !document.querySelector("dialog[open]")) {
      box.value = "";
      applyBoardSearch();
      box.blur();
    }
  });
}

// "/" puts the cursor into the search box (unless the user is typing).
document.addEventListener("keydown", (event) => {
  const box = document.getElementById("search");
  if (!box || event.key !== "/" || document.querySelector("dialog[open]")) {
    return;
  }
  const tag = document.activeElement && document.activeElement.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
    return;
  }
  event.preventDefault();
  box.focus();
});

// ------------------------------------------------------------ menus

let openMenuElement = null;

/**
 * A small menu below `anchor` with buttons for `entries` ({label, action}).
 * It closes on a choice, a click elsewhere, or Esc.
 */
function openMenu(anchor, entries) {
  closeMenu();
  const menu = document.createElement("div");
  menu.className = "menu";
  for (const entry of entries) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = entry.label;
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      closeMenu();
      entry.action();
    });
    menu.appendChild(button);
  }
  anchor.parentElement.appendChild(menu);
  openMenuElement = menu;
}

function closeMenu() {
  if (openMenuElement) {
    openMenuElement.remove();
    openMenuElement = null;
  }
  document.querySelectorAll(".column-menu").forEach((m) => { m.hidden = true; });
}

document.addEventListener("click", (event) => {
  if (!event.target.closest(".menu, .move-to, .column-menu-button")) {
    closeMenu();
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeMenu();
  }
});

document.addEventListener("DOMContentLoaded", () => colorDates());
