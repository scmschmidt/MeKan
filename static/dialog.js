// The card dialog, shared by the board page and the archive page.
// Each field is edited on its own and saved on its own (as in WeKan).
// The dialog keeps the last saved card (`dlg.card`); every save starts from it,
// changes only one field, and sends the whole card. On the archive page the
// dialog is read-only.
"use strict";

const dlg = {
  element: null,     // the <dialog>
  body: null,        // its content area
  readOnly: false,
  card: null,        // the card as last saved (or loaded)
  data: null,        // categories and template entries (from #dialog-data)
};

document.addEventListener("DOMContentLoaded", () => {
  dlg.element = document.getElementById("card-dialog");
  if (!dlg.element) {
    return;
  }
  dlg.body = dlg.element.querySelector(".dialog-body");
  dlg.readOnly = dlg.element.dataset.readOnly === "true";
  dlg.data = JSON.parse(document.getElementById("dialog-data").textContent);

  dlg.element.querySelector(".dialog-close").addEventListener("click", closeCard);

  // A click on the backdrop closes the dialog. Clicks on the dialog's own
  // padding have the dialog as target too, so the position decides.
  dlg.element.addEventListener("click", (event) => {
    if (event.target !== dlg.element) {
      return;
    }
    const box = dlg.element.getBoundingClientRect();
    const inside = event.clientX >= box.left && event.clientX <= box.right &&
      event.clientY >= box.top && event.clientY <= box.bottom;
    if (!inside) {
      closeCard();
    }
  });

  // Esc, caught in the capture phase because the native `cancel` event is not
  // reliable: it cancels the editor that has the focus, or closes the dialog.
  window.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !dlg.element.open) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    const editor = document.activeElement && document.activeElement.closest(".editor, .field-name-input");
    if (editor && dlg.element.contains(editor)) {
      editor.cancelEdit();
    } else {
      closeCard();
    }
  }, true);
});

// ---------------------------------------------------------------- open / close

/** Load a card and show it. `editTitle` opens the title editor at once. */
async function openCard(id, { editTitle = false } = {}) {
  const reply = await fetchJSON(`/api/card/${id}`);
  dlg.card = reply.card;
  renderDialog(reply.parts);
  if (!dlg.element.open) {
    dlg.element.showModal();
  }
  if (editTitle && !dlg.readOnly) {
    openEditor(dlg.body.querySelector(".dlg-title"), "title");
  }
}

function closeCard() {
  if (dlg.body.querySelector(".editor, .field-name-input") &&
      !confirm("Discard the unsaved text?")) {
    return;
  }
  dlg.element.close();
  dlg.body.replaceChildren();
  dlg.card = null;
}

// ---------------------------------------------------------------- saving

/**
 * Save one change. `changeFn(card)` changes a copy of the remembered card; it
 * runs only when the previous save has finished, so it starts from the newest
 * saved state. On success the remembered card and the board card are
 * replaced. On failure nothing changes here (the caller reverts its input).
 */
function saveCard(changeFn) {
  const id = dlg.card.id;
  return save("/api/card/update", () => {
    const card = structuredClone(dlg.card);
    changeFn(card);
    return card;
  }).then((reply) => {
    if (dlg.card && dlg.card.id === id) {
      dlg.card = reply.card;
    }
    replaceBoardCard(reply.card.id, reply.card_html);
    return reply;
  });
}

/** Put the server-rendered card onto the board (board page only). */
function replaceBoardCard(id, html) {
  const old = document.querySelector(`.card[data-id="${id}"]`);
  if (!old) {
    return;
  }
  const card = fromHTML(html);
  old.replaceWith(card);
  noLinkDrag(card);
  colorDates(card.parentElement);
  if (document.getElementById("search")) {
    applyBoardSearch();
  }
}

function fieldByName(card, name) {
  return card.fields.find((f) => f.name === name);
}

// ---------------------------------------------------------------- rendering

