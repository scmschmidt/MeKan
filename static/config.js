// Config page behaviour: add, remove and order category and template rows,
// and save the whole form as one config object.
"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("config-form");
  const categories = document.getElementById("categories");
  const template = document.getElementById("template");

  document.getElementById("add-category").addEventListener("click", () => {
    const row = cloneTemplate("category-row-template");
    categories.appendChild(row);
    row.querySelector(".cat-name").focus();
  });
  document.getElementById("add-template").addEventListener("click", () => {
    const row = cloneTemplate("template-row-template");
    template.appendChild(row);
    row.querySelector(".tpl-name").focus();
  });

  categories.addEventListener("click", (event) => {
    if (!event.target.closest(".delete-category")) {
      return;
    }
    const row = event.target.closest(".category-row");
    const usage = Number(row.dataset.usage);
    const name = row.querySelector(".cat-name").value;
    const question = usage
      ? `${usage} cards will fall back to 'default'. Delete the category '${name}'?`
      : `Delete the category '${name}'?`;
    if (confirm(question)) {
      row.remove();
    }
  });

  template.addEventListener("click", (event) => {
    const row = event.target.closest(".template-row");
    if (!row) {
      return;
    }
    if (event.target.closest(".tpl-up") && row.previousElementSibling) {
      row.previousElementSibling.before(row);
    } else if (event.target.closest(".tpl-down") && row.nextElementSibling) {
      row.nextElementSibling.after(row);
    } else if (event.target.closest(".tpl-delete")) {
      row.remove();
    }
  });

  form.addEventListener("input", () => { document.getElementById("saved").hidden = true; });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const reply = await save("/api/config/update", collectConfig(form)).catch(() => null);
    if (!reply) {
      return;
    }
    // New categories got their IDs from the server; the rows are in the same order.
    const rows = categories.querySelectorAll(".category-row");
    reply.config.categories.forEach((category, i) => { rows[i].dataset.id = category.id; });
    document.querySelector(".board-title").textContent = reply.config.title;
    document.title = `${reply.config.title} – MeKan`;
    hideBanner();
    document.getElementById("saved").hidden = false;
  });
});

function cloneTemplate(id) {
  return document.getElementById(id).content.firstElementChild.cloneNode(true);
}

/** The form as the config object of POST /api/config/update. */
function collectConfig(form) {
  return {
    title: form.elements.title.value,
    date_format: form.elements.date_format.value,
    categories: Array.from(document.querySelectorAll(".category-row"), (row) => {
      const category = {
        name: row.querySelector(".cat-name").value,
        color: row.querySelector(".cat-color").value,
      };
      if (row.dataset.id) {
        category.id = row.dataset.id;  // a new row has none; the server assigns it
      }
      return category;
    }),
    template: Array.from(document.querySelectorAll(".template-row"), (row) => ({
      type: row.querySelector(".tpl-type").value,
      name: row.querySelector(".tpl-name").value,
    })),
  };
}
