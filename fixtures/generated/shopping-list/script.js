"use strict";

const STORAGE_KEY = "shopping-list";

const form = document.getElementById("add-form");
const input = document.getElementById("item-input");
const list = document.getElementById("item-list");
const emptyMessage = document.getElementById("empty-message");

let items = loadItems();

function loadItems() {
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (!Array.isArray(stored)) {
      return [];
    }
    return stored.filter((item) => typeof item === "string" && item.trim() !== "");
  } catch {
    return [];
  }
}

function saveItems() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(items));
  } catch {
    // Storage is full or blocked; the list still works for this visit.
  }
}

function createItemElement(text, index) {
  const element = document.createElement("li");
  element.className = "item";

  const label = document.createElement("span");
  label.className = "item-text";
  label.textContent = text;

  const removeButton = document.createElement("button");
  removeButton.type = "button";
  removeButton.className = "button button-remove";
  removeButton.textContent = "Remove";
  removeButton.addEventListener("click", () => removeItem(index));

  element.append(label, removeButton);
  return element;
}

function render() {
  list.replaceChildren(...items.map(createItemElement));
  emptyMessage.hidden = items.length > 0;
}

function addItem(rawText) {
  const text = rawText.trim();
  if (text === "") {
    return;
  }
  items.push(text);
  saveItems();
  render();
}

function removeItem(index) {
  items.splice(index, 1);
  saveItems();
  render();
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  addItem(input.value);
  input.value = "";
  input.focus();
});

render();