function renderDialog(parts) {
  const content = document.getElementById("dialog-template").content.cloneNode(true);
  dlg.body.replaceChildren(content);
  const body = dlg.body;
  const card = dlg.card;

  // Title and description: rendered Markdown from the server.
  setupTextPart(body.querySelector(".dlg-title"), "title", parts.title);
  setupTextPart(body.querySelector(".dlg-description"), "description", parts.description);

  // Category: an unknown ID is shown as "default" (it stays stored as it is).
  const select = body.querySelector(".dlg-category");
  for (const category of dlg.data.categories) {
    select.add(new Option(category.name, category.id));
  }
  const known = dlg.data.categories.some((c) => c.id === card.category);
  select.value = known ? card.category : "default";
  select.disabled = dlg.readOnly;
  select.addEventListener("change", () => {
    const value = select.value;
    saveCard((c) => { c.category = value; }).catch(() => {
      select.value = dlg.data.categories.some((c) => c.id === dlg.card.category)
        ? dlg.card.category : "default";
    });
  });

  // Dates: saved at once on change; the × clears.
  for (const input of body.querySelectorAll(".dlg-date")) {
    const key = input.dataset.key;
    input.value = card[key] || "";
    input.disabled = dlg.readOnly;
    input.addEventListener("change", () => saveDate(input, key, input.value || null));
  }
  for (const button of body.querySelectorAll(".clear-date")) {
    const input = body.querySelector(`.dlg-date[data-key="${button.dataset.key}"]`);
    button.addEventListener("click", () => {
      input.value = "";
      saveDate(input, button.dataset.key, null);
    });
  }

  const list = body.querySelector(".dlg-fields");
  for (const field of card.fields) {
    list.appendChild(buildField(field, parts.fields[field.name]));
  }
  setupAddField(body.querySelector(".add-field"));
}

function saveDate(input, key, value) {
  saveCard((c) => { c[key] = value; }).catch(() => {
    input.value = dlg.card[key] || "";
  });
}

/**
 * A Markdown part (title, description or text field) in view mode. A click
 * on it (not on a link) or on its pencil opens the editor.
 */
function setupTextPart(element, key, html) {
  element.dataset.key = key;
  element.querySelector(".view").innerHTML = html;  // server-rendered, sanitised
  if (dlg.readOnly) {
    return;
  }
  element.querySelector(".view").addEventListener("click", (event) => {
    if (!event.target.closest("a")) {
      openEditor(element, key);
    }
  });
  element.querySelector(".edit").addEventListener("click", () => openEditor(element, key));
}

/** The raw text of a part in the remembered card. `key` is title,
 *  description, or "field:<name>". */
function partText(card, key) {
  if (key.startsWith("field:")) {
    const field = fieldByName(card, key.slice(6));
    return field ? field.text : "";
  }
  return card[key];
}

function setPartText(card, key, text) {
  if (key.startsWith("field:")) {
    fieldByName(card, key.slice(6)).text = text;
  } else {
    card[key] = text;
  }
}

/** Replace a part's view with a textarea; Save, Cancel, Ctrl+Enter, Esc. */
function openEditor(element, key) {
  const existing = element.querySelector(".editor");
  if (existing) {
    existing.querySelector("textarea").focus();
    return;
  }
  const view = element.querySelector(".view");
  const editor = document.getElementById("editor-template").content.firstElementChild.cloneNode(true);
  const textarea = editor.querySelector("textarea");
  textarea.value = partText(dlg.card, element.dataset.key);
  view.hidden = true;
  view.after(editor);
  textarea.focus();

  const close = () => {
    editor.remove();
    view.hidden = false;
  };
  editor.cancelEdit = close;
  const submit = () => {
    const text = key === "title" ? textarea.value.replace(/\s*\n\s*/g, " ") : textarea.value;
    const partKey = element.dataset.key;  // read now: a rename may have changed it
    saveCard((c) => setPartText(c, partKey, text)).then((reply) => {
      view.innerHTML = partKey === "title" ? reply.parts.title
        : partKey === "description" ? reply.parts.description
          : reply.parts.fields[partKey.slice(6)];
      close();
    }, () => {});  // failure: stay in edit mode with the typed text
  };
  editor.querySelector(".save").addEventListener("click", submit);
  editor.querySelector(".cancel").addEventListener("click", close);
  textarea.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      submit();
    } else if (event.key === "Enter" && key === "title") {
      event.preventDefault();  // a title is one line
      submit();
    }
  });
}

// ---------------------------------------------------------------- fields

function buildField(field, html) {
  const templateId = field.type === "text" ? "text-field-template" : "checklist-field-template";
  const element = document.getElementById(templateId).content.firstElementChild.cloneNode(true);
  element.dataset.name = field.name;
  element.querySelector(".field-name").textContent = field.name;
  if (field.type === "text") {
    setupTextPart(element, `field:${field.name}`, html || "");
  } else {
    renderItems(element, field);
    setupChecklist(element);
  }
  if (!dlg.readOnly) {
    element.querySelector(".field-name").addEventListener("click", () => openRename(element));
    element.querySelector(".remove-field").addEventListener("click", () => removeField(element));
  }
  return element;
}

/** Rename a field by clicking its name: an inline input, Enter saves. */
function openRename(element) {
  const label = element.querySelector(".field-name");
  if (label.hidden) {
    return;
  }
  const input = document.createElement("input");
  input.type = "text";
  input.className = "field-name-input";
  input.maxLength = 100;
  input.value = element.dataset.name;
  label.hidden = true;
  label.after(input);
  input.focus();
  input.select();
  const close = () => {
    input.remove();
    label.hidden = false;
  };
  input.cancelEdit = close;
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") {
      return;
    }
    event.preventDefault();
    const oldName = element.dataset.name;
    const newName = input.value.trim();
    if (newName === oldName) {
      close();
      return;
    }
    saveCard((c) => { fieldByName(c, oldName).name = newName; }).then((reply) => {
      const saved = reply.card.fields.find((f) => f.name === newName);
      element.dataset.name = saved.name;
      label.textContent = saved.name;
      if (element.dataset.key) {
        element.dataset.key = `field:${saved.name}`;
      }
      close();
    }, () => {});  // failure (for example a duplicate name): stay in edit mode
  });
  input.addEventListener("blur", () => {
    if (input.isConnected && input.value.trim() === element.dataset.name) {
      close();
    }
  });
}

function fieldHasContent(field) {
  return field.type === "text" ? field.text.trim() !== "" : field.items.length > 0;
}

function removeField(element) {
  const name = element.dataset.name;
  const field = fieldByName(dlg.card, name);
  if (field && fieldHasContent(field) && !confirm(`Remove the field '${name}' and its content?`)) {
    return;
  }
  saveCard((c) => { c.fields = c.fields.filter((f) => f.name !== name); })
    .then(() => {
      element.remove();
      setupAddField(dlg.body.querySelector(".add-field"));
    }, () => {});
}

/** The "Add field" menu: missing template entries, then free text/checklist. */
function setupAddField(select) {
  if (dlg.readOnly) {
    return;
  }
  select.replaceChildren(new Option("Add field…", ""));
  const names = new Set(dlg.card.fields.map((f) => f.name));
  dlg.data.template.forEach((entry, i) => {
    if (!names.has(entry.name)) {
      select.add(new Option(`${entry.name} (${entry.type})`, `template:${i}`));
    }
  });
  select.add(new Option("Text field…", "new:text"));
  select.add(new Option("Checklist…", "new:checklist"));
  select.onchange = () => {
    const choice = select.value;
    select.value = "";
    if (!choice) {
      return;
    }
    let type, name;
    if (choice.startsWith("template:")) {
      ({ type, name } = dlg.data.template[Number(choice.slice(9))]);
    } else {
      type = choice.slice(4);
      name = uniqueName(type === "text" ? "Text" : "Checklist");
    }
    const field = type === "text" ? { type, name, text: "" } : { type, name, items: [] };
    saveCard((c) => { c.fields.push(field); }).then((reply) => {
      const saved = reply.card.fields[reply.card.fields.length - 1];
      const element = buildField(saved, reply.parts.fields[saved.name]);
      dlg.body.querySelector(".dlg-fields").appendChild(element);
      setupAddField(select);
      if (choice.startsWith("new:")) {
        openRename(element);  // a free field gets its name right away
      }
    }, () => {});
  };
}

function uniqueName(base) {
  const names = new Set(dlg.card.fields.map((f) => f.name));
  let name = base;
  for (let n = 2; names.has(name); n++) {
    name = `${base} (${n})`;
  }
  return name;
}

// ---------------------------------------------------------------- checklists

/** (Re)build the items of a checklist from the remembered card. */
function renderItems(element, field) {
  const list = element.querySelector(".items");
  list.replaceChildren();
  field.items.forEach((item, index) => {
    const li = document.getElementById("item-template").content.firstElementChild.cloneNode(true);
    li.dataset.index = index;
    li.classList.toggle("done", item.done);
    const box = li.querySelector(".item-done");
    box.checked = item.done;
    box.disabled = dlg.readOnly;
    li.querySelector(".item-text").textContent = item.text;
    li.querySelector(".handle").draggable = !dlg.readOnly;
    list.appendChild(li);
  });
  const done = field.items.filter((i) => i.done).length;
  element.querySelector(".checklist-count").textContent =
    field.items.length ? `${done}/${field.items.length}` : "";
}

/** Re-render a checklist from the remembered card (after a save or a failure). */
function refreshChecklist(element) {
  const field = fieldByName(dlg.card, element.dataset.name);
  if (field) {
    renderItems(element, field);
  }
}

function setupChecklist(element) {
  if (dlg.readOnly) {
    return;
  }
  const list = element.querySelector(".items");
  // Each change names the checklist by its current name and the item by its
  // position; every save sends the whole list, so positions are safe.
  const change = (fn) => {
    const name = element.dataset.name;
    return saveCard((c) => fn(fieldByName(c, name))).then(
      () => refreshChecklist(element),
      () => refreshChecklist(element));  // failure: show the saved state again
  };

  list.addEventListener("change", (event) => {
    if (!event.target.matches(".item-done")) {
      return;
    }
    const index = Number(event.target.closest(".item").dataset.index);
    const done = event.target.checked;
    change((f) => { f.items[index].done = done; });
  });

  list.addEventListener("click", (event) => {
    const li = event.target.closest(".item");
    if (!li) {
      return;
    }
    const index = Number(li.dataset.index);
    if (event.target.closest(".remove-item")) {
      change((f) => { f.items.splice(index, 1); });
    } else if (event.target.closest(".item-text")) {
      editItem(element, li, index, change);
    }
  });

  const input = element.querySelector(".new-item");
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || !input.value.trim()) {
      return;
    }
    event.preventDefault();
    const text = input.value.trim();
    change((f) => { f.items.push({ text, done: false }); }).then(() => {
      if (fieldByName(dlg.card, element.dataset.name).items.some((i) => i.text === text)) {
        input.value = "";
      }
    });
  });

  makeSortable(list, ".item", ".handle", (li, _container, index) => {
    const from = Number(li.dataset.index);
    change((f) => {
      const [item] = f.items.splice(from, 1);
      f.items.splice(index, 0, item);
    });
  });
}

/** Edit one item's text in place (Enter or Ctrl+Enter saves, Esc cancels). */
function editItem(element, li, index, change) {
  if (li.querySelector(".editor")) {
    return;
  }
  const text = li.querySelector(".item-text");
  const editor = document.getElementById("editor-template").content.firstElementChild.cloneNode(true);
  const textarea = editor.querySelector("textarea");
  textarea.value = fieldByName(dlg.card, element.dataset.name).items[index].text;
  text.hidden = true;
  text.after(editor);
  textarea.focus();
  editor.cancelEdit = () => refreshChecklist(element);
  const submit = () => {
    const value = textarea.value.replace(/\s*\n\s*/g, " ").trim();
    if (!value) {
      return;
    }
    const name = element.dataset.name;
    saveCard((c) => { fieldByName(c, name).items[index].text = value; })
      .then(() => refreshChecklist(element), () => {});  // failure: stay in edit mode
  };
  editor.querySelector(".save").addEventListener("click", submit);
  editor.querySelector(".cancel").addEventListener("click", editor.cancelEdit);
  textarea.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      submit();
    }
  });
}
